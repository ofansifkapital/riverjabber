"""River/Freenet → XMPP gateway via slidge.

This module is the slidge entry point (``--legacy-module riverjabber``).
It wires the gateway class hierarchy and delegates supporting code to
sibling modules:

- :mod:`riverjabber.settings`   — shared constants
- :mod:`riverjabber.riverctl`   — riverctl subprocess wrappers + parsing
- :mod:`riverjabber.stream`     — incoming stream event loop (ADR-022–024)
- :mod:`riverjabber.commands`   — XMPP chat commands (join, rooms)
"""

import os
import asyncio
import json
import logging

from slidge import BaseGateway, BaseSession
from slidge.contact import LegacyRoster
from slidge.group import LegacyMUC, LegacyParticipant
from slidge.group.bookmarks import LegacyBookmarks
from slixmpp.exceptions import XMPPError

from .settings import CONFIG_DIR, RIVERCTL_PATH
from .riverctl import (
    _riverctl_room_list,
    get_real_owner_key,
    get_room_name,
    _parse_room_list_output,
    _apply_reply_to,
    _parse_stream_event,
    _parse_owner_key_from_invite_output,
)
from .stream import handle_stream
from .commands import CmdJoin, CmdRooms

log = logging.getLogger(__name__)

# Re-export pure functions for backward-compatible test imports.
__all__ = [
    "_parse_room_list_output",
    "_apply_reply_to",
    "_parse_stream_event",
    "_parse_owner_key_from_invite_output",
]


# ---------------------------------------------------------------------------
# Slidge class hierarchy
# ---------------------------------------------------------------------------

class RiverRoster(LegacyRoster):
    """Prevent slidge from auto-creating 1:1 contacts for room JIDs.

    When XMPP clients send exploratory IQs (vCard, disco#info) to bare
    room JIDs before joining, slidge's dispatcher routes them to the
    Contact handler, which calls contacts.by_legacy_id() and lazily
    creates a Contact with the room JID. That stray Contact then steals
    all future disco#info responses, causing clients to show the
    gateway's COMPONENT_NAME instead of the room name."""

    async def jid_username_to_legacy_id(self, username):
        raise XMPPError(
            condition="item-not-found",
            text="RiverJabber only supports MUCs, not 1:1 contacts.",
        )

    async def by_legacy_id(self, legacy_id):
        raise XMPPError(
            condition="item-not-found",
            text="RiverJabber only supports MUCs.",
        )


class RiverBookmarks(LegacyBookmarks):
    async def fill(self):
        """Fetches joined rooms on login so the client knows they exist"""
        rooms = await _riverctl_room_list()
        for real_key, room_name in rooms:
            muc = await self.by_legacy_id(real_key.lower())
            muc.name = f"{room_name}.{real_key[:8]} (FNRiver)"

            # SLIDGE RULE #1: Do NOT start listeners here!
            # Let the client initiate the connection when the user opens the chat.


class RiverSession(BaseSession):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.bookmarks = RiverBookmarks(self)
        # Track stream tasks and subprocesses keyed by lowercased room legacy_id
        self._stream_tasks = {}
        self._stream_procs = {}
        # Content-hash echo suppression: messages sent via on_message() are stashed
        # here so their echoes can be suppressed when they arrive on the stream.
        # History replay messages are never suppressed because they were sent in
        # past sessions and their hashes are not in this set.
        self._sent_hashes = {}  # legacy_id → set of hash(content)

    async def login(self, psw=None):
        return "Connected to River Gateway successfully!"


class RiverParticipant(LegacyParticipant):
    pass


