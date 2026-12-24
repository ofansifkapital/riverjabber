"""The real gateway between a fake River and a stand-in XMPP server.

Tests start `slidge` as users do, and see only what an XMPP client would see.
"""

import itertools
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import pytest

from . import fake_riverctl

REPO = Path(__file__).parent.parent
ADDRESS = "river.localhost"  # not the address in the install instructions
NS = {
    "c": "jabber:component:accept", "client": "jabber:client",
    "muc": "http://jabber.org/protocol/muc", "user": "http://jabber.org/protocol/muc#user",
    "sid": "urn:xmpp:sid:0", "delay": "urn:xmpp:delay", "mam": "urn:xmpp:mam:2",
    "forward": "urn:xmpp:forward:0", "rsm": "http://jabber.org/protocol/rsm",
    "correct": "urn:xmpp:message-correct:0", "retract": "urn:xmpp:message-retract:1",
    "react": "urn:xmpp:reactions:0", "reply": "urn:xmpp:reply:0",
    "fallback": "urn:xmpp:fallback:0", "occupant": "urn:xmpp:occupant-id:0",
    "disco": "http://jabber.org/protocol/disco#info", "roster": "jabber:iq:roster",
}
numbers = itertools.count(1)

# What the gateway calls its commands.
ACCEPT, LIST = "invite-accept", "room-list"


class Broken(Exception):
    """The test could not even start; never an expected failure."""


# Only a failed check counts: any other error is a mistake in the test.
known_bug = pytest.mark.xfail(strict=True, raises=AssertionError, reason="known bug")
not_built = pytest.mark.xfail(strict=True, raises=AssertionError, reason="not built yet")


PATIENCE = float(os.environ.get("PATIENCE", 1))  # more for a slow computer


def wait_for(check, seconds=3):
    """Return the first true answer, or the last answer when time is up."""
    end = time.monotonic() + seconds * PATIENCE
    while not (answer := check()) and time.monotonic() < end:
        time.sleep(0.02)
    return answer


