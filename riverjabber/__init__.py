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
from collections import deque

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
    _parse_room_list_json,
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
    "_parse_room_list_json",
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
        """Fetches joined rooms on login so the client knows they exist.

        Also populates ``session._own_author`` with our per-room
        ``MemberId`` (from ``self_member_id`` in the JSON output) so the
        stream handler can identify and silently archive our own echoes
        (ADR-022).
        """
        rooms = await _riverctl_room_list()
        for real_key, room_name, self_member_id in rooms:
            muc = await self.by_legacy_id(real_key.lower())
            muc.name = f"{room_name}.{real_key[:8]} (FNRiver)"

            # ADR-022: record our own MemberId for echo suppression.
            # self_member_id is None on older riverctl; the echo
            # fallback simply won't fire until we upgrade.
            if self_member_id:
                self.session._own_author[real_key.lower()] = self_member_id
                log.debug(
                    "Recorded own MemberId for room %s: %s",
                    real_key, self_member_id,
                )

            # SLIDGE RULE #1: Do NOT start listeners here!
            # Let the client initiate the connection when the user opens the chat.


class RiverSession(BaseSession):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.bookmarks = RiverBookmarks(self)
        # Track stream tasks and subprocesses keyed by lowercased room legacy_id
        self._stream_tasks = {}
        self._stream_procs = {}
        # ADR-022: in-memory fast-path cache for replay de-dup.
        # legacy_id → set of message_id strings already delivered.
        # Checked before the id_map DB query to avoid a SQLite read on
        # every replayed message during same-process reconnects.
        self._seen_ids = {}
        # ADR-022: our own per-room MemberId, populated from
        # self_member_id in riverctl room list --format json during
        # RiverBookmarks.fill().  Used for echo suppression: when a
        # type:"message" event has author == our MemberId and its
        # message_id is not yet in id_map/_seen_ids, it is the echo of
        # a message we just sent — archive it silently (archive_only=True)
        # instead of delivering a duplicate to the XMPP client.
        self._own_author = {}  # legacy_id → MemberId string
        # ADR-023/024: pending XMPP ids for user-sent messages that
        # have not yet been echoed back by River.  When on_message()
        # sends a message via riverctl, it can't return the River
        # message_id (riverctl doesn't provide it).  The dispatcher
        # calls echo() after on_message() returns; we stash a tuple of
        # (xmpp_id, stanza_id) here:
        # - xmpp_id = msg.get_id() (jabber.el's stanza id, e.g.
        #   "emacs-msg-..."), used for set_origin() → outgoing edits.
        # - stanza_id = super().echo() return value (slidge's UUID),
        #   used for set_msg() → incoming/outgoing reactions.
        # When the echo event arrives via the stream with the real
        # River message_id, we pop the stashed pair and populate
        # id_map (both GroupMessagesOrigin and GroupMessages).
        self._pending_xmpp_ids = {}  # legacy_id → deque[(str, str)]
        # ADR-024: track our own outgoing reactions per message so we
        # can call riverctl message unreact when the XMPP user removes a
        # reaction (on_react with empty emojis list).  Session-scoped —
        # lost on restart; see ADR-024 Consequences for the edge case.
        self._our_reactions = {}  # legacy_id → {message_id: set[emoji]}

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

    async def echo(self, msg, legacy_msg_id=None):
        """Override to stash XMPP ids for ADR-023 (edits) and ADR-024
        (reactions).

        The dispatcher calls echo() after on_message() returns.
        msg.get_id() is the XMPP stanza id that jabber.el assigned to
        the outgoing message (e.g. "emacs-msg-1784753748.752764").

        super().echo() returns the stanza_id element value — a UUID
        that slidge generates (since on_message() returns None, so
        legacy_msg_id is None).  jabber.el uses this stanza_id as the
        message's :server-id, which is what XEP-0444 reaction stanzas
        target.

        We stash both as a tuple in a per-room deque.  When the echo
        event arrives via the stream with the real River message_id,
        the stream handler pops the stashed pair and populates id_map:

        - set_origin(river_id, xmpp_id) → GroupMessagesOrigin table,
          used by _xmpp_msg_id_to_legacy() for outgoing edits (ADR-023).
        - set_msg(river_id, [stanza_id]) → GroupMessages table, used by
          _legacy_to_xmpp() for incoming reactions (ADR-024) and by
          _xmpp_msg_id_to_legacy() for outgoing reactions (ADR-024).
        """
        xmpp_id = msg.get_id()
        # Don't stash for:
        # - correction/edit messages (has <replace/>) — edit echoes
        #   come back as type:"edit" and never pop the queue
        # - chat state notifications (no body) — the dispatcher calls
        #   echo() for these too, but no River echo event comes back,
        #   so stashing would misalign the FIFO queue
        is_correction = msg.get_plugin("replace", check=True) is not None
        has_body = bool(msg["body"])
        if xmpp_id and not is_correction and has_body:
            stanza_id = await super().echo(msg, legacy_msg_id)
            pending = self.session._pending_xmpp_ids.get(self.legacy_id)
            if pending is None:
                pending = deque(maxlen=50)
                self.session._pending_xmpp_ids[self.legacy_id] = pending
            pending.append((xmpp_id, stanza_id))
            log.debug(
                "Stashed pending XMPP ids for room %s: "
                "xmpp_id=%s stanza_id=%s (queue len=%d)",
                self.legacy_id, xmpp_id, stanza_id, len(pending),
            )
            return stanza_id
        return await super().echo(msg, legacy_msg_id)

    async def on_message(self, message):
        """Outgoing: XMPP client -> River Gateway -> riverctl

        In slidge 0.4.0+, the dispatcher calls recipient.on_message()
        instead of session.on_text(). The message is an XMPPTextMessage
        with a .body attribute containing the text.

        ADR-023: if ``message.replace`` is set, the XMPP client is
        editing a previously-sent message (XEP-0308).  slidge's
        dispatcher translates the XMPP ``replace`` id to the legacy
        message_id via ``_xmpp_msg_id_to_legacy()`` before calling
        ``on_message()``.  This translation queries ``id_map``'s
        ``GroupMessagesOrigin`` table, which we populate in the echo
        suppression path (``stream.py``) when River echoes back the
        real message_id.  If the lookup fails, ``message.replace``
        falls back to the raw XMPP stanza id — we log a warning.

        We call ``riverctl message edit`` instead of ``message send``.

        ADR-022: echo suppression is no longer handled here.  The stream
        handler identifies our echoes via ``_own_author`` (MemberId
        matching) and silently archives them with ``archive_only=True``.
        The old content-hash stashing (ADR-016) has been removed.
        """
        real_key = await get_real_owner_key(self.legacy_id)
        text = message.body

        # ADR-023: outgoing edit (XMPP → River)
        replace_id = message.replace
        if replace_id is not None:
            # If id_map was populated (echo suppression path), the
            # dispatcher translated the XMPP replace id to the River
            # message_id.  If not, replace_id is the raw XMPP stanza
            # id (e.g. "emacs-msg-...") and riverctl will reject it.
            try:
                int(replace_id)
            except (ValueError, TypeError):
                log.warning(
                    "replace_id=%r is not a valid River message_id — "
                    "id_map lookup failed (message was likely sent "
                    "before the gateway populated the mapping). "
                    "Edit will probably fail.",
                    replace_id,
                )
            log.info(
                "Bridging outgoing edit: riverctl message edit %s %s",
                real_key, replace_id,
            )
            # Use -- so clap treats negative message_ids (e.g.
            # -8205672813333549473) as positional values, not flags.
            # --format json must come before -- or clap treats it as
            # a positional too.
            proc = await asyncio.create_subprocess_exec(
                RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
                "--format", "json",
                "message", "edit", "--", real_key, replace_id, text,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            stdout, stderr = await proc.communicate()

            if proc.returncode != 0:
                log.error(f"Failed to edit message: {stderr.decode()}")
                raise Exception(
                    f"River failed to edit: {stderr.decode().strip()}"
                )
            return

        # Normal new-message path
        proc = await asyncio.create_subprocess_exec(
            RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
            "message", "send", real_key, text, "--format", "json",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()

        if proc.returncode != 0:
            log.error(f"Failed to send message: {stderr.decode()}")
            raise Exception(f"River failed to send: {stderr.decode().strip()}")

    async def on_react(self, legacy_msg_id, emojis, thread=None):
        """Outgoing: XMPP client → River reaction via riverctl.

        ADR-024: slidge's dispatcher calls this when the XMPP user sends
        or removes a XEP-0444 reaction.  *legacy_msg_id* is the River
        message_id (translated via id_map by the dispatcher).
        *emojis* is a list of emoji strings — an empty list means the
        user removed all their reactions.

        For non-empty *emojis*: call ``riverctl message react`` for each
        emoji and record it in ``_our_reactions`` so we know what to
        unreact when the user removes their reaction later.

        For empty *emojis*: look up what we previously reacted with in
        ``_our_reactions`` and call ``riverctl message unreact`` for each,
        then clear the set.  If the gateway restarted (cold
        ``_our_reactions``), we can't unreact — the River-side reaction
        persists until the user reacts and unreacts again (ADR-024
        Consequences).
        """
        real_key = await get_real_owner_key(self.legacy_id)
        legacy_id = self.legacy_id

        if emojis:
            # Adding/reacting with emojis
            our = self.session._our_reactions.get(legacy_id, {})
            our_set = our.get(legacy_msg_id, set())
            for emoji in emojis:
                # Use -- so clap treats negative message_ids as
                # positional values, not flags (same as ADR-023 edits).
                proc = await asyncio.create_subprocess_exec(
                    RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
                    "message", "react", "--",
                    real_key, legacy_msg_id, emoji,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                _, stderr = await proc.communicate()
                if proc.returncode != 0:
                    log.error(
                        "Failed to react %s on msg %s: %s",
                        emoji, legacy_msg_id, stderr.decode(),
                    )
                else:
                    our_set.add(emoji)
                    log.info(
                        "Reacted %s on message_id=%s via riverctl",
                        emoji, legacy_msg_id,
                    )
            our[legacy_msg_id] = our_set
            self.session._our_reactions[legacy_id] = our
        else:
            # Removing all reactions — unreact each emoji we previously
            # reacted with.
            our = self.session._our_reactions.get(legacy_id, {})
            our_set = our.pop(legacy_msg_id, set())
            if not our_set:
                log.warning(
                    "on_react with empty emojis for msg %s but no "
                    "tracked reactions (cold restart?) — cannot unreact",
                    legacy_msg_id,
                )
                return
            for emoji in our_set:
                proc = await asyncio.create_subprocess_exec(
                    RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
                    "message", "unreact", "--",
                    real_key, legacy_msg_id, emoji,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                _, stderr = await proc.communicate()
                if proc.returncode != 0:
                    log.error(
                        "Failed to unreact %s on msg %s: %s",
                        emoji, legacy_msg_id, stderr.decode(),
                    )
                else:
                    log.info(
                        "Unreacted %s on message_id=%s via riverctl",
                        emoji, legacy_msg_id,
                    )
            self.session._our_reactions[legacy_id] = our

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
