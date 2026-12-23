import time

import pytest

from .fake_riverctl import UNREADABLE
from .stand_in import wait_for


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
    number = river.write(river.carol, "Tea", reply_to=question, locked=True)
    room.message(UNREADABLE)
    river.do("lock", message_id=number, locked=False)
    room.message("> Tea or coffee?\n\nTea")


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
    river.do("ban", key=room.me["key"])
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
    river.do("ban", key=room.me["key"])
    assert wait_for(lambda: not own_gateway.streams(river), 6)
    for answer in ("leave-group", "0", "yes"):
        alice.command(answer)
    room = alice.join(river)
    river.write(river.owner, "Welcome back")
    room.message("Welcome back")
