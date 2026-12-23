import os
import re
import signal
import threading
import time

import pytest

from .fake_riverctl import new_person
from .stand_in import wait_for


def test_if_the_stream_stops_it_resumes_without_losses_or_repeats(room, river, shared_gateway):
    river.write(river.owner, "before")
    room.message("before")
    room.say("mine")
    room.settle()
    [stream] = shared_gateway.streams(river)
    os.kill(stream, signal.SIGKILL)
    river.write(river.owner, "meanwhile")
    room.message("meanwhile", 10)
    river.write(river.owner, "after")
    room.message("after")
    assert room.texts() == ["before", "mine", "meanwhile", "after"]


def test_an_edit_made_while_the_gateway_was_off_still_arrives(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    number = river.write(river.owner, "Dinner at 7")
    river.write(river.owner, "Fine")
    room.message("Fine")
    own_gateway.stop()
    river.do("edit", message_id=number, author=river.owner["key"], content="Dinner at 8")
    own_gateway.start()
    room.enter()
    room.message("Dinner at 8")
    room.settle()
    own_gateway.restart()
    room.enter()
    room.settle()
    assert room.texts() == ["Dinner at 8", "Fine"]
    assert list(room.edits_seen.values()) == ["Dinner at 8"]


def test_when_river_moves_its_rooms_to_a_new_address_messages_keep_coming(room, river):
    river.write(river.owner, "before")
    room.message("before")
    river.make_trouble(stream_ends={"status": 75, "stderr": "The room has moved"})
    assert wait_for(lambda: "stream_ends" not in river.trouble_path.read_text())
    river.write(river.owner, "after")
    room.message("after", 10)
    assert room.texts() == ["before", "after"]


def test_the_gateway_waits_for_freenet_if_it_is_not_running_yet(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    room.leave()
    own_gateway.stop()
    down = own_gateway.river / "down"
    down.touch()
    start = threading.Thread(target=own_gateway.start)
    start.start()
    assert wait_for(down.read_text, 10)
    down.unlink()
    start.join()
    room.enter()
    river.write(river.owner, "hello")
    room.message("hello")


def test_messages_are_kept_for_you_even_before_you_enter_the_room(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    room.leave()
    own_gateway.restart()
    room.while_away(river.owner, "hello")


def test_a_very_long_message_does_not_block_the_ones_after_it(room, river):
    river.write(river.owner, "long " * 20000)
    river.write(river.owner, "short")
    room.message("short")
    assert [len(text) for text in room.texts()] == [100000, 5]


def test_one_message_the_gateway_cannot_handle_does_not_block_the_ones_after_it(
        room, river, shared_gateway):
    river.write(river.owner, "Hi")
    river.write_garbage()
    river.write(river.carol, "Dinner at 7?")
    wait_for(lambda: "Dinner at 7?" in room.texts()
             or shared_gateway.streams_started(river) > 3, 20)
    assert room.texts() == ["Hi", "Dinner at 7?"]


def test_the_log_says_why_riverctl_stopped(room, river, shared_gateway):
    river.make_trouble(stream_ends={"status": 75, "stderr": "The room has moved"})
    assert wait_for(lambda: shared_gateway.streams_started(river) == 2, 10)
    log = shared_gateway.log.read_text()
    assert "The room has moved" in log
    assert re.search(r"\b75\b", log)


def test_reentering_a_room_keeps_messages_coming_with_one_riverctl(room, river, shared_gateway):
    for visit in ("first", "second", "third"):
        room.leave()
        room.enter()
        river.write(river.owner, visit)
        room.message(visit)
    assert room.texts() == ["first", "second", "third"]
    assert len(shared_gateway.streams(river)) == 1


def test_a_message_sent_just_as_the_gateway_connects_does_not_get_stuck(alice, river):
    river.make_trouble(stuck_at_start=True)
    room = alice.join(river)
    assert wait_for(lambda: "stuck_at_start" not in river.trouble_path.read_text())
    river.write(river.owner, "hello")
    room.message("hello", 6)


@pytest.fixture
def busy_moment(room, river):
    """The next change in River arrives, but the one after it gets stuck."""
    time.sleep(4)  # until the gateway has looked for what its new stream missed
    river.make_trouble(stuck_after_next=True)
    river.write(river.owner, "one")
    room.message("one")


def test_a_message_does_not_get_stuck_when_much_happens_at_once(busy_moment, room, river):
    river.write(river.carol, "two")
    room.message("two", 5)
    room.settle()
    assert room.texts() == ["one", "two"]


def test_an_edit_does_not_get_stuck_when_much_happens_at_once(busy_moment, room, river):
    river.do("edit", message_id=room.message("one")["id"], author=river.owner["key"],
             content="ONE")
    room.message("ONE", 5)


def test_a_new_member_does_not_get_stuck_when_much_happens_at_once(busy_moment, room, river):
    dave = new_person("dave")
    river.do("join", person=dave)
    assert wait_for(lambda: f"dave.{dave['id']}" in room.update().people, 5)


def test_messages_arrive_even_if_the_stream_goes_silent(room, river, shared_gateway):
    [stream] = shared_gateway.streams(river)
    os.kill(stream, signal.SIGSTOP)
    for text in ("one", "two"):
        river.write(river.owner, text)
        room.message(text, 13)
    assert room.texts() == ["one", "two"]


def test_your_message_is_sent_once_even_if_the_stream_stops_meanwhile(
        room, river, shared_gateway):
    river.make_trouble(send="very slow")
    before = len(room.client.inbox)
    room.post("<body>hello</body>")
    time.sleep(3)  # now the gateway also wants to look for missed messages
    os.kill(shared_gateway.streams(river)[0], signal.SIGKILL)
    assert wait_for(lambda: room.in_river("hello"))
    river.write(river.owner, "hi")
    room.message("hi", 10)
    assert room.texts() == ["hello", "hi"]
    assert not [e for e in room.client.inbox[before:] if e.get("type") == "error"]
