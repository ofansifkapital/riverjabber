import pytest

from .stand_in import known_bug, wait_for


def test_your_message_reaches_river_once_as_typed(room):
    text = "Tea & <cake> at 5 ✓\nSee you there"
    room.say(text)
    room.settle()
    assert len(room.in_river(text)) == 1
    assert room.texts() == [text]


@pytest.mark.parametrize("text", ["- milk", "--help", "-5"])
def test_a_message_starting_with_a_dash_is_sent_normally(room, text):
    room.say(text)


def test_a_file_you_send_arrives_in_river_as_a_link(room):
    link = "https://upload.localhost/cat.jpg"
    room.post(f"<body>{link}</body><x xmlns='jabber:x:oob'><url>{link}</url></x>")
    assert wait_for(lambda: room.in_river(link))


def test_messages_typed_quickly_arrive_in_order(room, river):
    river.make_trouble(send="slow")
    for text in ("one", "two", "three"):
        room.post(f"<body>{text}</body>")
    assert wait_for(lambda: all(room.in_river(t) for t in ("one", "two", "three")))
    sent = [m["content"] for m in river.state().messages.values()]
    assert sent[-3:] == ["one", "two", "three"]


def test_a_stuck_send_does_not_block_the_room_forever(room, river):
    river.make_trouble(send="hang")
    room.post("<body>stuck</body>")
    room.post("<body>next</body>")
    river.write(river.owner, "hello")
    assert wait_for(lambda: room.in_river("next"), 20)
    room.message("hello", 20)


def test_a_message_that_landed_although_the_send_failed_appears_as_yours(room, river):
    river.make_trouble(send="fail but land")
    room.post("<body>did it work?</body>")
    assert wait_for(lambda: room.in_river("did it work?"))
    room.settle()
    assert room.texts() == ["did it work?"]
    assert room.message("did it work?")["nick"] == room.nick


def test_you_get_an_error_if_river_loses_your_message(room, river):
    river.make_trouble(send="lose")
    before = len(room.client.inbox)
    room.post("<body>lost</body>")
    assert wait_for(lambda: [e for e in room.client.inbox[before:] if e.get("type") == "error"])


def test_a_sent_message_is_fine_if_river_cannot_be_asked_about_it(room, river):
    river.make_trouble(list="refuse")
    before = len(room.client.inbox)
    room.say("hello")
    room.settle()
    assert room.texts() == ["hello"]
    assert not [e for e in room.client.inbox[before:] if e.get("type") == "error"]
