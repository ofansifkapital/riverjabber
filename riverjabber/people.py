"""River members, as people in a room and as XMPP contacts."""

from unicodedata import east_asian_width

from slidge.contact import LegacyContact, LegacyRoster
from slidge.room import LegacyParticipant
from slixmpp.exceptions import XMPPError

RECENT = 100  # as many messages as a River room usually keeps; older ones cannot change
EXPOSES_ADDRESS = 100  # the status code that says a room shows everyone's address


def contact_id(member_id, key):
    """A member's address, up to the @. The dot tells it from the address of a room."""
    return f"{member_id}.{key}".lower()


def stored(thing, name, default=None):
    """What we stored about a room or a person.

    Not Slidge's own `get`: if there is nothing, that stores the default, along with
    everything else as this object knew it, which can be out of date.
    """
    return dict.get(thing.extra_attributes, name, default)


def picker_spelling(emoji):
    """An emoji as River's picker spells it, and jabber.el's.

    Slidge removes the invisible character that asks for a colourful picture. Without
    it, a ❤ is counted apart from everyone else's.
    """
    alone = len(emoji) == 1 or emoji[-2] == "\u200d"  # or the last part of a longer one
    if alone and not emoji.isascii() and east_asian_width(emoji[-1]) != "W":
        return emoji + "\ufe0f"
    return emoji


class RiverParticipant(LegacyParticipant[LegacyContact]):
    @LegacyParticipant.nickname.setter
    def nickname(self, name):
        """Take reactions along to a new nickname: jabber.el stores them under it."""
        mine = []
        # Someone in two rooms has one nickname, which can change back and forth.
        if name != self.nickname and (
                self.is_user or len(list(self.contact.participants)) == 1):
            sent = self._room.archive.reactions(occupant_id=self.occupant_id)
            mine = [(i, by[self.occupant_id]) for i, by in sent.items() if by[self.occupant_id]]
            mine = mine[-RECENT:]
        for message_id, _ in mine:
            self.react(message_id)
        LegacyParticipant.nickname.fset(self, name)
        for message_id, emojis in mine:
            self.react(message_id, emojis)

    def _send(self, stanza, *arguments, **details):
        """Give emojis back what Slidge removed: jabber.el compares them exactly."""
        if "reactions" in stanza:
            for reaction in stanza["reactions"]:
                reaction["value"] = picker_spelling(reaction["value"])
        return super()._send(stanza, *arguments, **details)

    def _make_presence(self, **details):
        """Slidge announces that a room shows the user's address, but River never does."""
        presence = super()._make_presence(**details)
        codes = presence["muc"]["status_codes"]
        presence["muc"]["status_codes"] = codes - {EXPOSES_ADDRESS}
        return presence


class RiverContact(LegacyContact):
    """A River member. Writing to them sends a direct message."""

    _STRIP_SHORT_DELAY = False  # Slidge forgets to count whole days
    CORRECTION = REACTION = RETRACTION = False
    REPLIES = False  # so that Slidge leaves the quote in the text
    CHAT_STATES = MARKS = False

    @property
    def key(self):
        """Unknown for someone from an older riverjabber whom River no longer lists."""
        return stored(self, "key")

    def room(self):
        """Where to write to them: where they last wrote, if they are still there."""
        # The gateway does not listen to a room that the user left, or that banned them.
        rooms = [person._room for person in self.participants
                 if self._session.get_task(person._room.stream_name)]
        last = stored(self, "room")
        return next((r for r in rooms if r.legacy_id == last), rooms[0] if rooms else None)

    async def on_message(self, message):
        if message.replace:
            raise XMPPError("feature-not-implemented", "River cannot edit direct messages.")
        links = [attachment.url for attachment in message.attachments]
        text = "\n".join([*links, message.body] if message.body else links)
        if message.reply:
            # jabber.el names the author, by an address that is of no use to them.
            for author in (self.jid.local, "me"):
                text = text.removeprefix(f"> {author}:\n")
        room = self.room()
        if room is None or self.key is None:
            raise XMPPError("item-not-found", "This person is not in a River room with you now.")
        return await room.send_direct(self.key, text)

    async def on_react(self, message_id, emojis, thread=None):
        raise XMPPError(
            "feature-not-implemented", "River cannot react to direct messages.")

    async def on_chat_state(self, state, thread=None):
        """River has no typing notices. An error would show in the chat."""

    async def on_displayed(self, message_id, thread=None):
        """River has no read markers either."""


class RiverContacts(LegacyRoster[RiverContact]):
    async def create(self, legacy_id):
        # Slidge asks this for any address that a client writes to.
        raise XMPPError("item-not-found", "No River member with this address is known.")

    def add(self, member_id, key, name):
        """The contact for a River member, under their current name."""
        legacy_id = contact_id(member_id, key)
        contact = self.get(legacy_id)
        if contact is None:
            contact = self._create(legacy_id, name=name)
        contact.name = name  # also in the room
        if contact.key != key:
            contact.extra_attributes["key"] = key  # the id has it in lowercase
        return contact
