"""A stand-in for riverctl, and the rooms it talks to.

Every room is a file in ${FAKE_RIVER} with one change per line. The gateway runs
this file as riverctl; the tests import it to act as the other people. Output
copies riverctl 0.2.36. A room's "trouble" makes the next command misbehave.
"""

import fcntl
import json
import os
import random
import string
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ALPHABET = string.ascii_uppercase + "234567"
JOINED = "joined the room"
UNREADABLE = "<encrypted>"  # what riverctl shows before it has the key


def random_text(length, letters=string.ascii_letters + "123456789"):
    return "".join(random.choices(letters, k=length))


def new_person(nickname, member_id=None):
    return {
        "id": member_id or random_text(8, ALPHABET),
        "key": random_text(44),
        "nickname": nickname,
    }


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class State:
    """A room after its changes so far. apply() returns what a stream prints."""

    def __init__(self, key):
        self.key = key
        self.name = ""
        self.private = False
        self.members = {}
        self.known = {}  # everyone who was ever a member
        self.bans = []  # as `debug bans` lists them
        self.messages = {}
        self.dms = {}
        self.max_message_size = 1000
        self.configuration_version = 1

    def apply(self, change):
        return getattr(self, "on_" + change["do"])(**change["with"])

    def on_create(self, name, private, owner):
        self.name, self.private = name, private
        self.members[owner["key"]] = self.known[owner["key"]] = owner
        return []

    def on_join(self, person):
        self.members[person["key"]] = self.known[person["key"]] = person
        return [{
            "type": "member_added", "room": self.key, "member": person["id"],
            "member_verifying_key": person["key"], "nickname": person["nickname"],
            "how": "invited", "provisional": False,
        }]

    def on_drop(self, key):
        person = self.members.pop(key)
        return [{
            "type": "member_removed", "room": self.key, "member": person["id"],
            "member_verifying_key": key, "nickname": person["nickname"],
            "provisional": False, "reason": "pruned",
        }]

    def on_ban(self, key, at, enforcement):
        self.bans.append({"banned_user_id": self.known[key]["id"], "banned_at_secs": at,
                          "enforcement": enforcement})
        if enforcement != "enforcing":
            return []
        [line] = self.on_drop(key)
        self.messages = {i: m for i, m in self.messages.items() if m.get("author") != key}
        self.dms = {i: m for i, m in self.dms.items() if key not in (m["sender"], m["recipient"])}
        return [{**line, "reason": "banned"}]

    def on_rename(self, key, nickname):
        person = self.members[key]
        previous = person["nickname"]
        self.members[key] = self.known[key] = {**person, "nickname": nickname}
        return [{
            "type": "nickname_changed", "room": self.key, "member": person["id"],
            "member_verifying_key": key, "previous_nickname": previous,
            "nickname": nickname,
        }]

    def on_message(self, message_id, author, content, timestamp, reply_to=None, locked=False):
        self.messages[message_id] = {
            "author": author, "content": content, "timestamp": timestamp,
            "reply_to": reply_to, "edited": False, "reactors": {}, "locked": locked,
        }
        return [self.line("message", message_id)]

    def on_lock(self, message_id, locked):
        """The key to a message arrives, or is lost. riverctl calls that an edit."""
        self.messages[message_id]["locked"] = locked
        return [self.line("edit", message_id)]

    def on_edit(self, message_id, author, content):
        message = self.messages.get(message_id)
        if not message or message["author"] != author:
            return []
        message.update(content=content, edited=True)
        return [self.line("edit", message_id)]

    def on_delete(self, message_id, author):
        if self.messages.get(message_id, {}).get("author") != author:
            return []
        line = self.line("delete", message_id)
        del self.messages[message_id]
        return [{k: v for k, v in line.items()
                 if k not in ("content", "edited", "mentions", "reactions", "reply_to")}]

    def on_prune(self, message_id):
        del self.messages[message_id]  # a room keeps only its newest messages
        return []

    def on_resize(self, max_message_size, same_version=False):
        """The owner sets a new limit, and River drops the messages above it."""
        self.max_message_size = max_message_size
        self.configuration_version += not same_version
        self.messages = {i: m for i, m in self.messages.items()
                         if len(m["content"].encode()) <= max_message_size}
        return []

    def on_react(self, message_id, author, emoji):
        if message_id not in self.messages:
            return []
        reactors = self.messages[message_id]["reactors"]
        if author in reactors.get(emoji, []):
            return []
        reactors.setdefault(emoji, []).append(author)
        return [self.line("reaction", message_id)]

    def on_unreact(self, message_id, author, emoji):
        if message_id not in self.messages:
            return []
        reactors = self.messages[message_id]["reactors"]
        if author not in reactors.get(emoji, []):
            return []
        reactors[emoji].remove(author)
        if not reactors[emoji]:
            del reactors[emoji]
        return [self.line("reaction", message_id)]

    def on_dm(self, token, **details):
        self.dms[token] = details
        return []  # the stream never mentions them

    def on_unlock_dm(self, token):
        self.dms[token]["locked"] = False
        return []

    def dm_threads(self, me, other=None, limit=50):
        """What `dm list` shows to `me`, with everyone or with one other person."""
        threads = {}
        for token, dm in sorted(self.dms.items(), key=lambda item: item[1]["timestamp"]):
            if me not in (dm["sender"], dm["recipient"]):
                continue
            mine = dm["sender"] == me
            peer = dm["recipient"] if mine else dm["sender"]
            if other in (None, peer):
                body = dm["body"]
                if dm["locked"]:
                    body = "<sent: ciphertext only>" if mine else "<unable to decrypt>"
                threads.setdefault(peer, []).append({
                    "direction": "outgoing" if mine else "incoming",
                    "timestamp": datetime.fromtimestamp(
                        min(dm["timestamp"], 9**11), timezone.utc).isoformat(),
                    "timestamp_unix": dm["timestamp"], "body": body, "purge_token": token,
                    "is_invitation": dm["invitation"] and not dm["locked"]})
        return [{"counterparty": self.known[peer]["id"],
                 "counterparty_nickname": self.known[peer]["nickname"],
                 "messages": messages[-limit:]} for peer, messages in threads.items()]

    def find_member(self, wanted):
        """The key of a member, from the key itself or the start of a member id."""
        if len(wanted) > 40:
            if wanted not in self.members or self.members[wanted].get("provisional"):
                fail(f"No member with verifying key '{wanted}' is in this room "
                     "(try `riverctl member list`).")
            return wanted
        found = [k for k, p in self.members.items() if p["id"].startswith(wanted)]
        if not found:
            fail(f"No member matched '{wanted}' in this room.")
        if len(found) > 1:
            fail(f"Recipient prefix '{wanted}' is ambiguous")
        return found[0]

    def on_garbage(self, text, timestamp):
        self.messages[text] = {"garbage": text, "timestamp": timestamp}
        return [text]

    def newest(self, count):
        """The ids of the newest messages, oldest first, by the time they carry."""
        def when(message_id):
            try:
                return datetime.fromisoformat(self.messages[message_id]["timestamp"])
            except ValueError:  # a year after 9999
                return datetime.max.replace(tzinfo=timezone.utc)

        return sorted(self.messages, key=when)[-count:]

    def line(self, kind, message_id):
        """One message as `message list` (kind None) or the stream shows it."""
        message = self.messages[message_id]
        if "garbage" in message:
            return message["garbage"]
        author = self.known[message["author"]]
        if message["author"] not in self.members:
            author = {**author, "key": None, "nickname": None}
        # riverctl cannot read reactions without the key either.
        reactors = {} if message["locked"] else {
            emoji: [self.members[k]["id"] for k in keys if k in self.members]
            for emoji, keys in message["reactors"].items()}
        line = {
            "author": author["id"], "author_verifying_key": author["key"],
            "message_id": message_id, "nickname": author["nickname"],
            "reactions": {emoji: len(ids) for emoji, ids in reactors.items()},
            "timestamp": message["timestamp"],
        }
        if kind in (None, "reaction"):
            line["reactors"] = reactors
        if kind != "reaction":
            line.update(content=message["content"], edited=message["edited"],
                        mentions=[], reply_to=self.quote(message["reply_to"]))
            if message["locked"]:
                line.update(content=UNREADABLE, reply_to=None)
        if kind:
            line.update(type=kind, room=self.key)
        return line

    def quote(self, message_id):
        original = self.messages.get(message_id)
        if not original:
            return None
        author = self.known[original["author"]]
        return {"author": author["nickname"], "author_id": author["id"],
                "message_id": message_id, "preview": original["content"]}


