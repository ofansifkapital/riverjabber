"""An XMPP gateway for Freenet River, built on Slidge."""

import asyncio
import logging
import shlex
import time
from collections import defaultdict
from contextlib import asynccontextmanager

from slidge import BaseGateway, BaseSession, global_config
from slidge.room import LegacyBookmarks, LegacyRoom, RoomType
from slidge.util.types import MessageReference
from slidge.util.util import recover_replaced_legacy_msg_id as original_id
from slidge.util.util import remove_emoji_variation_selector_16 as bare
from slixmpp.exceptions import XMPPError

from .archive import Archive
from .commands import (
    InviteAccept, InviteCreate, RoomCreate, RoomCreatePrivate, RoomList)
from .people import RiverContacts, RiverParticipant, contact_id, picker_spelling, stored
from .riverctl import RiverError, command, riverctl
from .settings import (
    CHECK_TIMEOUT, DIRECT_MESSAGES, INITIAL_MESSAGES, QUOTE_LENGTH, RECONNECT_DELAY, SEND_TIMEOUT)
from .stream import follow

log = logging.getLogger(__name__)

# riverctl's text for a direct message that it sent, but not successfully or not here.
SENT_UNCONFIRMED = "<sent: ciphertext only>"

global_config.MAM_MAX_DAYS = 0  # keep the archive forever


