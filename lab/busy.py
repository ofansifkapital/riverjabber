#!/usr/bin/env python3
"""Check a busy private room: nothing lost, doubled or shuffled, and how fast it is.

    .venv/bin/python lab/busy.py [PEOPLE]

Like lab.py, but on its own Freenet node, which talks to nobody. It compares with
what River has: in a full room, River itself can drop a message that riverctl calls
sent, if its author was just being removed for being quiet.
"""

import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from lab import (
    GATEWAY, RIVERCTL, Failed, Lab, check_programs, free_port, is_open, run, step)

FREENET = RIVERCTL.replace("riverctl", "freenet")
ROUNDS = 2
ENTER_LIMIT = 3  # seconds


class BusyLab(Lab):
    def __init__(self, people):
        # Every person keeps a copy of the room: too much for a /tmp in memory.
        folder = Path.home() / ".cache"
        folder.mkdir(exist_ok=True)
        super().__init__(private=True, folder=folder)
        self.in_river = set()
        self.names = [f"p{n:03}" for n in range(people)]
        self.node_port = free_port()
        # The gateway has no setting for another node, so give it this riverctl.
        wrapper = self.home / "riverctl"
        wrapper.write_text(
            f"#!/bin/sh\nexec {RIVERCTL} --node-url 'ws://127.0.0.1:{self.node_port}"
            "/v1/contract/command?encodingProtocol=native' \"$@\"\n")
        wrapper.chmod(0o755)
        self.riverctl = self.env["RIVERCTL_PATH"] = str(wrapper)

    def set_up(self):
        for folder in ("node-config", "node-data"):
            (self.home / folder).mkdir()
        self.start("node", FREENET, "local", "--ws-api-port", str(self.node_port),
                   "--telemetry-enabled=false", "--disable-auto-update",
                   "--config-dir", f"{self.home}/node-config",
                   "--data-dir", f"{self.home}/node-data")
        self.wait_for("the local node did not start", lambda: is_open(self.node_port))
        super().set_up()

    def everyone(self, action):
        """Do something as every person, a few at a time, and return the seconds it took."""
        start = time.monotonic()
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(action, self.names))
        return time.monotonic() - start

    def differences(self, room_key, room, returned=False):
        """Whom only one of them lists. You are always in your own list.

        When you return, jabber.el still lists who left meanwhile: do not count those.
        """
        river = {f"{m['nickname']}.{m['member_id']}" for m in self.bob("member", "list", room_key)}
        shown = set(self.emacs("lab-people", room).strip('"').split())
        river.add(self.emacs("lab-nick", room).strip('"'))
        return [f"{name} only in {place}" for place, names in (
            ("River", river - shown), ("jabber.el", set() if returned else shown - river)) for name in sorted(names)]

    def wait_for_everyone(self, *where):
        try:
            self.wait_for("", lambda: not self.differences(*where))
        except Failed:
            raise Failed(f"wrong list of people: {self.differences(*where)}")

    def leave(self, room):
        self.emacs("lab-leave", room)
        self.wait_for("could not leave the room", lambda: self.emacs("lab-joined", room) != "t")
        time.sleep(1)  # jabber.el ignores us if we come back at once

    def enter(self, room_key, room, starting=False):
        start = time.monotonic()
        if starting:  # until the gateway is ready, it refuses
            self.join(room)
        else:
            self.emacs("lab-join", room, "me")
        self.wait_for("could not enter the room", lambda: self.emacs("lab-joined", room) == "t")
        self.wait_for_everyone(room_key, room, True)
        return time.monotonic() - start

    def history(self, room):
        """What jabber.el stored from the crowd, in its order."""
        [path] = self.home.glob(".emacs.d/jabber/*.db")
        with sqlite3.connect(path, timeout=5) as db:
            return [text for text, in db.execute(
                "SELECT body FROM message WHERE peer = ? AND body LIKE 'round %' "
                "ORDER BY timestamp, id", (room,))]

    def check_history(self, room_key, room):
        expected = self.in_river
        try:
            self.wait_for("", lambda: len(self.history(room)) >= len(expected), 30)
        except Failed:
            pass
        texts = self.history(room)
        lost, doubled = expected - set(texts), len(texts) - len(set(texts))
        # Compare times, because messages of the same moment have no order.
        when = {m["content"]: m["timestamp"] for m in self.bob(
            "message", "list", "--limit", "2000", room_key)}
        times = [when[text] for text in texts if text in when]
        shuffled = times != sorted(times)
        if lost or doubled or shuffled:
            raise Failed(f"{len(lost)} lost, {doubled} doubled, shuffled: {shuffled};"
                         f" for example {sorted(lost)[:3]}")

    def check(self):
        room_key = self.create_room()
        room = f"{room_key.lower()}@{GATEWAY}"
        self.accept_and_join(room_key, room)

        # bob's folder has one file for all rooms, so he invites one at a time.
        start = time.monotonic()
        codes = {name: self.bob("invite", "create", room_key)["invitation_code"]
                 for name in self.names}
        self.everyone(lambda name: self.bob(
            "invite", "accept", "--nickname", name, "--", codes[name], who=name))
        step(f"{len(self.names)} people joined in {time.monotonic() - start:.0f} s")
        self.wait_for_everyone(room_key, room)
        step("jabber.el shows everyone River lists")

        def write(number):
            took = self.everyone(lambda name: self.bob(
                "message", "send", room_key, f"round {number} from {name}", who=name))
            kept = {m["content"] for m in self.bob("message", "list", "--limit", "2000", room_key)
                    if m["content"].startswith(f"round {number} ")}
            self.in_river |= kept
            return f"{len(self.names)} messages in {took:.0f} s, River kept {len(kept)}"

        for number in range(ROUNDS - 1):
            result = write(number)
            self.check_history(room_key, room)
            step(f"round {number}: {result}; all there once, in order")

        self.leave(room)
        result = write(ROUNDS - 1)
        people = len(self.bob("member", "list", room_key))
        time.sleep(2)
        times = {"with messages to catch up on": self.enter(room_key, room)}
        self.check_history(room_key, room)
        step(f"while away: {result}; all there once, in order")

        self.leave(room)
        times["again"] = self.enter(room_key, room)
        self.leave(room)
        self.stop("gateway")
        self.start_gateway()
        starting = self.enter(room_key, room, starting=True)
        time.sleep(5)  # the gateway looks for missed messages after 2 seconds
        self.check_history(room_key, room)
        step("gateway restart: still every message once, in order")

        for command in (("member", "list"), ("message", "list"), ("dm", "list")):
            start = time.monotonic()
            self.bob(*command, room_key, who=".local/share/riverjabber/alice@localhost")
            print(f"      riverctl {' '.join(command)}: {time.monotonic() - start:.2f} s")
        for what, seconds in times.items():
            print(f"      entering {what}: {seconds:.1f} s, {people} people")
        print(f"      starting the gateway and entering: {starting:.1f} s")
        if max(times.values()) > ENTER_LIMIT:
            raise Failed(f"entering takes longer than {ENTER_LIMIT} seconds")
        step("entering is fast enough")


def main():
    check_programs()
    run(BusyLab(int(sys.argv[1]) if len(sys.argv) > 1 else 100))


if __name__ == "__main__":
    main()