class Room:
    """A room's file, for riverctl and for the tests."""

    def __init__(self, river, key):
        self.key = key
        self.path = Path(river) / f"{key}.room"
        self.trouble_path = Path(river) / f"{key}.trouble"
        self.streams = Path(river) / f"{key}.streams"

    def do(self, change, **details):
        with open(self.path, "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.write(json.dumps({"do": change, "with": details}) + "\n")

    def changes(self, start=0):
        lines = self.path.read_text().splitlines()
        return [json.loads(line) for line in lines[start:]]

    def state(self):
        state = State(self.key)
        for change in self.changes():
            state.apply(change)
        return state

    def write(self, person, content, timestamp=None, reply_to=None, locked=False):
        message_id = str(random.randint(-2**63, 2**63 - 1))
        self.do("message", message_id=message_id, author=person["key"], content=content,
                timestamp=timestamp or now(), reply_to=reply_to, locked=locked)
        return message_id

    def write_dm(self, sender, recipient, body, timestamp=None, invitation=False, locked=False):
        token = random_text(32, "0123456789abcdef")
        self.do("dm", token=token, sender=sender["key"], recipient=recipient["key"], body=body,
                timestamp=int(time.time() if timestamp is None else timestamp),
                invitation=invitation, locked=locked)
        return token

    def message_ids(self):
        return list(self.state().messages)

    def time_of(self, message_id):
        return self.state().messages[message_id]["timestamp"]

    def write_garbage(self):
        """Something the gateway cannot handle."""
        self.do("garbage", text='{"type": "mess', timestamp=now())

    def ban(self, person, at=None, enforcement="enforcing"):
        self.do("ban", key=person["key"], at=int(at or time.time()), enforcement=enforcement)

    def join(self, person):
        self.do("join", person=person)
        self.write(person, JOINED)

    def make_trouble(self, **trouble):
        """For example send="hang"; the next matching command takes it."""
        whole = self.trouble_path.with_suffix(f".{os.getpid()}")
        whole.write_text(json.dumps(trouble))
        whole.replace(self.trouble_path)  # so that nobody reads half of it

    def take_trouble(self, command):
        try:
            trouble = json.loads(self.trouble_path.read_text())
        except FileNotFoundError:
            return None
        found = trouble.pop(command, None)
        if found is not None:
            self.make_trouble(**trouble)
        return found


def fail(text, status=1):
    # riverctl prints its own errors twice, but not those about wrong arguments.
    print(*[f"Error: {text}"] * (2 if status == 1 else 1), sep="\n", file=sys.stderr)
    sys.exit(status)


def success(**details):
    print(json.dumps({"status": "success", **details}), flush=True)


def stream(room, initial, kinds, subscribe):
    gateway = os.getppid()
    room.streams.mkdir(exist_ok=True)
    (room.streams / str(os.getpid())).touch()
    changes = room.changes()
    state = State(room.key)
    for change in changes:
        state.apply(change)

    def show(line):
        if isinstance(line, str):
            print(line, flush=True)
        elif line["type"] in kinds:
            print(json.dumps(line), flush=True)

    if initial:
        for message_id in state.newest(initial):
            show(state.line("message", message_id))
    # Polling does not have this problem.
    stuck = room.take_trouble("stuck_at_start") and subscribe
    seen = len(changes)
    while True:
        end = room.take_trouble("stream_ends")
        if end:
            print(end["stderr"], file=sys.stderr, flush=True)
            sys.exit(end["status"])
        fresh = room.changes(seen)
        if len(fresh) > (1 if stuck else 0):
            stuck = False
            # An echo usually comes just after the send.
            time.sleep(room.take_trouble("late_echo") or 0.1)
            # riverctl misses what changes while it reads the room for an earlier change.
            if room.take_trouble("stuck_after_next"):
                fresh, stuck = fresh[:1], True
            for change in fresh:
                for line in state.apply(change):
                    show(line)
            seen += len(fresh)
        time.sleep(0.02)
        if os.getppid() != gateway:
            sys.exit()  # the gateway is gone


KINDS = {
    "messages": ["message", "edit"], "reactions": ["reaction"], "deletes": ["delete"],
    "members": ["member_added", "member_removed"], "nicknames": ["nickname_changed"],
}


def parse(arguments):
    """Split into words and options; everything after -- is a word."""
    flags = {"--private", "--subscribe", "-s"}
    short = {"-f": "--format", "-N": "--nickname", "-n": "--name", "-l": "--limit"}
    words, options = [], {}
    rest = iter(arguments)
    for argument in rest:
        if argument == "--":
            words.extend(rest)
        elif argument in flags:
            options[argument] = True
        elif argument.startswith("--") and "=" in argument:
            name, _, options[name] = argument.partition("=")
        elif argument.startswith("-"):
            options[short.get(argument, argument)] = next(rest)
        else:
            words.append(argument)
    return words, options


def main():
    river = Path(os.environ["FAKE_RIVER"])
    if (river / "down").exists():
        (river / "down").write_text("tried")
        fail("Failed to connect to WebSocket: Connection refused")
    words, options = parse(sys.argv[1:])
    command, words = " ".join(words[:2]), words[2:]
    as_json = options.get("--format") == "json"
    folder = Path(options["--config-dir"])
    folder.mkdir(parents=True, exist_ok=True)
    mine_path = folder / "rooms.json"
    mine = json.loads(mine_path.read_text())["rooms"] if mine_path.exists() else {}

    def remember(key, person):
        mine[key] = person
        mine_path.write_text(json.dumps({"rooms": mine}))

    if command == "room list":
        rooms = [{"name": Room(river, key).state().name, "owner_key": key,
                  "self_member_id": me["id"], "signing_key_source": "stored"}
                 for key, me in mine.items()]
        return print(json.dumps(rooms))

    if command == "identity whoami":
        def nickname(key, me):
            return Room(river, key).state().known[me["key"]]["nickname"]
        return print(json.dumps([
            {"room": key, "member_id": me["id"], "verifying_key": me["key"],
             "nickname": nickname(key, me), "is_owner": me["key"] == key,
             "signing_key_source": "stored"} for key, me in mine.items()]))

    if command == "room create":
        me = new_person(options.get("--nickname", "owner"))
        Room(river, me["key"]).do("create", name=options["--name"], owner=me,
                                  private="--private" in options)
        remember(me["key"], me)
        return print(json.dumps({"room_name": options["--name"], "owner_key": me["key"]}))

    if command == "invite accept":
        key = words[0].split("-")[1]
        room = Room(river, key)
        if not room.path.exists():
            fail("Failed to deserialize invitation")
        if key in mine:
            fail(f"You already have an identity for room {key}")
        # An invitation holds the key of the new member.
        used = river / f"{words[0]}.used"
        me = json.loads(used.read_text()) if used.exists() else new_person("")
        me["nickname"] = options["--nickname"]
        used.write_text(json.dumps(me))
        room.join(me)
        remember(key, me)
        if as_json:
            return success(room_owner_key=key)
        return print(f"Invitation accepted successfully!\nRoom owner key: {key}")

    key = words[0]
    room = Room(river, key)
    me = mine.get(key)
    if not me:
        fail(f"Room not found: {key}")
    trouble = room.take_trouble(command.removeprefix("message "))
    if trouble == "keep refusing":
        room.make_trouble(**{command.removeprefix("message "): trouble})
    if trouble in ("refuse", "keep refusing"):
        fail("The room refused it")

    if command in ("message reply", "message edit", "message delete") \
            and not words[1].lstrip("-").isdigit():
        fail("Invalid message ID (expected integer): invalid digit found in string")

    if trouble == "very slow":
        time.sleep(4)
    if trouble == "hang" and command == "dm list":
        time.sleep(60)

    if command == "invite create":
        success(invitation_code=f"invitation-{key}-{random_text(8)}")
    elif command == "message stream":
        kinds = options.get("--events", "messages,reactions,deletes").split(",")
        stream(room, int(options.get("--initial-messages", 0)),
               [line for kind in kinds for line in KINDS[kind]],
               "--subscribe" in options or "-s" in options)
    elif command == "message list":
        state = room.state()
        if isinstance(trouble, int):  # a copy with only so many changes
            state = State(key)
            for change in room.changes()[:trouble]:
                state.apply(change)
        print(json.dumps([state.line(None, i)
                          for i in state.newest(int(options.get("--limit", 20)))
                          if "garbage" not in state.messages[i]]))
    elif command in ("message send", "message reply"):
        if trouble == "hang":
            time.sleep(60)
        if trouble == "slow":
            time.sleep(0.5)
        if any(ban["banned_user_id"] == me["id"] and ban["enforcement"] == "enforcing"
               for ban in room.state().bans):
            fail("You are banned from this room, so the room would drop this message.")
        if trouble == "lose":
            return success(message_id="123")  # River does this in a busy, full room
        reply_to = words[1] if command == "message reply" else None
        if reply_to and reply_to not in room.state().messages:
            fail("Target message not found in recent messages. "
                 "Cannot reply to expired messages via CLI.")
        message_id = room.write(me, words[-1], reply_to=reply_to)
        if trouble == "fail but land":
            fail("Timed out waiting for the node")
        if trouble == "echo first":
            time.sleep(0.4)
        success(message_id=message_id)
    elif command == "message edit":
        room.do("edit", message_id=words[1], author=me["key"], content=words[2])
        success(action="edit")
    elif command == "message delete":
        room.do("delete", message_id=words[1], author=me["key"])
        success(action="delete")
    elif command in ("message react", "message unreact"):
        action = command.split()[1]
        room.do(action, message_id=words[1], author=me["key"], emoji=words[2])
        success(action=action, emoji=words[2])
    elif command == "dm list":
        state = room.state()
        other = options.get("--with")
        if other and room.take_trouble("dm list with") == "slow":
            time.sleep(5)
        print(json.dumps(state.dm_threads(
            me["key"], other and state.find_member(other), int(options.get("--limit", 50)))))
    elif command == "dm send":
        if trouble == "hang":
            time.sleep(60)
        if trouble == "slow":
            time.sleep(12)
        state = room.state()
        recipient = state.known[state.find_member(words[1])]
        if recipient.get("old_client"):
            fail("Failed to compose DM: this member has not published a post-quantum key yet, "
                 "so a direct message cannot be sent to them")
        if trouble == "lose":
            return success(recipient=recipient["id"], purge_token="0" * 32)
        # riverctl keeps the text for `dm list` only after a success.
        unsure = trouble in ("fail but land", "hang but land")
        token = room.write_dm(me, recipient, words[2], locked=unsure)
        if trouble in ("hang but land", "hang after success"):
            time.sleep(60)
        if unsure:
            fail("Timed out waiting for the node")
        success(recipient=recipient["id"], purge_token=token)
    elif command == "member list":
        print(json.dumps([{"member_id": p["id"], "nickname": p["nickname"],
                           "verifying_key": p["key"], "invited_by": None}
                          for p in room.state().members.values()
                          if p["nickname"] is not None]))  # as riverctl does
    elif command == "debug bans":
        print(json.dumps(room.state().bans))
    elif command == "debug config":
        state = room.state()
        print(json.dumps({"max_message_size": state.max_message_size,
                          "configuration_version": state.configuration_version}))
    elif command == "room leave":
        del mine[key]
        mine_path.write_text(json.dumps({"rooms": mine}))
        success(removed=True, room_id=key)
    else:
        fail(f"unrecognized subcommand '{command}'", 2)


if __name__ == "__main__":
    main()
