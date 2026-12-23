import os
import signal
import subprocess
import time
from datetime import UTC, datetime, timedelta

import pytest

from .fake_riverctl import UNREADABLE
from .stand_in import wait_for

BANNED = "You were banned from this room. You will not get new messages."


def test_an_unreadable_message_gets_its_text_when_the_key_arrives(room, river):
    number = river.write(river.owner, "The cake is in the shed", locked=True)
    river.write(river.carol, "Good")
    room.message("Good")
    assert room.texts() == [UNREADABLE, "Good"]
    river.do("lock", message_id=number, locked=False)
    room.message("The cake is in the shed")
    room.settle()
    assert room.texts() == ["The cake is in the shed", "Good"]


def test_an_unreadable_reply_gets_its_quote_when_the_key_arrives(room, river):
    question = river.write(river.owner, "Tea or coffee?")
    bob = room.message("Tea or coffee?")["nick"]
    number = river.write(river.carol, "Tea", reply_to=question, locked=True)
    room.message(UNREADABLE)
    river.do("lock", message_id=number, locked=False)
    room.message(f"> {bob}:\n> Tea or coffee?\nTea")


def test_a_key_that_arrives_while_the_gateway_is_off_works_too(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    number = river.write(river.owner, "The cake is in the shed", locked=True)
    room.message(UNREADABLE)
    own_gateway.stop()
    river.do("lock", message_id=number, locked=False)
    for _ in range(2):  # the second start must not repeat it
        own_gateway.start()
        room.enter()
        room.message("The cake is in the shed", 10)
        room.settle()
        own_gateway.stop()
    assert room.texts() == ["The cake is in the shed"]
    assert list(room.edits_seen.values()) == ["The cake is in the shed"]


def test_a_text_you_have_never_becomes_unreadable(room, river):
    number = river.write(river.owner, "helo")
    river.do("edit", message_id=number, author=river.owner["key"], content="hello")
    room.message("hello")
    river.do("lock", message_id=number, locked=True)
    room.settle()
    assert room.texts() == ["hello"]


@pytest.mark.parametrize("gateway_is", ["on", "off"])
def test_if_you_are_banned_the_room_says_so_once_and_then_stays_quiet(own_gateway, gateway_is):
    river = own_gateway.new_river_room()
    alice = own_gateway.client("alice")
    room = alice.join(river)
    room.say("Hi all")
    room.settle()
    if gateway_is == "off":
        own_gateway.stop()
    river.ban(room.me)
    river.write(river.owner, "secret", locked=True)
    if gateway_is == "off":
        own_gateway.start()
        room.enter()

    def notices():
        return [text for text in room.texts() if "banned" in text]
    assert wait_for(notices, 6), room.texts()
    assert wait_for(lambda: not own_gateway.streams(river))
    own_gateway.restart()
    room.enter()
    river.write(river.owner, "more secrets", locked=True)
    time.sleep(1)
    assert len(notices()) == 1
    assert room.texts() == ["Hi all", *notices()]
    assert not own_gateway.streams(river)

    before = len(alice.inbox)
    room.post("<body>Why?</body>")
    assert wait_for(lambda: [e for e in alice.inbox[before:] if e.get("type") == "error"])


def test_after_a_ban_a_new_invitation_works(own_gateway):
    river = own_gateway.new_river_room()
    alice = own_gateway.client("alice")
    room = alice.join(river)
    river.ban(room.me)
    room.message(BANNED, 6)
    for answer in ("leave-group", "0", "yes"):
        alice.command(answer)
    room = alice.join(river)
    river.write(river.owner, "Welcome back")
    room.message("Welcome back")


def test_after_a_ban_a_new_invitation_works_even_if_you_left_by_hand(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    river.ban(room.me)
    room.message(BANNED, 6)
    folder = own_gateway.home / ".local/share/riverjabber/alice@localhost"
    subprocess.run([own_gateway.riverctl, "--config-dir", folder, "room", "leave", river.key],
                   env={"FAKE_RIVER": str(own_gateway.river)}, check=True)
    room = own_gateway.client("alice").join(river)
    river.write(river.owner, "Welcome back")
    room.message("Welcome back")


def test_what_was_written_before_a_ban_still_arrives(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    room.settle()
    own_gateway.stop()
    hours_ago = [(datetime.now(UTC) - timedelta(hours=h)) for h in range(4)]
    river.write(river.owner, "before", timestamp=hours_ago[3].isoformat())
    river.write(river.owner, "unreadable", timestamp=hours_ago[3].isoformat(), locked=True)
    river.ban(room.me, at=hours_ago[2].timestamp())
    river.write(river.owner, "after", timestamp=hours_ago[1].isoformat())
    own_gateway.start()
    room.enter()
    room.message(BANNED, 6)
    assert room.texts() == ["before", BANNED]


@pytest.mark.parametrize("gateway_is", ["on", "off"])
def test_being_dropped_for_being_quiet_is_not_a_ban(own_gateway, gateway_is):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    room.settle()
    if gateway_is == "off":
        own_gateway.stop()
    me = room.me
    river.do("drop", key=me["key"])
    river.ban(me, enforcement="undetermined")  # by someone who may not have the right
    river.write(river.owner, "Quiet here")
    if gateway_is == "off":
        own_gateway.start()
        room.enter()
    room.message("Quiet here", 10)
    time.sleep(4)  # until the gateway has looked at the people again
    river.write(river.owner, "Still quiet")
    room.message("Still quiet")
    assert room.texts() == ["Quiet here", "Still quiet"]


def test_after_a_ban_you_see_nothing_newer_even_if_the_stream_was_silent(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    room.settle()
    [stream] = own_gateway.streams(river)
    os.kill(stream, signal.SIGSTOP)
    river.ban(room.me, at=time.time() - 60)
    river.write(river.owner, "Alice is gone")
    room.message(BANNED, 13)
    assert room.texts() == [BANNED]
