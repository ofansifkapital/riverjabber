#!/usr/bin/env python3
"""Check riverjabber on the real chain: join a room, send, and receive.

    .venv/bin/python lab/lab.py [--private] [--keep]

Freenet must be running. Everything else is private to one run: a Prosody, a
jabber.el, a Gajim (from Flathub) on a virtual screen, a Profanity in tmux, a
gateway, five new River identities (alice, dave and erin in XMPP, bob and carol in
River) and a new River room, encrypted with --private. --keep leaves it all running until you press Enter.
"""

import argparse
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RIVERCTL = os.environ.get("RIVERCTL_PATH", str(Path.home() / ".cargo/bin/riverctl"))
SLIDGE = Path(sys.executable).parent / "slidge"
GATEWAY = "river.localhost"
FLATPAKS = Path(os.environ.get("FLATPAK_USER_DIR", Path.home() / ".local/share/flatpak"))

START_FREENET = """\
Freenet is not running. Start it with:
systemd-run --user --unit=freenet-dev -p MemoryHigh=2500M -p MemoryMax=3G \\
    ~/.cargo/bin/freenet network --telemetry-enabled=false \\
    --disable-auto-update --max-hosting-disk 2147483648"""

PACKAGES = {  # program: its Debian package
    "prosody": "prosody", "emacsclient": "emacs", "profanity": "profanity",
    "tmux": "tmux", "Xvfb": "xvfb", "faketime": "faketime", "flatpak": "flatpak",
    "dbus-run-session": "dbus-daemon", "pkill": "procps",
}

PROSODY = """\
data_path = "{home}/prosody"
log = {{ info = "*console" }}
modules_enabled = {{ "roster", "saslauth", "disco" }}
modules_disabled = {{ "s2s", "tls" }}
authentication = "internal_plain"
c2s_require_encryption = false
allow_unencrypted_plain_auth = true
interfaces = {{ "127.0.0.1" }}
component_interfaces = {{ "127.0.0.1" }}
c2s_ports = {{ {client_port} }}
c2s_direct_tls_ports = {{}}
component_ports = {{ {gateway_port} }}
VirtualHost "localhost"
Component "{gateway}"
    component_secret = "lab"
"""


