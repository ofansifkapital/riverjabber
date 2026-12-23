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


class RiverContacts(LegacyRoster[LegacyContact]):
    async def create(self, legacy_id):
        # Slidge asks this for any address that a client writes to.
        raise XMPPError("item-not-found", "No River member with this address is known.")

    def add(self, member_id, key, name):
        """The contact for a River member, under their current name."""
        legacy_id = contact_id(member_id, key)
        contact = self.get(legacy_id)
        if contact is None:
            return self._create(legacy_id, name=name)
        contact.name = name  # also in the room
        return contact
