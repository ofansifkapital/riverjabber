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


async def _riverctl_room_list():
    """Run riverctl room list and return parsed (owner_key, room_name) pairs."""
    proc = await asyncio.create_subprocess_exec(
        "riverctl", "--config-dir", CONFIG_DIR, "room", "list",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await proc.communicate()

    rooms = []
    current_name = None

    for line in stdout.decode().split('\n'):
        line = line.strip()
        if line.startswith("Room:"):
            current_name = line.split(":", 1)[1].strip()
        elif "owner key:" in line.lower() and current_name:
            real_key = line.split(":", 1)[1].strip()
            rooms.append((real_key, current_name))
            current_name = None  # reset for next room

    return rooms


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

    async def login(self, psw=None):
        return "Connected to River Gateway successfully!"

    async def on_text(self, chat, text, *args, **kwargs):
        """Outgoing: Gajim -> River Gateway -> riverctl send"""
        config_dir = os.path.expanduser("~/.local/share/riverjabber")
        real_key = await get_real_owner_key(chat.legacy_id)

        proc = await asyncio.create_subprocess_exec(
            "riverctl", "--config-dir", config_dir,
            "message", "send", real_key, text, "--format", "json",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()

        if proc.returncode != 0:
            log.error(f"Failed to send message: {stderr.decode()}")
            raise Exception(f"River failed to send: {stderr.decode().strip()}")

    async def on_leave_group(self, legacy_id):
        """Leave a River room when the user runs the LeaveGroup command."""
        log.info("on_leave_group called with legacy_id=%s", legacy_id)
        real_key = await get_real_owner_key(legacy_id)
        log.info("on_leave_group resolved real_key=%s", real_key)
        config_dir = os.path.expanduser("~/.local/share/riverjabber")

        # Leave the River room
        proc = await asyncio.create_subprocess_exec(
            "riverctl", "--config-dir", config_dir,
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
        # Look up from session dicts — by_legacy_id() creates a new muc wrapper.
        task = self._stream_tasks.pop(legacy_id, None)
        if task and not task.done():
            task.cancel()
            log.info(f"Cancelled stream task for room {real_key}")
        else:
            log.warning("No active stream_task found for room %s", real_key)

        # Kill the riverctl subprocess if it's still running
        subproc = self._stream_procs.pop(legacy_id, None)
        if subproc is not None:
            try:
                subproc.kill()
                await subproc.wait()
            except ProcessLookupError:
                pass
            log.info(f"Killed stream subprocess for room {real_key}")
        else:
            log.warning("No stream subprocess found for room %s", real_key)

        # Remove the room from rooms.json (riverctl room leave is a stub).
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


class RiverParticipant(LegacyParticipant):
    pass


class RiverMUC(LegacyMUC):
    async def update_info(self):
        real_key = await get_real_owner_key(self.legacy_id)
        room_name = await get_room_name(real_key)
        if room_name:
            self.name = f"{room_name}.{real_key[:8]} (FNRiver)"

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
        """Incoming: riverctl stream -> RiverMUC -> Gajim"""
        config_dir = os.path.expanduser("~/.local/share/riverjabber")
        real_key = await get_real_owner_key(self.legacy_id)

        log.info(f"Started Freenet stream listener for room: {real_key}")

        self._stream_proc = None

        while True:
            proc = await asyncio.create_subprocess_exec(
                "riverctl", "--config-dir", config_dir,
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
                    author_key = data.get('author', 'Unknown')
                    nickname = data.get('nickname', '')
                    content = data.get('content', '')

                    # If this message is a reply, prepend the quoted text
                    # with "> " markers + double newline (D14).
                    reply_to = data.get('reply_to')
                    if reply_to:
                        preview = reply_to.get('preview', '')
                        if preview:
                            content = f"> {preview}\n\n{content}"

                    # Echo suppression: compare full display name
                    my_member_id = getattr(self, '_my_member_id', None)
                    if my_member_id:
                        # Precise mode: compare nickname.member_id
                        my_full = f"{self.user_nick}.{my_member_id}"
                        display_name = f"{nickname}.{author_key[:8]}"
                        if display_name == my_full:
                            continue
                    else:
                        # Fallback mode: compare raw nickname only; log once per room
                        if not hasattr(self, '_echo_fallback_logged'):
                            log.warning(
                                "Echo suppression in fallback mode for room %s "
                                "(no _my_member_id available); comparing raw nickname only",
                                self.legacy_id
                            )
                            self._echo_fallback_logged = True
                        if nickname == self.user_nick:
                            continue

                    # Handle system messages (join/leave) before participant lookup
                    # to avoid DB crashes from duplicate participant inserts.
                    # Use the system participant (room itself) to avoid DB lookups.
                    if content in ("joined the room", "left the room"):
                        display_name = f"{nickname}.{author_key[:8]}"
                        msg = f"{display_name}: {content}"
                        self.get_system_participant().send_text(msg)
                        continue

                    short_hash = author_key[:8]
                    display_name = f"{nickname}.{short_hash}" if nickname else short_hash

                    # Use in-memory participant cache keyed by River member ID
                    # to avoid DB crashes from slidge's contact-based system.
                    if not hasattr(self, '_participant_cache'):
                        self._participant_cache = {}
                    if not hasattr(self, '_announced_users'):
                        self._announced_users = set()

                    if author_key in self._participant_cache:
                        part = self._participant_cache[author_key]
                    else:
                        from slidge.db.models import Participant as ParticipantModel
                        part = RiverParticipant(
                            self,
                            ParticipantModel(
                                room=self.stored,
                                nickname=display_name,
                                occupant_id=author_key,
                            ),
                        )
                        self._participant_cache[author_key] = part

                    # Fix the "is now known as" UI bug
                    if part.nickname != display_name:
                        part.nickname = display_name

                        # Only broadcast a "nickname change" if Gajim has already met them!
                        if author_key in self._announced_users:
                            await self.update_participant(part)

                    self._announced_users.add(author_key)

                    # Deliver the message via the official MUC router
                    part.send_text(content)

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
        """Execute the actual join: accept invite, store nickname, discover member_id."""
        if not invite_code:
            return "Error: invite code is required."

        config_dir = os.path.expanduser("~/.local/share/riverjabber")

        # Step 1: Accept the invite
        proc = await asyncio.create_subprocess_exec(
            "riverctl", "--config-dir", config_dir,
            "invite", "accept", invite_code, "--nickname", nickname,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()

        if proc.returncode != 0:
            return f"❌ Failed to accept invite:\n{stderr.decode().strip()}"

        # Parse the output to find the owner key.
        # The output format varies by riverctl version:
        #   "Owner key: <base58key>"  or  "Room owner key: <base58key>"
        stdout_text = stdout.decode()
        owner_key = None
        for line in stdout_text.split('\n'):
            line = line.strip()
            if "owner key:" in line.lower():
                owner_key = line.split(":", 1)[1].strip()
                break

        if not owner_key:
            return f"✅ Invite accepted, but couldn't parse owner key.\n{stdout_text.strip()}"

        # Step 2: Store the nickname and room name
        muc = await session.bookmarks.by_legacy_id(owner_key.lower())
        muc.user_nick = nickname
        room_name = await get_room_name(owner_key)
        if room_name:
            muc.name = f"{room_name}.{owner_key[:8]} (FNRiver)"

        # Step 3: Discover our own member_id for precise echo suppression
        try:
            member_proc = await asyncio.create_subprocess_exec(
                "riverctl", "--config-dir", config_dir,
                "member", "list", owner_key, "--format", "json",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            member_stdout, member_stderr = await member_proc.communicate()

            if member_proc.returncode == 0 and member_stdout:
                members = json.loads(member_stdout.decode())
                # member list output may be a list or a dict with a "members" key
                if isinstance(members, list):
                    member_list = members
                elif isinstance(members, dict):
                    member_list = members.get("members", [])
                else:
                    member_list = []

                for m in member_list:
                    if m.get("nickname") == nickname:
                        muc._my_member_id = m.get("member_id")
                        log.info(
                            f"Discovered member_id={muc._my_member_id} for nickname={nickname}"
                        )
                        break
                else:
                    muc._my_member_id = None
                    log.warning(f"No member entry found for nickname={nickname}")
        except Exception as e:
            muc._my_member_id = None
            log.warning(f"Failed to discover member_id: {e}")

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
        config_dir = os.path.expanduser("~/.local/share/riverjabber")
        proc = await asyncio.create_subprocess_exec(
            "riverctl", "--config-dir", config_dir, "room", "list",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()

        if proc.returncode == 0:
            return stdout.decode().strip()
        return "Error fetching rooms."
