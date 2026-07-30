"""riverctl subprocess wrappers and output-parsing functions.

All pure parsing functions live here so they can be tested without
spawning subprocesses or importing slidge.
"""

import asyncio
import json
import logging

from .settings import CONFIG_DIR, RIVERCTL_PATH

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pure parsing functions (testable without subprocess or slidge)
# ---------------------------------------------------------------------------

def _parse_room_list_output(output_text):
    """Parse ``riverctl room list`` **human-format** output into
    ``(owner_key, room_name)`` pairs.

    Kept for backward compatibility with existing tests.  New code should
    use :func:`_parse_room_list_json` instead, which also extracts
    ``self_member_id`` (ADR-022)."""
    rooms = []
    current_name = None

    for line in output_text.split('\n'):
        line = line.strip()
        if line.startswith("Room:"):
            current_name = line.split(":", 1)[1].strip()
        elif "owner key:" in line.lower() and current_name:
            real_key = line.split(":", 1)[1].strip()
            rooms.append((real_key, current_name))
            current_name = None  # reset for next room

    return rooms


def _parse_room_list_json(output_text):
    """Parse ``riverctl room list --format json`` output.

    Returns a list of ``(owner_key, room_name, self_member_id)`` tuples.

    *self_member_id* is the River `MemberId` that appears in the ``author``
    field of messages we send (ADR-022 echo suppression).  It is ``None``
    when the field is absent (e.g. older riverctl versions that predate
    freenet/river#438).

    Pure function — testable without a subprocess or slidge.
    """
    data = json.loads(output_text)
    rooms = []
    for room in data:
        owner_key = room.get("owner_key", "")
        room_name = room.get("name", "")
        self_member_id = room.get("self_member_id")
        rooms.append((owner_key, room_name, self_member_id))
    return rooms


def _apply_reply_to(content, reply_to):
    """Prepend ``> `` quoted preview when a message is a reply (D14).

    Pure function, testable without River or XMPP infrastructure."""
    if reply_to:
        preview = reply_to.get('preview', '')
        if preview:
            return f"> {preview}\n\n{content}"
    return content


def _parse_stream_event(data):
    """Parse a single riverctl JSONL event dict into a structured tuple.

    Returns ``(event_type, message_id, content, author_key, nickname,
    reactions)`` where *event_type* is the JSONL ``type`` field
    (``"message"``, ``"edit"``, ``"delete"``, ``"reaction"``, or a
    future/unknown type), *message_id* is ``str(data["message_id"])`` or
    ``None`` when absent, *content* has already been passed through
    :func:`_apply_reply_to`, and *reactions* is the ``reactions`` dict
    (``{emoji: count}``) or ``{}`` when absent.

    Extracted as a pure function so it can be tested without slidge or
    River subprocess infrastructure.  Per ADR-021/023, ``type:"message"``
    is handled by the normal delivery path, ``type:"edit"`` is bridged as
    a XEP-0308 correction via ``part.correct()``, and ``type:"delete"`` is
    logged and skipped (future work).  Per ADR-024, ``type:"reaction"`` is
    bridged as a XEP-0444 reaction update via ``part.react()``.  Unknown
    future types are returned so the caller can log them and pass through
    as plain messages for forward compatibility (riverctl README: "Bridges
    should key off ``type`` and tolerate unknown future types").
    """
    event_type = data.get("type", "message")
    raw_msg_id = data.get("message_id")
    message_id = str(raw_msg_id) if raw_msg_id is not None else None
    author_key = data.get("author", "Unknown")
    nickname = data.get("nickname", "")
    content = data.get("content", "")
    content = _apply_reply_to(content, data.get("reply_to"))
    reactions = data.get("reactions", {})
    return (event_type, message_id, content, author_key, nickname, reactions)


def _parse_owner_key_from_invite_output(stdout_text):
    """Parse owner key from ``riverctl invite accept`` output.

    The output format varies by riverctl version:
      "Owner key: <base58key>"  or  "Room owner key: <base58key>"

    Returns the owner key string or None."""
    for line in stdout_text.split('\n'):
        line = line.strip()
        if "owner key:" in line.lower():
            return line.split(":", 1)[1].strip()
    return None