class RiverRoom(LegacyRoom[RiverParticipant]):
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

    def first_text(self, message_id):
        """What a River message said when it arrived, or None if we do not have it."""
        store = self.xmpp.store
        with store.session() as orm:
            message = store.mam.get_by_legacy_id(orm, self._stored.id, message_id)
            return None if message is None else message.body or ""

    def river_id(self, message_id):
        """Look again for River's id: Slidge does so before the message was sent."""
        store = self.xmpp.store
        with store.session() as orm:
            return store.id_map.get_legacy(
                orm, self._stored.id, message_id, group=True, origin=True) or message_id

    def quote(self, message_id):
        """What a reply to this message starts with, or None if we do not have it."""
        versions = self.archive.versions(message_id) if message_id else []
        if not versions:
            return None
        text = self.archive.newest_text(message_id)
        if len(text) > QUOTE_LENGTH:
            text = text[:QUOTE_LENGTH] + "..."
        name = versions[-1]["from"].resource
        author = name and (self.participants.get_by_resource(name)
                           or self.participants.create(name, temp=True))
        return MessageReference(message_id, author or None, text)

    def person(self, member_id, nickname, key):
        """The participant for a River member, under their current nickname."""
        if self.is_me(key):
            return self.me(nickname)
        name = f"{nickname}.{member_id}" if nickname else member_id
        if key is None:  # they have left: do not list them, or guess who they were
            return self.participants.create(name, temp=True)
        contact = self._session.contacts.add(member_id, key, name)
        return self.participants.get_by_contact(contact) or self.participants.create(
            name, contact, affiliation=self.affiliation_of(key))

    def is_me(self, key):
        return key == self.extra_attributes["me"]["verifying_key"]

    def me(self, nickname):
        """The user's own participant, under their current nickname in River."""
        name = f"{nickname}.{self.extra_attributes['me']['member_id']}"
        user = self.participants.get_user()
        if nickname and user.nickname != name:
            self.user_nick = name
            user.nickname = name
        return user

    def occupant_id(self, member_id, key):
        """What Slidge calls someone in this room, or None if they are unknown here."""
        if self.is_me(key):
            return "slidge-user"
        contact = self._session.contacts.get(contact_id(member_id, key))
        return contact and str(contact.jid)

    def member_id(self, occupant_id):
        """The River id of someone, from what Slidge calls them in this room."""
        if occupant_id == "slidge-user":
            return self.extra_attributes["me"]["member_id"]
        return occupant_id.partition(".")[0].upper()

    def affiliation_of(self, key):
        return "owner" if key == self.key else "member"

    def remove_person(self, member_id, key):
        contact = self._session.contacts.get(contact_id(member_id, key))
        if person := contact and self.participants.get_by_contact(contact):
            person.leave()

    async def members(self):
        """The people River lists now."""
        return await self._session.riverctl("member", "list", "--", self.key)

    def remember(self, name, value):
        """Store something about the room. Another object for it may hold older values."""
        self._session.rooms.get(self.legacy_id).extra_attributes[name] = value

    def recall(self, name, default=None):
        return stored(self._session.rooms.get(self.legacy_id), name, default)

    async def settings_since(self):
        """After which message, at least, the owner has not changed the room's settings."""
        config = await self._session.riverctl("debug", "config", "--", self.key)
        # Two devices of the owner can make different ones with the same version.
        if self.recall("configuration", [None])[0] != config:
            self.remember("configuration", [config, self.archive.newest_position()])
        return self.settings_known_since

    @property
    def settings_known_since(self):
        return self.recall("configuration", [None, 0])[1]

    @property
    def unconfirmed(self):
        """The user's messages that River may not have: nobody could check."""
        return self.recall("unconfirmed", [])

    def confirm(self, listed):
        if listed.intersection(self.unconfirmed):
            self.remember("unconfirmed", [i for i in self.unconfirmed if i not in listed])

    @property
    def banned(self):
        # A new invitation gives the user a new id.
        return stored(self, "banned") == self.extra_attributes["me"]["member_id"]

    async def banned_at(self, members):
        """When the user was banned, or None if not, or if only missing for being quiet."""
        if any(self.is_me(m["verifying_key"]) for m in members):
            return None
        my_id = self.extra_attributes["me"]["member_id"]
        return next((ban["banned_at_secs"]
                     for ban in await self._session.riverctl("debug", "bans", "--", self.key)
                     if ban["banned_user_id"] == my_id and ban["enforcement"] == "enforcing"),
                    None)

    def stop_after_ban(self):
        """Tell the user about their ban, once, and never listen to this room again."""
        if not self.banned:
            my_id = self.extra_attributes["banned"] = self.extra_attributes["me"]["member_id"]
            self.get_system_participant().send_text(
                "You were banned from this room. You will not get new messages.",
                f"banned-{my_id}")  # without an id of its own it shows twice
        self.stop_listening()

    def stop_listening(self):
        if stream := self._session.get_task(self.stream_name):
            stream.cancel()

    def update_people(self, members):
        """Make the list of people the same as River's."""
        for m in members:
            self.person(m["member_id"], m["nickname"], m["verifying_key"])
        present = {contact_id(m["member_id"], m["verifying_key"]) for m in members}
        for person in self.participants:
            if not person.is_user and person.contact.legacy_id not in present:
                person.leave()

    @asynccontextmanager
    async def sending(self, seconds=SEND_TIMEOUT):
        """Do one thing at a time in a room, but let nothing block it forever."""
        async with self._session.room_lock(self.legacy_id):
            try:
                async with asyncio.timeout(seconds):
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
            message_id = (await self.send(text, message.reply))["message_id"]
            try:
                async with asyncio.timeout(CHECK_TIMEOUT):
                    kept = await self.is_in_river(message_id)
            except (RiverError, TimeoutError):
                kept = True  # probably; an error would invite the user to send it twice
                self.remember("unconfirmed", [*self.unconfirmed, message_id])
            if not kept:
                raise XMPPError("item-not-found", "River lost this message. Send it again.")
        # Slidge stores the message under this id before the stream can go on.
        return message_id

    async def send(self, text, reply):
        original = reply and self.river_id(original_id(reply.msg_id))
        if not reply or self.archive.is_deleted(original):  # do not repeat what it said
            return await self.message("send", text)
        try:
            return await self.message("reply", original, text)
        except RiverError as error:
            if "Target message not found" not in error.reason:
                raise
        return await self.message("send", (reply.fallback or "") + text)

    async def direct_messages(self, *options):
        """River's direct messages to and from the user, grouped by the other person."""
        return await self._session.riverctl(
            "dm", "list", "--limit", str(DIRECT_MESSAGES), *options, "--", self.key)

    async def send_direct(self, key, text):
        """Write to one member, and return the id of the message.

        Only an error if River does not have it: the user would send it again, and
        nothing shows them what arrived.
        """
        earlier = self._session.sent_direct
        async with self.sending(SEND_TIMEOUT + 2 * CHECK_TIMEOUT):
            started, token = int(time.time()), None
            try:
                async with asyncio.timeout(SEND_TIMEOUT):
                    answer = await self._session.riverctl(
                        "dm", "send", "--", self.key, key, text)
                token = answer["purge_token"]
                problem = XMPPError("item-not-found", "River lost this message. Send it again.")
            except TimeoutError:
                problem = XMPPError(
                    "remote-server-timeout", "River did not answer in time. This message may "
                    "still arrive, so ask before you send it again.")
            except RiverError as error:
                problem = error
            try:
                async with asyncio.timeout(CHECK_TIMEOUT):
                    threads = await self.direct_messages("--with", key)
            except (RiverError, TimeoutError):
                if token is None:
                    raise problem
                earlier.add(token)
                return token  # probably there
            for message in [m for t in threads for m in t["messages"]]:
                found = message["purge_token"]
                # riverctl knows the text of what it sent once it saw that succeed.
                if found == token or token is None and (
                        message["direction"] == "outgoing" and found not in earlier
                        and message["body"] in (text, SENT_UNCONFIRMED)
                        and message["timestamp_unix"] >= started):
                    earlier.add(found)
                    return found
            raise problem

    async def is_in_river(self, message_id):
        """riverctl also reports success for a message that River does not have."""
        return await self.find(message_id) is not None

    async def find(self, message_id):
        return next((m for m in await self.newest_messages()
                     if m["message_id"] == message_id), None)

    def expected_echoes(self, message_id):
        """The user's edits of a message that River's stream has yet to repeat."""
        return self._session.echoes.setdefault((self.legacy_id, message_id), [])

    async def edit(self, message_id, text):
        echoes = []
        try:
            async with self.sending():
                message_id = self.river_id(self.archive.corrected_id(message_id))
                echoes = self.expected_echoes(message_id)
                echoes.append(text)
                await self.message("edit", message_id, text)
                if not await self.is_in_river(message_id):
                    raise XMPPError("item-not-found", "River no longer has this message.")
        except Exception:
            if text in echoes:
                echoes.remove(text)
            # The client already shows the new text, and does not undo that by itself.
            old = self.archive.versions(message_id)
            if old and not self.archive.is_deleted(message_id):
                self.participants.get_user().correct(
                    message_id, self.archive.newest_text(message_id),
                    reply_to=self.quote("reply" in old[-1] and old[-1]["reply"]["id"]))
            raise

    async def echo(self, message, message_id=None, replace=None):
        """Store and repeat what the user wrote. A correction names the message itself."""
        if replace:
            original = self.archive.corrected_id(message["replace"]["id"])
            message["replace"]["id"] = original
            replace = self.river_id(original)
        return await super().echo(message, message_id, replace=replace)

    async def on_react(self, message_id, emojis, thread=None):
        user = self.participants.get_user()
        try:
            async with self.sending():
                message = await self.find(message_id)
                if message is None:
                    raise XMPPError("item-not-found", "River no longer has this message.")
                my_id = self.extra_attributes["me"]["member_id"]
                mine = [e for e, ids in message["reactors"].items() if my_id in ids]
                for emoji in mine:
                    if bare(emoji) not in emojis:
                        await self.message("unreact", message_id, emoji)
                for emoji in set(emojis).difference(map(bare, mine)):
                    await self.message("react", message_id, picker_spelling(emoji))
        except Exception:
            # The client already stored the new ones, and does not undo that by itself.
            sent = self.archive.reactions([message_id]).get(message_id, {})
            user.react(message_id, sent.get(user.occupant_id, ()))
            raise

    async def on_retract(self, message_id, thread=None):
        """Delete a message, as Gajim asks for it."""
        async with self.sending():
            message_id = self.river_id(original_id(message_id))
            if self.archive.is_deleted(message_id):
                return  # Gajim asks again for each edit
            message = await self.find(message_id)
            if message is None:
                raise XMPPError("item-not-found", "River no longer has this message.")
            # River would ignore it, but still keep it in place of a message.
            if not self.is_me(message["author_verifying_key"]):
                raise XMPPError("forbidden", "You can delete only your own messages.")
            await self.message("delete", message_id)
            if await self.is_in_river(message_id):
                raise XMPPError("undefined-condition", "River did not delete this message.")
            self.hide(message_id, self.participants.get_user())

    async def on_moderate(self, message_id, reason=None):
        """Delete a message, as jabber.el asks for it."""
        await self.on_retract(message_id)

    def hide(self, message_id, author):
        """Tell the clients that a message is deleted, if we have not yet."""
        if not self.archive.is_deleted(message_id):
            # Gajim keeps showing a message until all its versions are deleted.
            for version in self.archive.versions(message_id):
                author.retract(version["stanza_id"]["id"])

    async def on_leave(self):
        async with self.sending():
            if await self._session.rooms.find(self.legacy_id):
                leave = "room", "leave", "--", self.key
                if self.is_me(self.key):
                    line = shlex.join(command(self._session.user_jid.bare, *leave))
                    raise XMPPError(
                        "not-allowed",
                        "You own this room. Leaving it would delete the only copy of its "
                        "owner key, so riverjabber does not do that. To do it anyway, run:\n"
                        + line)
                await self._session.riverctl(*leave)
            self.stop_listening()


