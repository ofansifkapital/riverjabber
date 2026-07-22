"""XMPP chat commands: join and rooms listing.

These are slidge :class:`Command` subclasses exposed to the XMPP client
as ad-hoc commands or chat commands.
"""

import asyncio

from slidge.command import Command, CommandAccess

from .settings import CONFIG_DIR, RIVERCTL_PATH
from .riverctl import (
    _parse_owner_key_from_invite_output,
    _riverctl_room_list,
    get_room_name,
    get_own_member_id,
)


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

        # ADR-022: refresh our own MemberId for this room.  Joining with
        # a new invite code gives us a new signing key → new MemberId.
        # handle_stream() also refreshes this, but updating it here means
        # it's correct even before the user opens the room.
        own_member_id = await get_own_member_id(owner_key)
        if own_member_id:
            session._own_author[owner_key.lower()] = own_member_id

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
        for real_key, room_name, _member_id in rooms:
            lower_key = real_key.lower()
            lines.append(f"  {room_name}")
            lines.append(f"    Join: xmpp:{lower_key}@riverjabber.localhost?join")
            lines.append(f"    Owner key: {real_key}")

        return "\n".join(lines)
