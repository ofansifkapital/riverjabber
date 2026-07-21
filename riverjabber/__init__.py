import os
import asyncio
import json
import logging
from slidge import BaseGateway, BaseSession
from slidge.contact import LegacyRoster
from slidge.group import LegacyMUC, LegacyParticipant
from slidge.group.bookmarks import LegacyBookmarks
from slidge.command import Command, CommandAccess
from slixmpp.exceptions import XMPPError

log = logging.getLogger(__name__)


# --- HELPER FUNCTIONS ---

CONFIG_DIR = os.path.expanduser("~/.local/share/riverjabber")
RIVERCTL_PATH = os.environ.get(
    "RIVERCTL_PATH", os.path.expanduser("~/.cargo/bin/riverctl")
)


def _parse_room_list_output(output_text):
    """Parse ``riverctl room list`` output into (owner_key, room_name) pairs.

    Extracted as a pure function so it can be tested without a subprocess."""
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


async def _riverctl_room_list():
    """Run riverctl room list and return parsed (owner_key, room_name) pairs."""
    proc = await asyncio.create_subprocess_exec(
        RIVERCTL_PATH, "--config-dir", CONFIG_DIR, "room", "list",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await proc.communicate()
    return _parse_room_list_output(stdout.decode())


async def get_real_owner_key(lowercase_key):
    """Recover the case-sensitive Freenet key from the lowercased XMPP address."""
    rooms = await _riverctl_room_list()
    for real_key, _name in rooms:
        if real_key.lower() == lowercase_key.lower():
            return real_key
    return lowercase_key


async def get_room_name(owner_key):
    """Return the human-readable River room name for an owner key, or None."""
    rooms = await _riverctl_room_list()
    for real_key, name in rooms:
        if real_key == owner_key:
            return name
    return None


# --- PHASE 2: MUC & PUPPETEERING ---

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

    Returns ``(event_type, message_id, content, author_key, nickname)``
    where *event_type* is the JSONL ``type`` field (``"message"``,
    ``"edit"``, ``"delete"``, or a future/unknown type), *message_id* is
    ``str(data["message_id"])`` or ``None`` when absent, and *content* has
    already been passed through :func:`_apply_reply_to`.

    Extracted as a pure function so it can be tested without slidge or
    River subprocess infrastructure.  Per ADR-021, only ``type:"message"``
    is actively handled; ``"edit"`` and ``"delete"`` are returned so the
    caller can log them and pass through as plain messages for forward
    compatibility (riverctl README: "Bridges should key off ``type`` and
    tolerate unknown future types").
    """
    event_type = data.get("type", "message")
    raw_msg_id = data.get("message_id")
    message_id = str(raw_msg_id) if raw_msg_id is not None else None
    author_key = data.get("author", "Unknown")
    nickname = data.get("nickname", "")
    content = data.get("content", "")
    content = _apply_reply_to(content, data.get("reply_to"))
    return (event_type, message_id, content, author_key, nickname)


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
        """Incoming: riverctl stream -> RiverMUC -> XMPP client"""
        real_key = await get_real_owner_key(self.legacy_id)

        log.info(f"Started Freenet stream listener for room: {real_key}")

        self._stream_proc = None

        while True:
            proc = await asyncio.create_subprocess_exec(
                RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
                "message", "stream", real_key,
                "--subscribe", "--format", "json",
                "--initial-messages", "100",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL
            )
            self._stream_proc = proc
            self.session._stream_procs[self.legacy_id] = proc

            while True:
                line = await proc.stdout.readline()
                if not line:
                    break

                try:
                    raw_json = line.decode().strip()
                    log.info(f"Incoming River JSON: {raw_json}")

                    data = json.loads(raw_json)
                    event_type, message_id, content, author_key, \
                        nickname = _parse_stream_event(data)

                    # Per ADR-021: branch on the ``type`` field.  Only
                    # ``type:"message"`` is actively handled; ``"edit"`` and
                    # ``"delete"`` are logged and passed through as plain
                    # messages for forward compatibility.  Unknown future
                    # types get the same treatment (riverctl README:
                    # "Bridges should key off type and tolerate unknown
                    # future types").
                    if event_type not in ("message", "edit", "delete"):
                        log.warning(
                            "Unknown stream event type %r, passing through "
                            "as message: %s", event_type, raw_json
                        )
                    elif event_type in ("edit", "delete"):
                        log.info(
                            "Stream event type=%s message_id=%s — not yet "
                            "handled, passing through as message (ADR-023/"
                            "ADR-024 will handle these)",
                            event_type, message_id,
                        )

                    # Content-hash echo suppression: suppress only messages
                    # the gateway itself sent via on_message().  History replay
                    # messages from past sessions are never suppressed because
                    # their hashes are not in the sent set.
                    # NOTE: This mechanism is superseded by ADR-022 (id_map
                    # de-dup + author-lookup) and will be removed when ADR-022
                    # is implemented.
                    content_hash = hash(content)
                    room_hashes = self.session._sent_hashes.get(
                        self.legacy_id, set()
                    )
                    if content_hash in room_hashes:
                        room_hashes.discard(content_hash)
                        continue

                    # Handle system messages (join/leave) before participant lookup
                    # to avoid DB crashes from duplicate participant inserts.
                    # Use the system participant (room itself) to avoid DB lookups.
                    if content in ("joined the room", "left the room"):
                        display_name = f"{nickname}.{author_key[:8]}"
                        msg = f"{display_name}: {content}"
                        self.get_system_participant().send_text(
                            msg, legacy_msg_id=message_id,
                        )
                        continue

                    short_hash = author_key[:8]
                    display_name = f"{nickname}.{short_hash}" if nickname else short_hash

                    # Use slidge's get_participant with store=False to create
                    # in-memory participants without DB persistence (ADR-011).
                    # get_participant handles DB lookup for re-encountered
                    # occupant_ids and creates new ones in memory when store=False.
                    part = await self.get_participant(
                        display_name, occupant_id=author_key, store=False
                    )

                    # Update nickname if it changed (no update_participant needed
                    # in slidge 0.4.0+ — just set the attribute directly)
                    if part.nickname != display_name:
                        part.nickname = display_name

                    # Deliver the message via the official MUC router.
                    # Per ADR-021: thread the River message_id as
                    # legacy_msg_id so slidge populates id_map and the MAM
                    # archive, enabling de-dup (ADR-022), edits (ADR-023),
                    # and reactions (ADR-024).
                    part.send_text(content, legacy_msg_id=message_id)

                except Exception as e:
                    log.error(f"Stream decode error: {e}")
                    # After a DB error, the SQLAlchemy session is corrupted.
                    # Break out to restart the riverctl subprocess, which will
                    # create a fresh Room object with a clean session.
                    break

            log.warning("Riverctl stream ended. Reconnecting in 3 seconds...")
            await asyncio.sleep(3)


# --- PHASE 1: THE GATEWAY ---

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


class CmdJoin(Command):
    NAME = "Join"
    HELP = "Join a River room. Usage: join <invite_code>"
    NODE = "river_join"
    CHAT_COMMAND = "join"
    ACCESS = CommandAccess.USER

    async def run(self, session, ifrom, *args, **kwargs):
        invite_code = args[0] if args else ""

        if not invite_code:
            return (
                "Usage: join <invite_code>\n\n"
                "Paste the invite code after 'join ' to join a River room.\n"
                f"Your XMPP username '{session.user_jid.node}' will be used as your nickname."
            )

        nickname = session.user_jid.node
        return await self._do_join(session, invite_code, nickname)

    async def _do_join(self, session, invite_code, nickname):
        """Execute the actual join: accept invite, store nickname, update room name."""
        if not invite_code:
            return "Error: invite code is required."

        # Step 1: Accept the invite
        proc = await asyncio.create_subprocess_exec(
            RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
            "invite", "accept", invite_code, "--nickname", nickname,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()

        if proc.returncode != 0:
            return f"❌ Failed to accept invite:\n{stderr.decode().strip()}"

        # Parse the output to find the owner key.
        stdout_text = stdout.decode()
        owner_key = _parse_owner_key_from_invite_output(stdout_text)

        if not owner_key:
            return f"✅ Invite accepted, but couldn't parse owner key.\n{stdout_text.strip()}"

        # Step 2: Store the nickname and room name
        muc = await session.bookmarks.by_legacy_id(owner_key.lower())
        muc.user_nick = nickname
        room_name = await get_room_name(owner_key)
        if room_name:
            muc.name = f"{room_name}.{owner_key[:8]} (FNRiver)"

        return (
            f"✅ Joined room successfully!\n"
            f"  Owner key: {owner_key}\n"
            f"  Nickname: {nickname}\n"
            f"  Join: xmpp:{owner_key.lower()}@riverjabber.localhost?join"
        )


class CmdRooms(Command):
    NAME = "Rooms"
    HELP = "List all joined River rooms. Usage: rooms"
    NODE = "river_rooms"
    CHAT_COMMAND = "rooms"
    ACCESS = CommandAccess.USER

    async def run(self, session, ifrom, *args, **kwargs):
        try:
            rooms = await _riverctl_room_list()
        except Exception:
            return "Error fetching rooms."

        if not rooms:
            return "No joined rooms."

        lines = [f"{len(rooms)} room(s) found:", ""]
        for real_key, room_name in rooms:
            lower_key = real_key.lower()
            lines.append(f"  {room_name}")
            lines.append(f"    Join: xmpp:{lower_key}@riverjabber.localhost?join")
            lines.append(f"    Owner key: {real_key}")

        return "\n".join(lines)
