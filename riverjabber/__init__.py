import os
import asyncio
import json
import logging
from slidge import BaseGateway, BaseSession
from slidge.group import LegacyMUC, LegacyParticipant
from slidge.group.bookmarks import LegacyBookmarks
from slidge.command import Command, CommandAccess

log = logging.getLogger(__name__)


# --- HELPER FUNCTION ---
async def get_real_owner_key(lowercase_key):
    """Recovers the case-sensitive Freenet key from the lowercased XMPP address"""
    config_dir = os.path.expanduser("~/.local/share/riverjabber")
    proc = await asyncio.create_subprocess_exec(
        "riverctl", "--config-dir", config_dir, "room", "list",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE
    )
    stdout, _ = await proc.communicate()

    for line in stdout.decode().split('\n'):
        line = line.strip()
        if line.startswith("Owner key:"):
            real_key = line.split("Owner key:")[1].strip()
            if real_key.lower() == lowercase_key.lower():
                return real_key
    return lowercase_key


# --- PHASE 2: MUC & PUPPETEERING ---

class RiverBookmarks(LegacyBookmarks):
    async def fill(self):
        """Fetches joined rooms on login so Gajim knows they exist"""
        config_dir = os.path.expanduser("~/.local/share/riverjabber")
        proc = await asyncio.create_subprocess_exec(
            "riverctl", "--config-dir", config_dir, "room", "list",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, _ = await proc.communicate()

        for line in stdout.decode().split('\n'):
            line = line.strip()
            if line.startswith("Owner key:"):
                real_key = line.split("Owner key:")[1].strip()
                muc = await self.by_legacy_id(real_key.lower())
                muc.name = f"Freenet ({real_key[:8]})"

                # SLIDGE RULE #1: Do NOT start listeners here!
                # Let Gajim initiate the connection when the user opens the chat.


class RiverSession(BaseSession):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.bookmarks = RiverBookmarks(self)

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


class RiverParticipant(LegacyParticipant):
    pass


class RiverMUC(LegacyMUC):
    async def update_info(self):
        real_key = await get_real_owner_key(self.legacy_id)
        self.name = f"Freenet ({real_key[:8]})"

    async def fill_participants(self):
        """
        SLIDGE RULE #2: This MUST be an AsyncIterator that yields LegacyParticipants.
        This method is called by the framework the exact moment Gajim requests to join the room.
        """
        # Start the background task listening for new messages
        if not hasattr(self, 'stream_task'):
            self.stream_task = asyncio.create_task(self.stream_from_river())

        # Slidge requires this method to yield at least one participant to satisfy its MUC engine,
        # but Freenet doesn't give us a roster list. So, we yield nothing and exit gracefully.
        if False:
            yield

    async def stream_from_river(self):
        """Incoming: riverctl stream -> RiverMUC -> Gajim"""
        config_dir = os.path.expanduser("~/.local/share/riverjabber")
        real_key = await get_real_owner_key(self.legacy_id)

        log.info(f"Started Freenet stream listener for room: {real_key}")

        while True:
            proc = await asyncio.create_subprocess_exec(
                "riverctl", "--config-dir", config_dir,
                "message", "stream", real_key,
                "--subscribe", "--format", "json",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL
            )

            while True:
                line = await proc.stdout.readline()
                if not line:
                    break

                try:
                    raw_json = line.decode().strip()
                    log.info(f"Incoming River JSON: {raw_json}")

                    data = json.loads(raw_json)
                    author_key = data.get('author', 'Unknown')
                    nickname = data.get('nickname')
                    content = data.get('content', '')

                    # Stop the echo
                    if nickname == "riverjabber-tester":
                        continue

                    short_hash = author_key[:8]
                    display_name = f"{nickname}.{short_hash}" if nickname else short_hash

                    # SLIDGE RULE #3: Use the native caching system to fetch the user safely
                    part = await self.get_participant_by_legacy_id(author_key)

                    # Track users we have successfully introduced to Gajim
                    if not hasattr(self, '_announced_users'):
                        self._announced_users = set()

                    # Fix the "is now known as" UI bug
                    if part.nickname != display_name:
                        part.nickname = display_name

                        # Only broadcast a "nickname change" if Gajim has already met them!
                        if author_key in self._announced_users:
                            await self.update_participant(part)

                    self._announced_users.add(author_key)

                    # SLIDGE RULE #4: Deliver the message via the official MUC router
                    part.send_text(content)

                except Exception as e:
                    log.error(f"Stream decode error: {e}")
                    continue

            log.warning("Riverctl stream ended. Reconnecting in 3 seconds...")
            await asyncio.sleep(3)


# --- PHASE 1: THE GATEWAY ---

class RiverGateway(BaseGateway):
    COMPONENT_NAME = "River/Freenet Bridge"
    COMPONENT_TYPE = "river"
    GROUPS = True

    REGISTRATION_INSTRUCTIONS = "Click Register to link your account."
    REGISTRATION_FIELDS = []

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
            return "Usage: join <invite_code>"

        config_dir = os.path.expanduser("~/.local/share/riverjabber")
        proc = await asyncio.create_subprocess_exec(
            "riverctl", "--config-dir", config_dir,
            "invite", "accept", invite_code, "--nickname", "riverjabber-tester",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()

        if proc.returncode == 0:
            return f"✅ Success!\n{stdout.decode().strip()}"
        return f"❌ Failed:\n{stderr.decode().strip()}"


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
