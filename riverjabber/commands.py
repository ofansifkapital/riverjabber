"""Commands for the chat with the gateway."""

from slidge.command import Command, CommandAccess
from slixmpp.exceptions import XMPPError


class InviteAccept(Command):
    NAME = "Accept a River invitation"
    HELP = "Join a River room. Usage: invite-accept INVITATION"
    NODE = "river_invite_accept"
    CHAT_COMMAND = "invite-accept"
    ACCESS = CommandAccess.USER_LOGGED

    async def run(self, session, ifrom, *args):
        if len(args) != 1:
            return self.HELP
        answer = await session.riverctl(
            "invite", "accept", "--nickname", session.user_jid.node, "--", args[0])
        key = answer["room_owner_key"]
        room = await session.rooms.create(key.lower())
        return f"You joined {room.name}\nxmpp:{room.jid}?join\nOwner key: {key}"


class InviteCreate(Command):
    NAME = "Invite someone to a River room"
    HELP = ("Make an invitation for one person. Usage: invite-create ROOM, with the "
            "room's owner key or link from room-list")
    NODE = "river_invite_create"
    CHAT_COMMAND = "invite-create"
    ACCESS = CommandAccess.USER_LOGGED

    async def run(self, session, ifrom, *args):
        if len(args) != 1:
            return self.HELP
        room = await session.rooms.find(
            args[0].removeprefix("xmpp:").partition("@")[0].lower())
        if room is None:
            raise XMPPError("item-not-found", "You are not in this River room.")
        answer = await session.riverctl("invite", "create", "--", room["owner_key"])
        return (f"An invitation to {room['name']}, for one person only. Make a new one "
                f"for each person:\n{answer['invitation_code']}")


class RoomList(Command):
    NAME = "List your River rooms"
    HELP = "List the River rooms you are in"
    NODE = "river_room_list"
    CHAT_COMMAND = "room-list"
    ACCESS = CommandAccess.USER_LOGGED

    async def run(self, session, ifrom, *args):
        rooms = await session.riverctl("room", "list")
        return "\n\n".join(
            f"{room['name']}\nxmpp:{room['owner_key'].lower()}@{self.xmpp.boundjid.bare}?join\n"
            f"Owner key: {room['owner_key']}" for room in rooms) or "You are in no rooms."


class RoomCreate(Command):
    NAME = "Create a public River room"
    HELP = "Create a public River room that you own. Usage: room-create NAME"
    NODE = "river_room_create"
    CHAT_COMMAND = "room-create"
    ACCESS = CommandAccess.USER_LOGGED

    async def run(self, session, ifrom, *args):
        name = " ".join(args).strip()
        if not name:  # River would accept that
            return self.HELP
        answer = await session.riverctl(
            "room", "create", "--nickname", session.user_jid.node, f"--name={name}")
        key = answer["owner_key"]
        room = await session.rooms.create(key.lower())
        return (f"You created {room.name}\nxmpp:{room.jid}?join\nOwner key: {key}\n"
                f"To invite someone, send: invite-create {key}")


class RoomCreatePrivate(Command):
    NAME = "How to create a private River room"
    HELP = "Explains how to create a private River room"
    NODE = "river_room_create_private"
    CHAT_COMMAND = "room-create-private"
    ACCESS = CommandAccess.USER_LOGGED

    async def run(self, session, ifrom, *args):
        return ("Create private rooms in River's web app, then invite this account with "
                "invite-accept.\nIn a private room made from here, someone you ban "
                "could still read new messages. In one made in the web app, they cannot.")