class RiverRooms(LegacyBookmarks[RiverRoom]):
    async def fill(self):
        # Never wait in here: Slidge holds back what other accounts save meanwhile.
        for room in self._session.rooms_at_login:
            yield self.add(room)

    async def find(self, room_id):
        """What riverctl knows about a room, or None if the user is not in it."""
        rooms = await self._session.river_rooms()
        return next((r for r in rooms if r["owner_key"].lower() == room_id), None)

    async def create(self, room_id):
        if room := await self.find(room_id):
            return self.add(room)
        raise XMPPError("item-not-found", "You are not in this River room.")

    def add(self, details):
        """Set up a room from `river_rooms`, and start listening to it."""
        key, me = details["owner_key"], details["me"]
        # Only in this type of room does Slidge show the addresses of contacts.
        room = self.get(key.lower()) or self._create(
            key.lower(), type=RoomType.CHANNEL_NON_ANONYMOUS)
        room.name = f"{details['name']}.{key[:8]} (FNRiver)"
        room.extra_attributes.update({"key": key, "me": me})
        user = room.me(me["nickname"] or self._session.user_jid.node)
        user.affiliation = room.affiliation_of(me["verifying_key"])
        if not (room.banned or self._session.get_task(room.stream_name)):
            self._session.create_task(
                follow(self._session, room.legacy_id, key), room.stream_name)
        return room


