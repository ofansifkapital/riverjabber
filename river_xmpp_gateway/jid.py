"""JID construction and sanitization for River ↔ XMPP identity mapping.

Each River user is represented in XMPP as:

    {sanitized_nickname}.{MEMBERID}@riverjabber.localhost

Where MEMBERID is the 8-character base32 truncated MemberId from River.
"""

from __future__ import annotations

import re


# Characters permitted in the localpart (nodeprep) of an XMPP JID.
# RFC 6122 Appendix A: ASCII letters, digits, and  !#$%&'*+-/=?^_`{|}~
# We additionally allow "." which is valid in localparts.
_NODEPREP_RE = re.compile(r"[^a-z0-9!#$%&'*+\-/=?^_`{|}~.@]")


def sanitize_nodeprep(s: str) -> str:
    """Sanitize a string into an XMPP nodeprep-compatible localpart.

    Rules (from PROMPT.txt):
      - Lowercase
      - Replace spaces with hyphens
      - Strip/replace characters not in XMPP nodeprep allowed set
      - If sanitized nickname is empty, use "user" as fallback

    Args:
        s: The raw string to sanitize.

    Returns:
        A nodeprep-safe string suitable for use in a JID localpart.
    """
    result = s.lower().replace(" ", "-")
    result = _NODEPREP_RE.sub("", result)
    if not result:
        result = "user"
    return result


def river_id_to_jid(nickname: str | None, member_id: str) -> str:
    """Build a full JID for a River user.

    Args:
        nickname: The user's preferred_nickname (may be None if unknown).
        member_id: The 8-character base32 MemberId (e.g., "CHKUFUD").
                   Lowercased for XMPP nodeprep compatibility.

    Returns:
        A full JID string like "alice.chkufud@riverjabber.localhost".
    """
    if nickname:
        sanitized = sanitize_nodeprep(nickname)
        localpart = f"{sanitized}.{member_id.lower()}"
    else:
        localpart = f"user.{member_id.lower()}"

    return f"{localpart}@riverjabber.localhost"


def room_name_to_muc_jid(room_name: str) -> str:
    """Build a MUC room JID from a River room name.

    Args:
        room_name: The human-readable room name.

    Returns:
        A MUC JID like "my-room@conference.riverjabber.localhost".
    """
    sanitized = sanitize_nodeprep(room_name)
    return f"{sanitized}@conference.riverjabber.localhost"