# ---------------------------------------------------------------------------
# Async subprocess wrappers
# ---------------------------------------------------------------------------

async def _riverctl_room_list():
    """Run ``riverctl room list --format json`` and return parsed tuples.

    Returns ``(owner_key, room_name, self_member_id)`` triples
    (ADR-022).  Uses JSON format so we get ``self_member_id`` alongside
    the room name and owner key in a single call.
    """
    proc = await asyncio.create_subprocess_exec(
        RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
        "room", "list", "--format", "json",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await proc.communicate()
    return _parse_room_list_json(stdout.decode())


async def get_real_owner_key(lowercase_key):
    """Recover the case-sensitive Freenet key from the lowercased XMPP address."""
    rooms = await _riverctl_room_list()
    for real_key, _name, _member_id in rooms:
        if real_key.lower() == lowercase_key.lower():
            return real_key
    return lowercase_key


async def get_room_name(owner_key):
    """Return the human-readable River room name for an owner key, or None."""
    rooms = await _riverctl_room_list()
    for real_key, name, _member_id in rooms:
        if real_key == owner_key:
            return name
    return None


async def get_own_member_id(owner_key):
    """Return our own ``MemberId`` for a specific room, or None.

    Looks up the ``self_member_id`` field from ``riverctl room list
    --format json`` for the room matching *owner_key*.  Used by
    :func:`handle_stream` to refresh ``_own_author`` on each stream
    (re)start — this catches the case where the user leaves and
    rejoins a room with a new invite code, which gives them a new
    signing key and thus a new ``MemberId`` (ADR-022).
    """
    rooms = await _riverctl_room_list()
    for real_key, _name, member_id in rooms:
        if real_key == owner_key:
            return member_id
    return None


# ---------------------------------------------------------------------------
# Async subprocess wrappers — outgoing write commands (ADR-026)
# ---------------------------------------------------------------------------

async def send_message(owner_key, text):
    """Send a new message to a River room via ``riverctl message send``.

    Uses ``--`` so clap treats *text* as a positional value even when
    it begins with ``-`` (e.g. Markdown bullet lists, option-like
    strings).  ``--format json`` is placed before ``--`` so clap
    recognises it as an option, not a post-``--`` positional.
    """
    proc = await asyncio.create_subprocess_exec(
        RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
        "--format", "json",
        "message", "send", "--", owner_key, text,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise Exception(
            f"River failed to send: {stderr.decode().strip()}"
        )


async def edit_message(owner_key, message_id, text):
    """Edit an existing River message via ``riverctl message edit``.

    Uses ``--`` so clap treats negative *message_id* values (e.g.
    ``-8205672813333549473``) as positionals, not flags.
    """
    proc = await asyncio.create_subprocess_exec(
        RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
        "--format", "json",
        "message", "edit", "--", owner_key, str(message_id), text,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise Exception(
            f"River failed to edit: {stderr.decode().strip()}"
        )


async def react_message(owner_key, message_id, emoji):
    """React to a River message via ``riverctl message react``.

    Returns True on success, False on failure (caller only records
    the reaction in _our_reactions on success).
    """
    proc = await asyncio.create_subprocess_exec(
        RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
        "message", "react", "--",
        owner_key, str(message_id), emoji,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        log.error("Failed to react %s on msg %s: %s",
                  emoji, message_id, stderr.decode())
        return False
    return True


async def unreact_message(owner_key, message_id, emoji):
    """Remove a reaction from a River message via ``riverctl message unreact``.

    Returns True on success, False on failure.
    """
    proc = await asyncio.create_subprocess_exec(
        RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
        "message", "unreact", "--",
        owner_key, str(message_id), emoji,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        log.error("Failed to unreact %s on msg %s: %s",
                  emoji, message_id, stderr.decode())
        return False
    return True


async def leave_room(owner_key):
    """Leave a River room via ``riverctl room leave``.

    Returns True on success, False on failure.
    """
    proc = await asyncio.create_subprocess_exec(
        RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
        "room", "leave", owner_key,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        log.error("Failed to leave room %s: %s",
                  owner_key, stderr.decode())
        return False
    return True