class RiverMUC(LegacyMUC):
    async def update_info(self):
        real_key = await get_real_owner_key(self.legacy_id)
        room_name = await get_room_name(real_key)
        if room_name:
            self.name = f"{room_name}.{real_key[:8]} (FNRiver)"

    async def on_leave(self):
        """Leave a River room when the user runs the LeaveGroup command.

        In slidge 0.4.0+, the LeaveGroup command calls MUC.on_leave()
        instead of session.on_leave_group(). This method replaces the
        old on_leave_space() on RiverSession.
        """
        legacy_id = self.legacy_id
        real_key = await get_real_owner_key(legacy_id)
        log.info("on_leave: leaving room %s (real_key=%s)", legacy_id, real_key)

        # Leave the River room
        proc = await asyncio.create_subprocess_exec(
            RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
            "room", "leave", real_key,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            log.error(f"Failed to leave room {real_key}: {stderr.decode()}")
        else:
            log.info("Successfully left room %s via riverctl", real_key)

        # Cancel the stream task and kill the subprocess for this room.
        task = self.session._stream_tasks.pop(legacy_id, None)
        if task and not task.done():
            task.cancel()
            log.info(f"Cancelled stream task for room {real_key}")
        else:
            log.warning("No active stream_task found for room %s", real_key)

        # Kill the riverctl subprocess if it's still running
        subproc = self.session._stream_procs.pop(legacy_id, None)
        if subproc is not None:
            try:
                subproc.kill()
                await subproc.wait()
            except ProcessLookupError:
                pass
            log.info(f"Killed stream subprocess for room {real_key}")
        else:
            log.warning("No stream subprocess found for room %s", real_key)

        # Remove the room from rooms.json (riverctl room leave may be a stub).
        rooms_path = os.path.expanduser("~/.local/share/riverjabber/rooms.json")
        try:
            with open(rooms_path, 'r') as f:
                rooms_data = json.load(f)
            if real_key in rooms_data.get("rooms", {}):
                del rooms_data["rooms"][real_key]
                with open(rooms_path, 'w') as f:
                    json.dump(rooms_data, f, indent=2)
                log.info(f"Removed room {real_key} from rooms.json")
        except Exception as e:
            log.error("Failed to remove room %s from rooms.json: %s", real_key, e)

        # slidge's LeaveGroup command already removes the bookmark

    async def on_message(self, message):
        """Outgoing: XMPP client -> River Gateway -> riverctl send

        In slidge 0.4.0+, the dispatcher calls recipient.on_message()
        instead of session.on_text(). The message is an XMPPTextMessage
        with a .body attribute containing the text.
        """
        real_key = await get_real_owner_key(self.legacy_id)
        text = message.body

        # Stash content hash BEFORE sending so the echo can be suppressed
        # when it arrives on the stream.  This prevents a race: if we
        # stashed after the subprocess, the echo might arrive first.
        content_hash = hash(text)
        self.session._sent_hashes.setdefault(self.legacy_id, set()).add(content_hash)

        proc = await asyncio.create_subprocess_exec(
            RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
            "message", "send", real_key, text, "--format", "json",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()

        if proc.returncode != 0:
            # Send failed — the message will never echo, so discard the hash
            self.session._sent_hashes.get(self.legacy_id, set()).discard(content_hash)
            log.error(f"Failed to send message: {stderr.decode()}")
            raise Exception(f"River failed to send: {stderr.decode().strip()}")

    async def fill_participants(self):
        """
        SLIDGE RULE #2: This MUST be an AsyncIterator that yields LegacyParticipants.
        This method is called by the framework the exact moment Gajim requests to join the room.
        """
        # Start the background task listening for new messages
        if not hasattr(self, 'stream_task'):
            self.stream_task = asyncio.create_task(self.stream_from_river())
            self.session._stream_tasks[self.legacy_id] = self.stream_task

        # Yield the user's own participant with OWNER affiliation and MODERATOR role
        user_part = await self.get_user_participant()
        user_part.affiliation = "owner"
        user_part.role = "moderator"
        yield user_part

    async def stream_from_river(self):
        """Incoming: riverctl stream → XMPP client.

        Thin wrapper that delegates to :func:`riverjabber.stream.handle_stream`
        so the stream event loop can grow independently with each ADR.
        """
        await handle_stream(self)


# ---------------------------------------------------------------------------
# Gateway entry point
# ---------------------------------------------------------------------------

class RiverGateway(BaseGateway):
    COMPONENT_NAME = "River/Freenet Bridge"
    COMPONENT_TYPE = "river"
    GROUPS = True

    REGISTRATION_INSTRUCTIONS = "Click Register to link your account."
    REGISTRATION_FIELDS = []

    ROSTER_CLASS = RiverRoster
    SESSION_CLASS = RiverSession
    ROOM_CLASS = RiverMUC
    PARTICIPANT_CLASS = RiverParticipant

    async def validate(self, user_jid, registration_form):
        return {}
