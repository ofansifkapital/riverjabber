"""Commands for the chat with the gateway."""

from slidge.command import Command, CommandAccess

from .riverctl import riverctl


class InviteAccept(Command):
    NAME = "Accept a River invitation"
    HELP = "Join a River room. Usage: invite-accept INVITATION"
    NODE = "river_invite_accept"
    CHAT_COMMAND = "invite-accept"
    ACCESS = CommandAccess.USER_LOGGED

    async def run(self, session, ifrom, *args):
        if len(args) != 1:
            return self.HELP
        answer = await riverctl(
            "invite", "accept", "--nickname", session.user_jid.node, "--", args[0])
        key = answer["room_owner_key"]
        room = await session.rooms.create(key.lower())
        return f"You joined {room.name}\nxmpp:{room.jid}?join\nOwner key: {key}"


class RoomList(Command):
    NAME = "List your River rooms"
    HELP = "List the River rooms you are in"
    NODE = "river_room_list"
    CHAT_COMMAND = "room-list"
    ACCESS = CommandAccess.USER_LOGGED

    async def run(self, session, ifrom, *args):
        rooms = await riverctl("room", "list")
        return "\n\n".join(
            f"{room['name']}\nxmpp:{room['owner_key'].lower()}@{self.xmpp.boundjid.bare}?join\n"
            f"Owner key: {room['owner_key']}" for room in rooms) or "You are in no rooms."