class Gateway:
    """A running riverjabber, its fake River, and the server between them."""

    def __init__(self, home, command=None):
        self.home = Path(home)
        self.river = self.home / "river"
        self.river.mkdir()
        self.log = self.home / "gateway.log"
        self.command = command or [str(Path(sys.executable).parent / "slidge")]
        self.riverctl = self.home / "riverctl"
        self.riverctl.write_text(
            f"#!{sys.executable} -IS\n" + Path(fake_riverctl.__file__).read_text())
        self.riverctl.chmod(0o755)
        self.clients = {}
        self.unclaimed = []
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.start()

    def start(self):
        for client in self.clients.values():
            client.online_since = len(client.inbox)
        environment = {
            "PATH": os.environ["PATH"], "LANG": "C.UTF-8", "HOME": str(self.home),
            "PYTHONPATH": str(REPO), "PYTHONDONTWRITEBYTECODE": "1",
            "RIVERCTL_PATH": str(self.riverctl), "FAKE_RIVER": str(self.river),
        }
        with open(self.log, "ab") as log:
            self.process = subprocess.Popen(
                [*self.command, "--legacy-module", "riverjabber", "--jid", ADDRESS,
                 "--secret", "test", "--server", "127.0.0.1",
                 "--port", str(self.listener.getsockname()[1]),
                 "--home-dir", str(self.home / "slidge"),
                 "--user-jid-validator", ".*@localhost"],
                env=environment, cwd=self.home, stdin=subprocess.DEVNULL,
                stdout=log, stderr=log, start_new_session=True)
        self.listener.settimeout(0.2)
        self.ready = threading.Event()
        self.connection = wait_for(self.accept_connection, 20)
        if not self.connection:
            raise Broken("the gateway did not start:\n" + self.log.read_text()[-2000:])
        threading.Thread(target=self.read, args=(self.connection,), daemon=True).start()
        if not self.ready.wait(20):
            raise Broken("the gateway did not connect")
        for client in self.clients.values():
            client.go_online()

    def accept_connection(self):
        if self.process.poll() is not None:
            raise Broken("the gateway stopped:\n" + self.log.read_text()[-2000:])
        try:
            return self.listener.accept()[0]
        except TimeoutError:
            return None

    def stop(self):
        self.process.terminate()
        self.connection.close()
        try:
            self.process.wait(5)
        except subprocess.TimeoutExpired:
            pass
        try:
            os.killpg(self.process.pid, signal.SIGKILL)  # and any riverctl it left
        except ProcessLookupError:
            pass
        self.process.wait()

    def restart(self):
        self.stop()
        self.start()

    def send(self, xml):
        self.connection.sendall(xml.encode())

    def read(self, connection):
        parser = ET.XMLPullParser(["start", "end"])
        depth = 0
        while True:
            try:
                data = connection.recv(65536)
            except OSError:
                return
            if not data:
                return
            parser.feed(data)
            for event, element in parser.read_events():
                depth += 1 if event == "start" else -1
                if event == "start" and depth == 1:
                    self.send("<stream:stream xmlns='jabber:component:accept' id='1' "
                              "xmlns:stream='http://etherx.jabber.org/streams'>")
                elif event == "end" and depth == 1:
                    self.receive(element)
                elif event == "end" and depth == 0:
                    return  # the gateway said goodbye; more can follow

    def receive(self, element):
        kind = element.tag.partition("}")[2]
        if kind == "handshake":
            self.send("<handshake/><message from='localhost' to='river.localhost'>"
                      "<privilege xmlns='urn:xmpp:privilege:2'>"
                      "<perm access='roster' type='both'/></privilege></message>")
            self.ready.set()
            return
        to = element.get("to", "")
        if kind == "iq" and element.get("type") in ("get", "set"):
            namespace = element[0].tag.strip("{").partition("}")[0]
            known = namespace.startswith("http://jabber.org/protocol/disco#") \
                or namespace == NS["roster"]
            answer = f"<query xmlns='{namespace}'/>" if known else (
                "<error type='cancel'><item-not-found "
                "xmlns='urn:ietf:params:xml:ns:xmpp-stanzas'/></error>")
            self.send(f"<iq type='{'result' if known else 'error'}' "
                      f"id={quoteattr(element.get('id'))} from={quoteattr(to)} "
                      f"to={quoteattr(element.get('from', ADDRESS))}>{answer}</iq>")
        client = self.clients.get(to.partition("/")[0])
        (client.inbox if client else self.unclaimed).append(element)

    def client(self, name):
        address = f"{name}@localhost"
        if address not in self.clients:
            self.clients[address] = Client(self, address)
            self.clients[address].register()
        return self.clients[address]

    def new_river_room(self, name="Cats", owner="bob"):
        key = fake_riverctl.random_text(44)
        room = fake_riverctl.Room(self.river, key)
        room.owner = {**fake_riverctl.new_person(owner), "key": key}
        room.do("create", name=name, private=False, owner=room.owner)
        return room

    def river_room(self, name):
        """The River room with this name, or None."""
        states = [fake_riverctl.Room(self.river, p.stem).state()
                  for p in self.river.glob("*.room")]
        return next((s for s in states if s.name == name), None)

    def river_at(self, key):
        return fake_riverctl.Room(self.river, key)

    def streams(self, room):
        """The riverctl processes now listening to a room."""
        def alive(pid):
            try:
                return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
            except FileNotFoundError:
                return False
        return [int(p.name) for p in room.streams.glob("*") if alive(p.name)]

    def streams_started(self, room):
        return len(list(room.streams.glob("*")))


