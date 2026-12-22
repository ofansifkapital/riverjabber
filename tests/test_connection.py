import os
import signal

from .stand_in import known_bug, wait_for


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


def test_when_river_moves_its_rooms_to_a_new_address_messages_keep_coming(room, river):
    river.write(river.owner, "before")
    room.message("before")
    river.make_trouble(stream_ends={"status": 75, "stderr": "The room has moved"})
    assert wait_for(lambda: "stream_ends" not in river.trouble_path.read_text())
    river.write(river.owner, "after")
    room.message("after", 10)
    assert room.texts() == ["before", "after"]


@known_bug
def test_the_old_riverctl_is_stopped_before_a_new_one_starts(room, river, shared_gateway):
    river.do("garbage", text='{"type": "mess')
    assert wait_for(lambda: shared_gateway.streams_started(river) == 2, 10)
    assert len(shared_gateway.streams(river)) == 1


@known_bug
def test_one_message_the_gateway_cannot_handle_does_not_block_the_ones_after_it(
        room, river, shared_gateway):
    river.write(river.owner, "Hi")
    river.do("garbage", text='{"type": "mess')
    river.write(river.carol, "Dinner at 7?")
    wait_for(lambda: "Dinner at 7?" in room.texts()
             or shared_gateway.streams_started(river) > 3, 20)
    assert room.texts() == ["Hi", "Dinner at 7?"]


@known_bug
def test_the_log_says_why_riverctl_stopped(room, river, shared_gateway):
    river.make_trouble(stream_ends={"status": 75, "stderr": "The room has moved"})
    assert wait_for(lambda: shared_gateway.streams_started(river) == 2, 10)
    log = shared_gateway.log.read_text()
    assert "The room has moved" in log
    assert "75" in log.partition("The room has moved")[0][-300:] + \
        log.partition("The room has moved")[2][:300]


def test_reentering_a_room_keeps_messages_coming_with_one_riverctl(room, river, shared_gateway):
    for visit in ("first", "second", "third"):
        room.leave()
        room.enter()
        river.write(river.owner, visit)
        room.message(visit)
    assert room.texts() == ["first", "second", "third"]
    assert len(shared_gateway.streams(river)) == 1


@known_bug
def test_a_message_sent_just_as_the_gateway_connects_does_not_get_stuck(alice, river):
    river.make_trouble(stuck_at_start=True)
    room = alice.join(river)
    assert wait_for(lambda: "stuck_at_start" not in river.trouble_path.read_text())
    river.write(river.owner, "hello")
    room.message("hello", 6)