class RiverSession(BaseSession[RiverContacts, RiverRooms]):
    def __init__(self, user):
        super().__init__(user)
        self.echoes = {}  # see expected_echoes
        self.room_locks = defaultdict(asyncio.Lock)
        self.sent_direct = set()  # ids of direct messages, not to take one for another

    async def riverctl(self, *arguments):
        return await riverctl(self.user_jid.bare, *arguments)

    async def river_rooms(self):
        """The user's rooms from `room list`, each with who the user is in it."""
        me = {i["room"]: i for i in await self.riverctl("identity", "whoami")}
        return [{**room, "me": me[room["owner_key"]]}
                for room in await self.riverctl("room", "list") if room["owner_key"] in me]

    def room_lock(self, room_id):
        """Keeps River's echo of a message waiting until we know the message's id.

        Not Slidge's own lock: that one breaks if someone who waits for it is cancelled.
        """
        return self.room_locks[room_id]

    async def login(self):
        while True:
            try:
                self.rooms_at_login = await self.river_rooms()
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
    COMMANDS = (
        *BaseGateway.COMMANDS, InviteAccept, InviteCreate, RoomCreate, RoomCreatePrivate,
        RoomList)

    def __init__(self):
        super().__init__()
        self.last_corrections = {}
        self.add_event_handler("groupchat_message", self.follow_corrections)

    def follow_corrections(self, message):
        """Profanity names its last correction, even if that failed. Name what that named."""
        if "replace" in message:
            chat = message["from"].bare, message["to"].bare
            last, original = self.last_corrections.get(chat, (None, None))
            if message["replace"]["id"] == last:
                message["replace"]["id"] = original
            self.last_corrections[chat] = message["id"], message["replace"]["id"]

    async def validate(self, user_jid, registration_form):
        return {}

    # River keys have no dots, so a room can never turn into a contact.
    def localpart_to_legacy_id(self, localpart):
        return "contact" if "." in localpart else "room", localpart

    def legacy_id_to_localpart(self, type_, legacy_id):
        return legacy_id