class Client:
    """An XMPP account, as alice@localhost with one device."""

    def __init__(self, gateway, address):
        self.gateway = gateway
        self.address = address
        self.device = f"{address}/test"
        self.inbox = []
        self.online_since = 0

    def register(self):
        self.ask(ADDRESS, "<query xmlns='jabber:iq:register'/>", "set")
        self.go_online()

    def unregister(self):
        self.ask(ADDRESS, "<query xmlns='jabber:iq:register'><remove/></query>", "set")
        self.online_since = len(self.inbox)

    def go_online(self):
        self.send("presence", ADDRESS)
        if not wait_for(lambda: any(
                "Connected" in e.findtext("c:status", "", NS)
                for e in self.inbox[self.online_since:]), 10):
            raise Broken("the gateway did not log in")

    def send(self, kind, to, content="", **attributes):
        attributes = {"from": self.device, "to": to, **attributes}
        written = " ".join(f"{k}={quoteattr(v)}" for k, v in attributes.items())
        self.gateway.send(f"<{kind} {written}>{content}</{kind}>")

    def ask(self, to, content, kind="get"):
        number = f"ask-{next(numbers)}"
        self.send("iq", to, content, id=number, type=kind)
        answer = wait_for(lambda: [e for e in list(self.inbox) if e.get("id") == number], 10)
        if not answer:
            raise Broken(f"no answer from {to}")
        return answer[0]

    def command(self, text):
        """Write to the gateway as in a chat, and return its answer."""
        before = len(self.inbox)
        self.send("message", ADDRESS, f"<body>{escape(text)}</body>", type="chat",
                  id=f"command-{next(numbers)}")

        def answers():
            return [e.findtext("c:body", None, NS) for e in self.inbox[before:]
                    if e.get("from", "").partition("/")[0] == ADDRESS
                    and e.findtext("c:body", None, NS)]
        wait_for(answers, 10)
        time.sleep(0.05)
        return "\n".join(answers())

    def accept(self, river_room):
        """Accept an invitation, and return the gateway's answer."""
        answer = self.command(f"{ACCEPT} invitation-{river_room.key}-{next(numbers)}")
        if river_room.key not in answer:
            raise Broken(answer)
        return answer

    def join(self, river_room):
        """Accept an invitation and enter the room."""
        self.accept(river_room)
        room = ClientRoom(self, river_room)
        room.enter()
        return room


class ClientChat:
    """A one-to-one chat with a River member."""

    def __init__(self, client, person):
        self.client = client
        self.address = f"{person['id']}.{person['key']}@{ADDRESS}".lower()
        self.start = len(client.inbox)

    def stanzas(self, kind="chat"):
        return [e for e in self.client.inbox[self.start:]
                if e.tag.endswith("}message") and e.get("type") == kind
                and e.get("from", "").partition("/")[0] == self.address]

    def messages(self):
        """What came from this person, as (text, time)."""
        found = []
        for e in self.stanzas():
            if body := e.findtext("c:body", None, NS):
                delay = e.find("delay:delay", NS)
                found.append((body, delay is not None and datetime.fromisoformat(
                    delay.get("stamp")).timestamp()))
        return found

    def texts(self):
        return [text for text, _ in self.messages()]

    def errors(self):
        return [e.findtext("c:error/{urn:ietf:params:xml:ns:xmpp-stanzas}text", "", NS)
                for e in self.stanzas("error")]

    def post(self, content):
        number = f"sent-{next(numbers)}"
        self.client.send("message", self.address, content, type="chat", id=number)
        return number

    def say(self, text):
        return self.post(f"<body>{escape(text)}</body>")

    def error(self, seconds=5):
        """Wait for one error, and return its text."""
        found = wait_for(self.errors, seconds)
        assert found, "no error came"
        return found[0]


