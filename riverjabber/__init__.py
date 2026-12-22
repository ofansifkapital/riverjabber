"""An XMPP gateway for Freenet River, built on Slidge."""

import asyncio
import logging
from contextlib import asynccontextmanager

from slidge import BaseGateway, BaseSession, global_config
from slidge.contact import LegacyRoster
from slidge.room import LegacyBookmarks, LegacyParticipant, LegacyRoom
from slixmpp.exceptions import XMPPError

from .archive import Archive
from .commands import InviteAccept, RoomList
from .riverctl import RiverError, riverctl
from .settings import INITIAL_MESSAGES, RECONNECT_DELAY, SEND_TIMEOUT
from .stream import follow

log = logging.getLogger(__name__)

global_config.MAM_MAX_DAYS = 0  # keep the archive forever


class RiverRoom(LegacyRoom[LegacyParticipant]):
    """A River room. Its id is the owner's key in lowercase, as in its address."""

    def __init__(self, session, stored):
        super().__init__(session, stored)
        self.archive = Archive(stored, self.xmpp.store)

    @property
    def key(self):
        return self.extra_attributes["key"]

    @property
    def stream_name(self):
        return f"stream of {self.legacy_id}"

    def has_message(self, message_id):
        store = self.xmpp.store
        with store.session() as orm:
            return store.mam.get_by_legacy_id(orm, self._stored.id, message_id) is not None

    def river_id(self, message_id):
        """Look again for River's id: Slidge does so before the message was sent."""
        store = self.xmpp.store
        with store.session() as orm:
            return store.id_map.get_legacy(
                orm, self._stored.id, message_id, group=True, origin=True) or message_id

    def person(self, member_id, nickname):
        """The participant for a River member, under their current nickname."""
        if member_id == self.extra_attributes["me"]:
            return self.participants.get_user()
        name = f"{nickname}.{member_id}" if nickname else member_id
        person = self.participants.get_by_nick(name) or next(
            (p for p in self.participants if p.nickname.rpartition(".")[2] == member_id), None)
        if person is None:
            return self.participants.create(name)
        if nickname and person.nickname != name:
            person.nickname = name
        return person

    @asynccontextmanager
    async def sending(self):
        """Do one thing at a time in a room, but let nothing block it forever."""
        async with self._session.room_lock(self.legacy_id):
            try:
                async with asyncio.timeout(SEND_TIMEOUT):
                    yield
            except TimeoutError:
                raise XMPPError("remote-server-timeout", "River did not answer in time.")

    async def message(self, command, *arguments):
        """Run one of the `riverctl message` commands in this room."""
        return await self._session.riverctl("message", command, "--", self.key, *arguments)

    async def newest_messages(self):
        return await self._session.riverctl(
            "message", "list", "--limit", str(INITIAL_MESSAGES), "--", self.key)

    async def on_message(self, message):
        links = [attachment.url for attachment in message.attachments]
        text = "\n".join([*links, message.body] if message.body else links)
        if message.replace:
            return await self.edit(message.replace, text)
        async with self.sending():
            answer = await self.message("send", text)
        # Slidge stores the message under this id before the stream can go on.
        return answer["message_id"]

    def expected_echoes(self, message_id):
        """The user's edits of a message that River's stream has yet to repeat."""
        return self._session.echoes.setdefault((self.legacy_id, message_id), [])

    async def edit(self, message_id, text):
        echoes = []
        try:
            async with self.sending():
                message_id = self.river_id(message_id)
                echoes = self.expected_echoes(message_id)
                echoes.append(text)
                await self.message("edit", message_id, text)
                # riverctl also reports success if River does not have the message.
                if not any(m["message_id"] == message_id
                           for m in await self.newest_messages()):
                    raise XMPPError("item-not-found", "River no longer has this message.")
        except Exception:
            if text in echoes:
                echoes.remove(text)
            # The client already shows the new text, and does not undo that by itself.
            if old_text := self.archive.newest_text(message_id):
                self.participants.get_user().correct(message_id, old_text)
            raise

    async def on_react(self, message_id, emojis, thread=None):
        mine = self._session.reactions.setdefault((self.legacy_id, message_id), set())
        async with self.sending():
            for emoji in mine.difference(emojis):
                await self.message("unreact", message_id, emoji)
                mine.remove(emoji)
            for emoji in set(emojis) - mine:
                await self.message("react", message_id, emoji)
                mine.add(emoji)

    async def on_leave(self):
        async with self.sending():
            if await self._session.rooms.find(self.legacy_id):
                await self._session.riverctl("room", "leave", "--", self.key)
            if stream := self._session.get_task(self.stream_name):
                stream.cancel()


class RiverRooms(LegacyBookmarks[RiverRoom]):
    async def fill(self):
        # Never wait in here: Slidge holds back what other accounts save meanwhile.
        for room in self._session.rooms_at_login:
            yield self.add(room)

    async def find(self, room_id):
        """What riverctl knows about a room, or None if the user is not in it."""
        rooms = await self._session.riverctl("room", "list")
        return next((r for r in rooms if r["owner_key"].lower() == room_id), None)

    async def create(self, room_id):
        if room := await self.find(room_id):
            return self.add(room)
        raise XMPPError("item-not-found", "You are not in this River room.")

    def add(self, details):
        """Set up a room from `room list`, and start listening to it."""
        key = details["owner_key"]
        room = self.get(key.lower()) or self._create(key.lower())
        room.name = f"{details['name']}.{key[:8]} (FNRiver)"
        room.extra_attributes.update({"key": key, "me": details["self_member_id"]})
        if not self._session.get_task(room.stream_name):
            self._session.create_task(
                follow(self._session, room.legacy_id, key), room.stream_name)
        return room


class RiverSession(BaseSession[LegacyRoster, RiverRooms]):
    def __init__(self, user):
        super().__init__(user)
        self.reactions = {}  # the user's own, by room and message
        self.echoes = {}  # see expected_echoes

    async def riverctl(self, *arguments):
        return await riverctl(self.user_jid.bare, *arguments)

    def room_lock(self, room_id):
        """Keeps River's echo of a message waiting until we know the message's id."""
        return self.lock(("river", room_id))

    async def login(self):
        while True:
            try:
                self.rooms_at_login = await self.riverctl("room", "list")
                return "Connected to River"
            except RiverError as error:
                log.warning("Waiting for River: %s", error)
                self.send_gateway_status("Waiting for River", show="dnd")
                await asyncio.sleep(RECONNECT_DELAY)

    async def logout(self):
        self.cancel_all_tasks()


class RiverGateway(BaseGateway[RiverSession]):
    COMPONENT_NAME = "River/Freenet Bridge"
    COMPONENT_TYPE = "river"
    ROOMS = True
    REGISTRATION_INSTRUCTIONS = "Click Register to link your account."
    REGISTRATION_FIELDS = []
    COMMANDS = (*BaseGateway.COMMANDS, InviteAccept, RoomList)

    async def validate(self, user_jid, registration_form):
        return {}

    # Every address is a room, so a room can never turn into a contact.
    def localpart_to_legacy_id(self, localpart):
        return "room", localpart

    def legacy_id_to_localpart(self, type_, legacy_id):
        return legacy_id