class Failed(Exception):
    pass


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def is_open(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def check_programs():
    """Stop, and name everything that is not installed."""
    missing = [f"Debian package {package}" for program, package in PACKAGES.items()
               if not shutil.which(program)]
    if not list(Path("/usr/share/emacs/site-lisp").glob("elpa*/jabber*")):
        missing.append("Debian package elpa-jabber")
    if not (FLATPAKS / "app/org.gajim.Gajim").exists():
        missing.append("Gajim: flatpak install --user flathub org.gajim.Gajim")
    missing += [str(file) for file in (Path(RIVERCTL), Path(RIVERCTL).with_name("freenet"))
                if not file.exists()]
    if not SLIDGE.exists():
        missing.append(f"Slidge next to {sys.executable}: use the project's .venv")
    if missing:
        sys.exit("\n  ".join(["Missing, see lab/README.org:", *missing]))


def step(text):
    print(f"ok    {text}", flush=True)


class Lab:
    def __init__(self, private=False, folder=None):
        self.private = private
        self.riverctl = RIVERCTL
        # A short path: Emacs puts its socket here, and those have a length limit.
        self.home = Path(tempfile.mkdtemp(prefix="rjlab-", dir=folder))
        self.processes = {}
        self.gajim_folder = None
        self.client_port = free_port()
        self.gateway_port = free_port()
        # Nothing from the user's own environment, so nothing of theirs is found.
        self.env = {
            "PATH": os.environ["PATH"],
            "LANG": "C.UTF-8",
            "HOME": str(self.home),
            "LAB_PORT": str(self.client_port),
            "PYTHONPATH": str(REPO),
            "PYTHONDONTWRITEBYTECODE": "1",
            "RIVERCTL_PATH": RIVERCTL,
            "RIVERCTL_NO_VERSION_CHECK": "1",
        }

    def start(self, name, *command):
        with open(self.home / f"{name}.log", "ab") as log:
            process = subprocess.Popen(
                command, env=self.env, cwd=self.home, stdin=subprocess.DEVNULL,
                stdout=log, stderr=log, start_new_session=True,
            )
        self.processes[name] = process

    def stop(self, name):
        process = self.processes.pop(name)
        process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            pass
        try:
            os.killpg(process.pid, signal.SIGKILL)  # and any riverctl it left
        except ProcessLookupError:
            pass
        process.wait()

    def stop_all(self):
        # Prosody goes last: without it, the gateway hangs while stopping.
        for name in reversed(list(self.processes)):
            self.stop(name)
        if self.gajim_folder:
            # Flatpak leaves a helper behind, with this folder in its command.
            subprocess.run(["pkill", "-KILL", "-f", str(self.gajim_folder)])
            shutil.rmtree(self.gajim_folder)

    def wait_for(self, problem, check, timeout=15):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for name, process in self.processes.items():
                if process.poll() is not None:
                    raise Failed(f"{name} stopped by itself, see {name}.log")
            if check():
                return
            time.sleep(0.2)
        raise Failed(f"{problem} (waited {timeout} seconds)")

    def run(self, *command):
        """Run a command and return its output."""
        done = subprocess.run(
            command, env=self.env, capture_output=True, text=True, timeout=20
        )
        if done.returncode:
            raise Failed(f"{Path(command[0]).name}: {done.stderr.strip()}")
        return done.stdout

    def bob(self, *arguments, before=(), who="bob"):
        out = self.run(*before, self.riverctl, "-f", "json",
                       "--config-dir", f"{self.home}/{who}", *arguments)
        return json.loads(out)

    def emacs(self, function, *arguments):
        call = " ".join([function, *(json.dumps(a, ensure_ascii=False) for a in arguments)])
        return self.run(
            "emacsclient", "-s", f"{self.home}/emacs.sock", "--eval", f"({call})"
        ).strip()

    def start_gajim(self):
        self.start("screen", "Xvfb", "-displayfd", "1", "-screen", "0", "1100x800x24",
                   "-nolisten", "tcp")

        def display():
            return re.search(r"^\d+$", (self.home / "screen.log").read_text(), re.M)

        self.wait_for("the virtual screen did not start", display)
        # Flatpak cannot use a folder in /tmp for this.
        self.gajim_folder = Path(tempfile.mkdtemp(
            prefix="rjlab-", dir=os.environ["XDG_RUNTIME_DIR"]))
        (self.home / "gajim").mkdir()
        # A session bus of its own, or it would find the user's Gajim and passwords.
        self.start("gajim", "env", f"DISPLAY=:{display()[0]}",
                   f"XDG_RUNTIME_DIR={self.gajim_folder}", f"FLATPAK_USER_DIR={FLATPAKS}",
                   "dbus-run-session", "--", "flatpak", "run", "--user", "--die-with-parent",
                   "--nosocket=pulseaudio", f"--filesystem={self.home}/gajim",
                   f"--filesystem={REPO}/lab:ro", f"--env=LAB_SOCKET={self.home}/gajim/socket",
                   "--env=GSK_RENDERER=cairo", "--command=python3", "org.gajim.Gajim",
                   str(REPO / "lab/gajim_client.py"))

    def gajim(self, function, *arguments):
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(20)
            s.connect(f"{self.home}/gajim/socket")
            s.sendall(json.dumps([function, *arguments]).encode())
            s.shutdown(socket.SHUT_WR)
            answer = json.loads(s.makefile().read())
        if "error" in answer:
            raise Failed(f"Gajim, {function}: {answer['error']}")
        return answer["result"]

    def gajim_shows(self, *parts):
        """Count the messages on Gajim's screen that have each of these texts."""
        return sum(all(part in texts for part in parts) for texts in self.gajim("shown"))

    def start_profanity(self):
        self.start("profanity", "env", "TERM=xterm-256color", "tmux", "-D",
                   "-S", f"{self.home}/tmux.sock", "-f", "/dev/null")
        self.wait_for("tmux did not start", (self.home / "tmux.sock").exists)
        self.tmux("new-session", "-d", "-x", "300", "-y", "200",
                  "profanity", "-l", "DEBUG")  # logs all it sends and receives
        self.wait_for("Profanity did not start", lambda: "first time" in self.screen())

    def tmux(self, *arguments):
        return self.run("tmux", "-S", f"{self.home}/tmux.sock", *arguments)

    def screen(self):
        return self.tmux("capture-pane", "-p")

    def profanity(self, text):
        """Type TEXT into Profanity, and Enter."""
        self.tmux("send-keys", "-l", text)
        self.tmux("send-keys", "Enter")

    def in_profanity(self):
        """The messages in Profanity's open window, without time, as "name: text"."""
        lines = [line.strip() for line in self.screen().splitlines()[1:-2]]
        found = re.split(r"^\d\d:\d\d:\d\d . ", "\n".join(lines), flags=re.M)
        return [message.rstrip() for message in found[1:]]

    def profanity_shows(self, text):
        return sum(text in message for message in self.in_profanity())

    def start_gateway(self):
        self.start(
            "gateway", str(SLIDGE), "--legacy-module", "riverjabber",
            "--jid", GATEWAY, "--secret", "lab",
            "--server", "127.0.0.1", "--port", str(self.gateway_port),
            "--home-dir", f"{self.home}/slidge", "--user-jid-validator", ".*@localhost",
        )

    def set_up(self):
        config = self.home / "prosody.cfg.lua"
        config.write_text(PROSODY.format(
            home=self.home, gateway=GATEWAY,
            client_port=self.client_port, gateway_port=self.gateway_port,
        ))
        accounts = self.home / "prosody/localhost/accounts"
        accounts.mkdir(parents=True)
        for name in ("alice", "dave", "erin"):
            (accounts / f"{name}.dat").write_text('return { password = "lab" }')
        self.start("prosody", "prosody", "--config", str(config), "-F")
        self.wait_for("Prosody did not start",
                      lambda: is_open(self.client_port) and is_open(self.gateway_port))

        self.start_gateway()
        self.start("emacs", "emacs", "-Q", f"--fg-daemon={self.home}/emacs.sock",
                   "-l", str(REPO / "lab/client.el"))
        self.wait_for("Emacs did not start", (self.home / "emacs.sock").exists)
        self.emacs("jabber-connect-all")
        for name in ("dave", "alice"):
            self.register(name)
        step("set up: Prosody, gateway and jabber.el are connected")

    def register(self, name):
        self.emacs("lab-use", name)
        self.wait_for(f"jabber.el did not connect as {name}",
                      lambda: self.emacs("lab-connected-p") == "t")

        def registered():
            self.emacs("lab-register", GATEWAY)
            time.sleep(1)
            return self.emacs("lab-registered-p") == "t"

        self.wait_for(f"the gateway did not accept {name}", registered)

    def create_room(self):
        return self.bob("room", "create", "--name", "riverjabber lab", "--nickname", "bob",
                        *["--private"] * self.private)["owner_key"]

    def check(self):
        self.start_gajim()  # it needs a while
        room_key = self.create_room()
        room = f"{room_key.lower()}@{GATEWAY}"
        self.accept_and_join(room_key, room)
        step("join: alice accepted an invitation and entered the room")

        from_bob, from_alice = "Hello from bob ✓", "Hello from alice ✓"
        self.receive(room_key, room, from_bob)
        step("receive: bob's message reached jabber.el")

        def in_river(text):
            return [m for m in self.bob("message", "list", "--limit", "100", room_key)
                    if m["content"] == text]

        self.emacs("lab-send", room, from_alice)
        self.wait_for("alice's message did not reach River", lambda: in_river(from_alice))
        step("send: alice's message reached River")

        time.sleep(5)  # an unwanted second copy would come a little later
        bob = f"bob.{in_river(from_bob)[0]['author']}"
        alice = f"alice.{in_river(from_alice)[0]['author']}"
        counts = {
            "bob's message on screen": self.emacs("lab-shown", room, from_bob),
            f"in the history from {bob}": self.emacs("lab-stored", room, from_bob, bob),
            "alice's message on screen": self.emacs("lab-shown", room, from_alice),
            "in the history from alice": self.emacs("lab-stored", room, from_alice, alice),
            "in River": str(len(in_river(from_alice))),
        }
        wrong = [f"{what}: {n} times" for what, n in counts.items() if n != "1"]
        if wrong:
            raise Failed("expected each message once; " + "; ".join(wrong))
        step("each message is there exactly once, under the right name")

        self.receive(room_key, room, "Still there?")
        step("receive: still works after a pause")

        from_dave = "Hello from dave ✓"
        self.emacs("lab-use", "dave")
        self.accept_and_join(room_key, room)
        self.emacs("lab-send", room, from_dave)
        self.wait_for("dave's message did not reach River", lambda: in_river(from_dave))
        author = in_river(from_dave)[0]["author"]
        if author == in_river(from_alice)[0]["author"]:
            raise Failed("alice and dave are the same person in River")
        self.emacs("lab-use", "alice")
        self.wait_for("dave's message did not reach alice", lambda: self.emacs(
            "lab-stored", room, from_dave, f"dave.{author}") == "1")
        step("two accounts: dave is another person in the same room")

        # jabber.el has one list of people per room, for all of its accounts.
        self.emacs("lab-use", "dave")
        self.emacs("lab-leave", room)
        self.emacs("lab-use", "alice")
        self.check_people(room_key, room, alice, bob)

        self.check_gajim(room, from_bob, bob, f"dave.{author}", in_river)
        self.check_edits(room, from_alice, in_river)
        self.check_reactions(room_key, room, from_bob, alice, in_river)
        self.check_replies(room_key, room, alice, bob, f"dave.{author}", in_river)
        self.check_deletions(room_key, room, in_river)
        self.check_direct_messages(room_key, room, bob)
        self.check_profanity(room_key, room, bob, in_river)

        self.receive(room_key, room, "Deleted meanwhile")
        time.sleep(3)  # the gateway looks at what River has after 2 seconds
        self.emacs("lab-leave", room)
        self.stop("gateway")
        self.bob("message", "delete", room_key,
                 in_river("Deleted meanwhile")[0]["message_id"])
        self.bob("message", "unreact", room_key, in_river(from_bob)[0]["message_id"], "❤️",
                 who="carol")
        edited = "Hello from bob, edited ✓"
        self.bob("message", "edit", room_key, in_river(from_bob)[0]["message_id"], edited)
        self.start_gateway()
        self.join(room)
        self.receive(room_key, room, "Back again?")
        step("receive: still works after a gateway restart")
        self.wait_for("an edit made meanwhile did not arrive",
                      lambda: self.emacs("lab-shown", room, edited) == "1")
        step("edit: one made while the gateway was off arrives too")
        self.wait_for("a deletion made meanwhile did not arrive",
                      lambda: self.emacs("lab-shown", room, "Deleted meanwhile") == "0")
        step("deletion: one made while the gateway was off arrives too")
        self.wait_for_reactions(room, edited, f"{alice} 👍")
        step("reactions: one taken back while the gateway was off goes away too")

        late_online, late = "Sent a while ago", "Sent long ago"
        self.send_late(room_key, late_online, "-5m")
        self.wait_for("a late message did not arrive",
                      lambda: self.emacs("lab-shown", room, late_online) == "1")
        self.check_time(room, late_online, in_river)

        self.emacs("lab-leave", room)
        self.join(room)  # now jabber.el has caught up to "Back again?"
        time.sleep(1)
        self.emacs("lab-leave", room)
        self.send_late(room_key, late, "-10m")
        self.wait_for("the gateway did not store a late message", lambda: self.archived(late))
        self.join(room)
        self.wait_for("a late message did not arrive",
                      lambda: self.emacs("lab-shown", room, late) == "1")
        self.check_time(room, late, in_river)
        step("late: older messages still arrive, with River's time")

        self.check_own_room()
        self.check_bans(room_key, room)

    def check_gajim(self, room, from_bob, bob, dave, in_river):
        self.wait_for("Gajim did not start", (self.home / "gajim/socket").exists, 30)
        self.wait_for("Gajim has no window", lambda: self.gajim("ready"))
        self.gajim("connect", "dave", self.client_port)
        self.wait_for("Gajim did not connect", lambda: self.gajim("connected"))
        self.gajim("join", room)
        self.wait_for("bob's message did not reach Gajim",
                      lambda: self.gajim_shows(bob, from_bob))
        from_gajim = "Hello from Gajim ✓"
        self.gajim("send", from_gajim)
        self.wait_for("Gajim's message did not reach River", lambda: in_river(from_gajim))
        self.wait_for("Gajim's message did not reach jabber.el", lambda: self.emacs(
            "lab-stored", room, from_gajim, dave) == "1")
        time.sleep(3)  # an unwanted second copy would come a little later
        counts = [self.gajim_shows(bob, from_bob), self.gajim_shows(dave, from_gajim),
                  len(in_river(from_gajim))]
        if counts != [1, 1, 1]:
            raise Failed(f"Gajim: expected each message once, but found {counts}")
        step("Gajim: dave reads and writes, each message once")

    def check_replies(self, room_key, room, alice, bob, dave, in_river):
        def linked(answer, original):
            """Whether River has ANSWER once, as a reply to ORIGINAL."""
            found = in_river(answer)
            return len(found) == 1 and found[0]["reply_to"] and (
                found[0]["reply_to"]["message_id"] == in_river(original)[0]["message_id"])

        def everywhere(answer, author, original, original_author):
            self.wait_for(f"{answer!r} is not a reply in River",
                          lambda: linked(answer, original))
            quoted = f"> {original_author}:\n> {original}\n{answer}"
            self.wait_for(f"{answer!r} does not quote {original!r} in jabber.el", lambda:
                          self.emacs("lab-stored", room, quoted, author) == "1")
            # Gajim shows a real reply as a box with the original, without "> ".
            self.wait_for(f"{answer!r} is not a reply to {original!r} in Gajim", lambda:
                          self.gajim_shows(author, original_author, original, answer) == 1)

        question = "Tea or coffee? ✓"
        self.receive(room_key, room, question)
        self.wait_for("the question did not reach Gajim",
                      lambda: self.gajim_shows(bob, question))
        self.gajim("reply", question, "Tea, says Gajim")
        everywhere("Tea, says Gajim", dave, question, bob)
        step("reply: from Gajim")
        self.emacs("lab-reply", room, "Tea, says Gajim", "Coffee, says jabber.el")
        everywhere("Coffee, says jabber.el", alice, "Tea, says Gajim", dave)
        step("reply: from jabber.el, to another reply")
        self.bob("message", "reply", room_key,
                 in_river("Coffee, says jabber.el")[0]["message_id"], "Water, says River")
        everywhere("Water, says River", bob, "Coffee, says jabber.el", alice)
        step("reply: from River, to yours")

    def check_direct_messages(self, room_key, room, bob):
        keys = {m["member_id"]: m["verifying_key"]
                for m in self.bob("member", "list", room_key)}
        chat = f"{bob.rpartition('.')[2]}.{room_key}@{GATEWAY}".lower()
        me = {i["nickname"]: keys[i["member_id"]] for who in ("alice", "dave")
              for i in self.bob("identity", "whoami",
                                who=f".local/share/riverjabber/{who}@localhost")}

        def direct(name, text, before=()):
            return self.bob("dm", "send", "--", room_key, me[name], text,
                            before=before)["purge_token"]

        def in_river(text):
            return [m for t in self.bob("dm", "list", "--limit", "200", room_key)
                    for m in t["messages"] if m["body"] == text]

        def shown(text):
            return self.emacs("lab-shown", chat, text) == "1" \
                and self.emacs("lab-stored-like", chat, text) == "1"

        direct("alice", "Psst, alice")
        self.wait_for("bob's direct message did not arrive", lambda: shown("Psst, alice"), 25)
        self.emacs("lab-send", chat, "Yes, bob?")
        self.wait_for("alice's direct message did not reach bob",
                      lambda: len(in_river("Yes, bob?")) == 1)
        self.emacs("lab-reply", chat, "Psst, alice", "What is it?")
        self.wait_for("alice's reply did not reach bob, with a quote", lambda: len(
            in_river("> Psst, alice\nWhat is it?")) == 1)
        self.emacs("lab-correct", chat, "Never mind")
        self.wait_for("jabber.el does not say that River cannot edit", lambda: self.emacs(
            "lab-shown", chat, "River cannot edit direct messages") == "1")
        step("direct messages: both ways in jabber.el, with quotes; no edits")

        self.emacs("lab-disconnect")
        self.wait_for("jabber.el did not disconnect",
                      lambda: self.emacs("lab-connected-p") != "t")
        token = direct("alice", "While you were away", before=("faketime", "-f", "-1d"))
        self.wait_for("the gateway did not pass on a direct message",
                      lambda: self.has_shown(token), 25)
        self.emacs("lab-connect")
        self.wait_for("Prosody did not keep a direct message",
                      lambda: shown("While you were away"), 25)
        [sent] = in_river("While you were away")
        if self.emacs("lab-time", chat, sent["body"]) != str(sent["timestamp_unix"]):
            raise Failed("a direct message that waited in Prosody has the wrong time")
        self.join(room)
        step("direct messages: one from while you were away, with its own time")

        # Prosody gives a direct message only to the client with the highest priority,
        # and that would be dave's jabber.el.
        self.emacs("lab-use", "dave")
        self.emacs("lab-disconnect")
        self.wait_for("dave's jabber.el did not disconnect",
                      lambda: self.emacs("lab-connected-p") != "t")
        self.emacs("lab-use", "alice")
        direct("dave", "Psst, dave")
        self.gajim("chat", chat)
        self.wait_for("bob's direct message did not reach Gajim",
                      lambda: self.gajim_shows("Psst, dave") == 1, 25)
        self.gajim("send", "Yes, says Gajim")
        self.wait_for("Gajim's direct message did not reach bob",
                      lambda: len(in_river("Yes, says Gajim")) == 1)
        self.gajim("reply", "Psst, dave", "What, says Gajim")
        self.wait_for("Gajim's reply did not reach bob, with a quote", lambda: len(
            in_river("> Psst, dave\nWhat, says Gajim")) == 1)
        time.sleep(12)  # the next look would show an unwanted second copy
        in_gajim = [texts[-1] for texts in self.gajim("shown")].count("Psst, dave")
        self.gajim("show_room", room)
        # A reply quotes the first one, so count whole messages.
        for text in ("Psst, alice", "While you were away"):
            if self.emacs("lab-direct", chat, text) != "1":
                raise Failed(f"{text!r} is not there exactly once")
        if in_gajim != 1:
            raise Failed("bob's direct message is not in Gajim exactly once")
        step("direct messages: both ways in Gajim, and each only once")

    def check_profanity(self, room_key, room, bob, in_river):
        self.start_profanity()
        for setting in ("/occupants default hide", "/roster hide"):
            self.profanity(setting)
        self.profanity(f"/connect erin@localhost server 127.0.0.1 port {self.client_port}"
                       " tls disable")
        self.wait_for("Profanity does not ask for the password",
                      lambda: "Enter password:" in self.screen())
        self.profanity("lab")
        self.wait_for("Profanity did not connect",
                      lambda: self.profanity_shows("logged in successfully"))

        self.profanity(f"/msg {GATEWAY} register")
        for answered in range(20):
            self.wait_for("the gateway did not go on with the registration", lambda:
                          self.profanity_shows("(or 'abort')") > answered
                          or self.profanity_shows("Success, welcome!"))
            if self.profanity_shows("Success, welcome!"):
                break
            self.profanity("no")
        code = self.bob("invite", "create", room_key)["invitation_code"]
        self.profanity(f"invite-accept {code}")
        self.wait_for("the gateway did not accept erin's invitation",
                      lambda: self.profanity_shows(f"xmpp:{room}?join"))
        step("Profanity: erin registers and accepts an invitation, by chat")

        def shows(message):
            self.wait_for(f"Profanity does not show {message!r} once",
                          lambda: self.in_profanity().count(message) == 1)

        def reaches_river(text):
            self.wait_for(f"{text!r} did not reach River once",
                          lambda: len(in_river(text)) == 1)
            return in_river(text)[0]

        question, hello = "Who is there? ✓", "Hello from Profanity ✓"
        self.profanity(f"/join {room} nick me")
        self.wait_for("Profanity did not enter the room",
                      lambda: self.profanity_shows("You have joined the room as erin."))
        self.bob("message", "send", room_key, question)
        shows(f"{bob}: {question}")
        self.profanity(hello)
        erin = f"erin.{reaches_river(hello)['author']}"
        self.wait_for("erin's message did not reach jabber.el", lambda: self.emacs(
            "lab-stored", room, hello, erin) == "1")
        step("Profanity: erin reads and writes in the room")

        self.profanity("/correct Correct ✓")
        reaches_river("Correct ✓")
        self.profanity("/correct Corrected ✓")  # this names the correction before it
        message_id = reaches_river("Corrected ✓")["message_id"]
        if in_river(hello) or in_river("Correct ✓"):
            raise Failed("erin's correction became a new message")
        question_id = in_river(question)[0]["message_id"]
        self.bob("message", "edit", room_key, question_id, "Who is it? ✓")
        shows(f"{bob}: Who is it? ✓")
        self.bob("message", "react", room_key, question_id, "🎉")
        self.bob("message", "reply", room_key, message_id, "Welcome, erin")
        answer = f"{bob}: > {erin}:\n> Corrected ✓\nWelcome, erin"
        shows(answer)
        self.bob("message", "send", room_key, "Oops, erin")
        shows(f"{bob}: Oops, erin")
        self.bob("message", "delete", room_key, in_river("Oops, erin")[0]["message_id"])
        self.wait_for("Profanity still shows a deleted message",
                      lambda: not self.profanity_shows("Oops, erin"))
        # Profanity completes ">" to a quote of the newest message.
        self.bob("message", "send", room_key, "Tea, erin?")
        shows(f"{bob}: Tea, erin?")
        self.tmux("send-keys", "-l", ">")
        self.tmux("send-keys", "Tab")
        self.wait_for("Profanity does not quote", lambda: "\n> Tea, erin?" in self.screen())
        self.tmux("send-keys", "M-Enter")
        self.profanity("Yes, please")
        self.wait_for("erin's quote did not reach River", lambda: any(
            re.fullmatch(r"> Tea, erin\?\n+Yes, please", m["content"])
            for m in self.bob("message", "list", room_key)))
        step("Profanity: corrections, replies, quotes and deletions")

        self.profanity("/close")
        time.sleep(2)  # Profanity mixes up leaving and coming back at once
        self.profanity(f"/join {room} nick me")
        self.wait_for("the history did not reach Profanity",
                      lambda: self.profanity_shows("Yes, please"))  # the newest
        for message in (f"{bob}: Who is it? ✓", f"{erin}: Corrected ✓", answer):
            shows(message)
        for text in (question, hello, "Correct ✓", "Oops, erin", "retracted the message", "🎉"):
            if self.profanity_shows(text):
                raise Failed(f"after coming back, Profanity shows {text!r}")
        step("Profanity: coming back shows each message once, as it is now")

        [me] = [m["verifying_key"] for m in self.bob("member", "list", room_key)
                if m["member_id"] == erin.rpartition(".")[2]]
        self.bob("dm", "send", "--", room_key, me, "Psst, erin")
        self.profanity(f"/msg {bob}")  # from the room, by nickname
        self.wait_for("bob's direct message did not reach Profanity",
                      lambda: self.profanity_shows("Psst, erin"), 25)
        self.profanity("Yes, says erin")
        self.wait_for("erin's direct message did not reach bob", lambda: [
            m["body"] for t in self.bob("dm", "list", "--limit", "200", room_key)
            for m in t["messages"]].count("Yes, says erin") == 1)
        time.sleep(12)  # the next look would show an unwanted second copy
        for text in ("Psst, erin", "Yes, says erin"):
            if self.profanity_shows(text) != 1:
                raise Failed(f"Profanity does not show {text!r} once")
        step("Profanity: direct messages both ways, each once")

    def has_shown(self, token):
        """Whether the gateway passed on this direct message."""
        rooms = sqlite3.connect(self.home / "slidge/slidge.sqlite", timeout=5)
        try:
            return rooms.execute("SELECT 1 FROM contact WHERE extra_attributes LIKE ?",
                                 (f"%{token}%",)).fetchone()
        finally:
            rooms.close()

    def check_deletions(self, room_key, room, in_river):
        def gone(text):
            self.wait_for(f"River still has {text!r}", lambda: not in_river(text))
            self.wait_for(f"jabber.el still shows {text!r}", lambda: (
                self.emacs("lab-shown", room, text), self.emacs("lab-deleted", room, text)
            ) == ("0", "1"))
            self.wait_for(f"Gajim still shows {text!r}", lambda: not self.gajim_shows(text))

        def shown(text):
            self.wait_for(f"{text!r} did not arrive", lambda: self.emacs(
                "lab-shown", room, text) == "1" and self.gajim_shows(text) == 1)

        self.gajim("send", "Oops, says Gajim")
        self.emacs("lab-send", room, "Oops, says jabber.el")
        self.bob("message", "send", room_key, "Oops, says River")
        for text in ("Oops, says Gajim", "Oops, says jabber.el", "Oops, says River"):
            shown(text)

        self.emacs("lab-delete", room, "Oops, says River")  # not hers
        time.sleep(4)
        if not in_river("Oops, says River"):
            raise Failed("alice deleted bob's message in River")
        shown("Oops, says River")
        step("deletion: refused for someone else's message")

        self.gajim("delete", "Oops, says Gajim")
        self.wait_for("Gajim does not ask", lambda: self.gajim("confirm"))
        gone("Oops, says Gajim")
        step("deletion: from Gajim")
        self.emacs("lab-delete", room, "Oops, says jabber.el")
        gone("Oops, says jabber.el")
        step("deletion: from jabber.el")
        self.bob("message", "delete", room_key, in_river("Oops, says River")[0]["message_id"])
        gone("Oops, says River")
        step("deletion: from River")

        self.gajim("send", "Edit me, Gajim")
        self.bob("message", "send", room_key, "Edit me, River")
        shown("Edit me, Gajim")
        shown("Edit me, River")
        self.gajim("edit", "Edit me, Gajim", "Edited by Gajim")
        self.bob("message", "edit", room_key, in_river("Edit me, River")[0]["message_id"],
                 "Edited by River")
        shown("Edited by Gajim")
        shown("Edited by River")
        self.bob("message", "delete", room_key,
                 in_river("Edited by River")[0]["message_id"])
        self.gajim("delete", "Edited by Gajim")
        self.wait_for("Gajim does not ask", lambda: self.gajim("confirm"))
        gone("Edited by River")
        gone("Edited by Gajim")
        step("deletion: of edited messages")

    def check_own_room(self):
        """alice makes a room and invites bob, all from jabber.el."""
        self.emacs("lab-say", GATEWAY, "room-create Lab of alice")
        self.wait_for("the gateway did not create a room", timeout=70, check=lambda:
                      "invite-create" in self.emacs("lab-last-reply", GATEWAY))
        answer = self.emacs("lab-last-reply", GATEWAY).strip('"')
        room = re.search(r"xmpp:(\S+)\?join", answer)[1]
        room_key = answer.split()[-1]
        self.join(room)
        self.emacs("lab-say", GATEWAY, f"invite-create {room_key}")
        self.wait_for("the gateway made no invitation", lambda:
                      "An invitation to" in self.emacs("lab-last-reply", GATEWAY))
        # Emacs prints a line break as a backslash and an n.
        code = self.emacs("lab-last-reply", GATEWAY).strip('"').split("\\n")[-1]
        self.bob("invite", "accept", "--nickname", "bob", "--", code)
        self.receive(room_key, room, "Nice room")
        self.emacs("lab-send", room, "Thank you")
        self.wait_for("alice's message did not reach her own room", lambda: any(
            m["content"] == "Thank you" for m in self.bob("message", "list", room_key)))
        [alice] = [m for m in self.bob("member", "list", room_key)
                   if m["verifying_key"] == room_key]
        name = f"alice.{alice['member_id']}"
        self.wait_for("alice is not the owner of her room", lambda: self.emacs(
            "lab-person", room, name).startswith('"owner '))
        step("room-create, invite-create: alice owns a room, and bob came to it")

    def check_bans(self, room_key, room):
        def ban(who):
            [me] = [i for i in self.bob("identity", "whoami", who=who)
                    if i["room"] == room_key]
            self.bob("member", "ban", room_key, me["member_id"])

        from_carol = "Hello from carol ✓"
        self.bob("message", "send", room_key, from_carol, who="carol")
        self.wait_for("carol's message did not arrive",
                      lambda: self.emacs("lab-shown", room, from_carol) == "1")
        ban("carol")
        self.receive(room_key, room, "Carol is gone")
        if self.emacs("lab-shown", room, from_carol) != "1":
            raise Failed("carol's message went away with her")

        ban(".local/share/riverjabber/alice@localhost")
        self.wait_for("the room does not say that alice was banned",
                      lambda: self.emacs("lab-stored-like", room, "You were banned") == "1")
        unwanted = "Alice is gone"
        self.bob("message", "send", room_key, unwanted)
        self.stop("gateway")
        self.start_gateway()
        self.join(room)
        time.sleep(5)  # the gateway would look for missed messages after 2 seconds
        if self.emacs("lab-stored-like", room, "You were banned") != "1":
            raise Failed("the room says more than once that alice was banned")
        if self.emacs("lab-stored-like", room, unwanted) != "0":
            raise Failed("the gateway still listens to a room that banned alice")
        step("bans: others keep their messages; yours is announced once, then silence")

    def check_people(self, room_key, room, alice, bob):
        code = self.bob("invite", "create", room_key)["invitation_code"]
        self.bob("invite", "accept", "--nickname", "carol", "--", code, who="carol")
        carol = f"carol.{self.bob('room', 'list', who='carol')[0]['self_member_id']}"

        def person(name):
            return self.emacs("lab-person", room, name).strip('"')

        keys = {m["member_id"]: m["verifying_key"]
                for m in self.bob("member", "list", room_key)}

        def described(name, affiliation):
            member_id = name.rpartition(".")[2]
            return f"{affiliation} {member_id}.{keys[member_id]}@{GATEWAY}".lower()

        if self.emacs("lab-nick", room) != f'"{alice}"':
            raise Failed("jabber.el does not know that the room calls us " + alice)
        self.wait_for("the room does not show bob as its owner",
                      lambda: person(bob).startswith(described(bob, "owner")))
        try:
            self.wait_for("the room does not show carol as a member",
                          lambda: person(carol).startswith(described(carol, "member")))
        except Failed as error:
            raise Failed(f"{error}. It shows: {person(carol)}")
        self.wait_for("jabber.el does not say that carol came in", lambda: self.emacs(
            "lab-notices", room, f"{carol} <") != "0")
        # XMPP forbids this character: passed on, it would stop the gateway.
        self.bob("member", "set-nickname", room_key, "rob\x01ert")
        robert = bob.replace("bob.", "robert.")
        self.wait_for("bob's new nickname does not show",
                      lambda: person(robert) != "nil" and person(bob) == "nil")
        self.bob("member", "set-nickname", room_key, "bob")
        self.wait_for("bob's old nickname did not come back", lambda: person(bob) != "nil")
        step("people: real roles, addresses and new nicknames")

        # The first time, jabber.el redraws the room with the history it missed,
        # without its own notices.
        for _ in range(2):
            self.emacs("lab-leave", room)
            self.join(room)
            time.sleep(1)
        # The false warning would come with this notice.
        self.wait_for("jabber.el does not say that the room changed our nickname",
                      lambda: self.emacs("lab-notices", room, "Your nick was changed") != "0")
        if self.emacs("lab-notices", room, "exposes your real JID") != "0":
            raise Failed("jabber.el says that the room exposes our address")
        if self.emacs("lab-stored-like", room, f"{carol}: joined the room") != "1":
            raise Failed("River's message that carol joined is not in the history once")
        if self.emacs("lab-stored-like", room, "enters the room") != "0":
            raise Failed("jabber.el stored its own notice")
        step("notices: no false warning, and only River's own are stored")

        mine = ".local/share/riverjabber/alice@localhost"
        new_name = alice.replace("alice.", "alicia.")
        self.bob("member", "set-nickname", room_key, "alicia", who=mine)
        self.wait_for("jabber.el did not follow our own new nickname",
                      lambda: self.emacs("lab-nick", room) == f'"{new_name}"')
        self.bob("member", "set-nickname", room_key, "alice", who=mine)
        self.wait_for("jabber.el did not follow our old nickname",
                      lambda: self.emacs("lab-nick", room) == f'"{alice}"')
        step("your own new nickname: jabber.el stays in the room under it")

    def send_late(self, room_key, text, when):
        self.bob("message", "send", room_key, text, before=("faketime", "-f", when))

    def check_time(self, room, text, in_river):
        sent = datetime.fromisoformat(in_river(text)[0]["timestamp"])
        if self.emacs("lab-time", room, text) != str(int(sent.timestamp())):
            raise Failed(f"{text!r} has the wrong time")

    def archived(self, text):
        archive = sqlite3.connect(self.home / "slidge/slidge.sqlite", timeout=5)
        try:
            return archive.execute("SELECT 1 FROM mam WHERE body = ?", (text,)).fetchone()
        finally:
            archive.close()

    def check_edits(self, room, original, in_river):
        def shown(text):
            return self.emacs("lab-shown", room, text) == "1" \
                and self.emacs("lab-stored", room, text, "%") == "1"

        self.emacs("lab-correct", room, "Edited ✓")
        self.wait_for("alice's edit did not reach River", lambda: in_river("Edited ✓"))
        if in_river(original):
            raise Failed("alice's edit became a new message")
        too_long = "long " * 400
        self.emacs("lab-correct", room, too_long)
        self.wait_for("River did not refuse an edit that is too long", lambda:
                      "message too large" in (self.home / "gateway.log").read_text())
        self.wait_for("a refused edit was not undone", lambda: shown("Edited ✓"))
        if in_river(too_long):
            raise Failed("River took an edit that is too long")
        step("edit: reaches River; one that River refuses is undone")

    def wait_for_reactions(self, room, text, expected):
        try:
            self.wait_for("", lambda: self.emacs("lab-reactions", room, text) == f'"{expected}"')
        except Failed:
            raise Failed(f"expected the reactions {expected}; jabber.el has "
                         + self.emacs("lab-reactions", room, text))

    def check_reactions(self, room_key, room, text, alice, in_river):
        message_id = in_river(text)[0]["message_id"]
        carol_id = self.bob("room", "list", who="carol")[0]["self_member_id"]
        carol, alice_id = f"carol.{carol_id}", alice.rpartition(".")[2]

        def react(emoji, shown, **in_river_now):
            self.emacs("lab-react", room, text, emoji)
            self.wait_for(f"River does not have the reactions {in_river_now}", lambda: {
                e: sorted(ids) for e, ids in in_river(text)[0]["reactors"].items()
            } == {e: sorted(ids) for e, ids in in_river_now.items()})
            # jabber.el works out the next change from what it shows.
            self.wait_for_reactions(room, text, shown)
            time.sleep(1)  # jabber.el counts in whole seconds, and can drop the first of two

        self.bob("message", "react", room_key, message_id, "❤️", who="carol")
        self.wait_for_reactions(room, text, f"{carol} ❤️")
        both = [alice_id, carol_id]
        react("❤️", f"{alice} ❤️, {carol} ❤️", **{"❤️": both})
        react("👍", f"{alice} ❤️, {alice} 👍, {carol} ❤️", **{"❤️": both, "👍": [alice_id]})
        now = f"{alice} 👍, {carol} ❤️"
        react("❤️", now, **{"❤️": [carol_id], "👍": [alice_id]})
        time.sleep(5)  # an older state would come back a little later
        self.wait_for_reactions(room, text, now)
        step("reactions: under the right names, in both directions")

        refusals = (self.home / "gateway.log").read_text().count("message too large")
        self.emacs("lab-react", room, text, "long " * 400)
        self.wait_for("River did not refuse a reaction that is too long", lambda: (
            self.home / "gateway.log").read_text().count("message too large") > refusals)
        self.wait_for_reactions(room, text, now)
        step("reactions: one that River refuses is undone")

        self.bob("member", "set-nickname", room_key, "caroline", who="carol")
        self.wait_for_reactions(room, text, now.replace("carol.", "caroline."))
        self.bob("member", "set-nickname", room_key, "carol", who="carol")
        self.wait_for_reactions(room, text, now)
        step("reactions: they follow a new nickname")

    def accept_and_join(self, room_key, room):
        code = self.bob("invite", "create", room_key)["invitation_code"]
        self.emacs("lab-say", GATEWAY, f"invite-accept {code}")
        try:
            self.wait_for("the gateway did not accept the invitation",
                          lambda: room_key.lower() in self.emacs("lab-last-reply", GATEWAY))
        except Failed as error:
            raise Failed(f"{error}. It said: {self.emacs('lab-last-reply', GATEWAY)}")
        self.join(room)

    def join(self, room):
        def joined():
            if self.emacs("lab-joined", room) != "t":
                self.emacs("lab-join", room, "me")
                time.sleep(1)
            return self.emacs("lab-joined", room) == "t"

        self.wait_for("could not enter the room", joined)

    def receive(self, room_key, room, text):
        self.bob("message", "send", room_key, text)
        self.wait_for(f"bob's message {text!r} did not reach jabber.el",
                      lambda: self.emacs("lab-shown", room, text) != "0")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", action="store_true",
                        help="leave the lab running until you press Enter")
    parser.add_argument("--private", action="store_true", help="use a private room")
    options = parser.parse_args()

    check_programs()
    if not is_open(7509):
        sys.exit(START_FREENET)
    run(Lab(options.private), options.keep)


def run(lab, keep=False):
    """Set up a lab, do its checks and clean up."""
    # Closing the terminal sends SIGHUP.
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: sys.exit(1))
    passed = False
    try:
        try:
            lab.set_up()
            lab.check()
            passed = True
        except (Failed, subprocess.TimeoutExpired) as error:
            print(f"FAIL  {error}")
            for picture in (
                    lambda: lab.gajim("picture", f"{lab.home}/gajim/screen.png"),
                    lambda: (lab.home / "profanity.txt").write_text(lab.screen())):
                try:
                    picture()
                except (Failed, OSError):
                    pass  # that client was not running
        if keep:
            input(f"emacsclient -s {lab.home}/emacs.sock -c\n"
                  f"tmux -S {lab.home}/tmux.sock attach\nPress Enter to stop. ")
    finally:
        # A second signal must not cut the clean-up short.
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(sig, signal.SIG_IGN)
        lab.stop_all()
        if passed:
            shutil.rmtree(lab.home)
        else:
            print(f"Logs: {lab.home}")
    sys.exit(not passed)


if __name__ == "__main__":
    main()