class ClientRoom:
    """A room as this client sees it, like jabber.el with an empty history."""

    def __init__(self, client, river_room):
        self.client = client
        self.river = river_room
        self.address = f"{river_room.key.lower()}@{ADDRESS}"
        self.messages = []
        self.people = {}
        self.notices = set()  # the status codes of the user's own presence
        self.nick = client.address.partition("@")[0]
        self.read_up_to = 0
        self.inside = False
        self.archive_read_up_to = None
        self.edits_seen = {}
        self.deletions_seen = []

    @property
    def me(self):
        """The user's own River identity in this room."""
        name = self.client.address.partition("@")[0]
        return next(p for p in self.river.state().members.values() if p["nickname"] == name)

    def enter(self):
        self.people = {}
        self.read_up_to = len(self.client.inbox)
        self.inside = False
        self.client.send("presence", f"{self.address}/{self.nick}",
                         f"<x xmlns='{NS['muc']}'><history maxstanzas='0'/></x>")
        if not wait_for(lambda: self.update().inside, 10):
            raise Broken("could not enter the room")
        self.catch_up()

    def enter_like_profanity(self, history=""):
        """Enter without a word on history, and return the texts that come with it."""
        self.client.send("presence", f"{self.address}/{self.nick}",
                         f"<x xmlns='{NS['muc']}'>{history}</x>")
        assert wait_for(lambda: self.update().inside, 10)
        self.client.ask(self.address, f"<query xmlns='{NS['disco']}'/>")  # after the history
        return self.texts()

    def leave(self):
        self.client.send("presence", f"{self.address}/{self.nick}", type="unavailable")
        self.client.ask(self.address, f"<query xmlns='{NS['disco']}'/>")  # it has seen that
        self.update()

    def catch_up(self, page=100):
        """Ask for what came after the last archived message we were given.

        As in jabber.el, messages that came live do not count.
        """
        last = self.archive_read_up_to
        after = f"<after>{escape(last)}</after>" if last else ""
        answer = self.client.ask(
            self.address, f"<query xmlns='{NS['mam']}' queryid='q'>"
            f"<set xmlns='{NS['rsm']}'><max>{page}</max>{after}</set></query>", "set")
        if answer.get("type") != "result":
            raise Broken(ET.tostring(answer))
        self.update()

    def while_away(self, person, text, **details):
        """Someone writes while the user is out of the room, and the gateway stores it."""
        self.river.write(person, text, **details)

        def stored():
            look = ClientRoom(self.client, self.river)
            look.read_up_to = len(self.client.inbox)
            look.catch_up()
            return text in look.texts()
        assert wait_for(stored), f"the gateway did not store {text!r}"

    def update(self):
        inbox = self.client.inbox
        while self.read_up_to < len(inbox):
            element = inbox[self.read_up_to]
            self.read_up_to += 1
            if element.get("from", "").partition("/")[0] != self.address:
                continue
            if element.tag.endswith("}presence"):
                self.see_presence(element)
            elif element.tag.endswith("}message") and element.get("type") != "error":
                archived = element.find("mam:result", NS)
                if archived is None:
                    self.see_message(element, None, element.find("delay:delay", NS), "c")
                else:
                    self.archive_read_up_to = archived.get("id")
                    forwarded = archived.find("forward:forwarded", NS)
                    self.see_message(forwarded.find("client:message", NS), archived.get("id"),
                                     forwarded.find("delay:delay", NS), "client")
        return self

    def see_presence(self, element):
        nick = element.get("from").partition("/")[2]
        if not nick:
            return  # the room's own avatar
        item = element.find("user:x/user:item", NS)
        if element.get("type") == "unavailable":
            self.people.pop(nick, None)
            if item is not None and item.get("nick"):
                nick, element = item.get("nick"), None
        if element is None or element.get("type") is None:
            self.people[nick] = {} if item is None else dict(item.attrib)
        statuses = {} if element is None else {
            s.get("code") for s in element.findall("user:x/user:status", NS)}
        if "110" in statuses:
            self.inside = element.get("type") is None
            self.notices |= statuses
            self.nick = nick

    def see_message(self, element, archive_id, delay, prefix):
        nick = element.get("from").partition("/")[2]
        stanza_id = element.find("sid:stanza-id", NS)
        server_id = archive_id or (stanza_id.get("id") if stanza_id is not None else None)
        occupant = element.find("occupant:occupant-id", NS)
        person = occupant.get("id") if occupant is not None else None
        reactions = element.find("react:reactions", NS)
        replaced = element.find("correct:replace", NS)
        retracted = element.find("retract:retract", NS)
        body = element.findtext(f"{prefix}:body", None, NS)
        if archive_id and any(m["id"] == archive_id for m in self.messages):
            return
        if retracted is not None:
            self.deletions_seen.append(retracted.get("id"))
            self.messages = [m for m in self.messages if m["person"] != person
                             or m["id"] != retracted.get("id")]
        elif replaced is not None:
            self.edits_seen[server_id] = body
            for message in self.messages:
                if message["stanza"] == replaced.get("id") and message["person"] == person:
                    message.update(text=body, edited=True)
        elif reactions is not None:
            for message in self.messages:
                if message["id"] == reactions.get("id"):
                    message["reactions"][nick] = {
                        r.text for r in reactions.findall("react:reaction", NS)}
        elif body:
            reply = element.find("reply:reply", NS)
            when = datetime.fromisoformat(delay.get("stamp")) if delay is not None \
                else datetime.now(timezone.utc)
            self.messages.append({
                "id": server_id, "stanza": element.get("id"), "nick": nick, "text": body,
                "when": when, "edited": False, "reactions": {},
                "person": person,
                "reply_to": reply.get("id") if reply is not None else None,
            })

    def texts(self):
        """What people wrote, in order."""
        return [m["text"] for m in self.update().messages
                if not m["text"].startswith("marker ")
                and not m["text"].endswith(fake_riverctl.JOINED)]

    def message(self, text, seconds=3):
        """Wait for a message with this text, and return it."""
        def find():
            return [m for m in self.update().messages if m["text"] == text]
        found = wait_for(find, seconds)
        assert found, f"{text!r} did not arrive; the room shows {self.texts()}"
        return found[0]

    def reactions(self, text):
        """Who reacted to a message, and with what."""
        shown = self.message(text)["reactions"]
        return {nick: emojis for nick, emojis in shown.items() if emojis}

    def post(self, content, **attributes):
        number = f"sent-{next(numbers)}"
        self.client.send("message", self.address, content, type="groupchat", id=number)
        return number

    def say(self, text):
        """Send a message and wait until River has it."""
        self.post(f"<body>{escape(text)}</body>")
        assert wait_for(lambda: self.in_river(text)), f"{text!r} did not reach River"
        return self.message(text)

    def edit(self, message, text):
        message["text"] = text  # jabber.el shows it at once
        self.post(f"<body>{escape(text)}</body>"
                  f"<replace xmlns='{NS['correct']}' id='{message['stanza']}'/>")

    def moderate(self, message):
        """Delete a message the way jabber.el does, and return the room's answer."""
        return self.client.ask(
            self.address, f"<moderate xmlns='urn:xmpp:message-moderate:1' id='{message['id']}'>"
            f"<retract xmlns='{NS['retract']}'/></moderate>", "set")

    def delete(self, message):
        """Delete a message the way Gajim and most other clients do."""
        self.post(f"<retract xmlns='{NS['retract']}' id='{message['id']}'/>"
                  "<body>/me retracted a previous message</body>")

    def react(self, message, *emojis):
        listed = "".join(f"<reaction>{e}</reaction>" for e in emojis)
        self.post(f"<reactions xmlns='{NS['react']}' id='{message['id']}'>{listed}</reactions>")

    def reply(self, message, text):
        quote = f"> {message['nick']}:\n> {message['text']}\n"
        self.post(
            f"<body>{escape(quote + text)}</body>"
            f"<reply xmlns='{NS['reply']}' id='{message['id']}' "
            f"to={quoteattr(self.address + '/' + message['nick'])}/>"
            f"<fallback xmlns='{NS['fallback']}' for='{NS['reply']}'>"
            f"<body start='0' end='{len(quote)}'/></fallback>")

    def settle(self):
        """Wait until the gateway has handled everything River has shown so far."""
        text = f"marker {next(numbers)}"
        self.river.write(self.river.owner, text)
        if not wait_for(lambda: any(m["text"] == text for m in self.update().messages)):
            raise Broken("messages from River do not arrive")

    def in_river(self, text):
        """River's messages with this text."""
        return [m for m in self.river.state().messages.values() if m.get("content") == text]
