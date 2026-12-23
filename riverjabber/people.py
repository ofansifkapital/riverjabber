"""River members, as people in a room and as XMPP contacts."""

from slidge.contact import LegacyContact, LegacyRoster
from slidge.room import LegacyParticipant
from slixmpp.exceptions import XMPPError

EXPOSES_ADDRESS = 100  # the status code that says a room shows everyone's address


def contact_id(member_id, key):
    """A member's address, up to the @. The dot tells it from the address of a room."""
    return f"{member_id}.{key}".lower()


class RiverParticipant(LegacyParticipant[LegacyContact]):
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

    def find(self, member_id):
        """The contact with this short id, or None if there is not exactly one."""
        found = [c for c in self if c.legacy_id.startswith(contact_id(member_id, ""))]
        return found[0] if len(found) == 1 else None
