import time

import pytest

from .stand_in import NS, wait_for


def test_someones_edit_changes_the_original_message(room, river):
    number = river.write(river.owner, "Dinner at 7")
    room.message("Dinner at 7")
    river.do("edit", message_id=number, author=river.owner["key"], content="Dinner at 8")
    room.message("Dinner at 8")
    assert room.texts() == ["Dinner at 8"]


def test_your_edit_changes_the_right_message(room):
    first = room.say("one")
    room.settle()
    room.say("two")
    room.settle()
    room.edit(first, "ONE")
    assert wait_for(lambda: room.in_river("ONE"))
    assert not room.in_river("one") and room.in_river("two")
    room.settle()
    assert room.texts() == ["ONE", "two"]
    assert list(room.edits_seen.values()) == ["ONE"]


def test_your_edit_changes_the_right_message_even_if_river_was_quicker(room, river):
    river.make_trouble(send="echo first")
    first = room.say("one")
    room.settle()
    river.make_trouble(send="echo first")
    room.say("two")
    room.settle()
    room.edit(first, "ONE")
    wait_for(lambda: room.in_river("ONE"), 1)
    assert room.in_river("ONE") and room.in_river("two") and not room.in_river("one")


def test_you_can_correct_a_message_that_is_still_being_sent(room, river):
    river.make_trouble(send="slow")
    number = room.post("<body>helo</body>")
    room.edit({"stanza": number}, "hello")
    assert wait_for(lambda: room.in_river("hello"))
    assert not room.in_river("helo")
    room.settle()
    assert list(room.edits_seen.values()) == ["hello"]
    river.make_trouble(edit="refuse")
    room.edit({"stanza": number}, "HELLO")
    assert wait_for(lambda: len(room.update().edits_seen) == 2)
    assert room.texts() == ["hello"]


def test_your_quick_edits_do_not_come_back(room):
    message = room.say("zero")
    for text in ("one", "two", "three "):
        room.edit(message, text)
    assert wait_for(lambda: room.in_river("three"))
    room.settle()
    assert list(room.edits_seen.values()) == ["one", "two", "three "]


def test_quick_edits_do_not_come_back_when_the_gateway_looks_for_missed_ones(room, river):
    message = room.say("zero")
    room.settle()
    river.make_trouble(late_echo=4)  # the gateway looks after 2 seconds
    for text in ("one", "two", "three"):
        room.edit(message, text)
    assert wait_for(lambda: room.in_river("three"))
    time.sleep(4)
    room.settle()
    assert list(room.edits_seen.values()) == ["one", "two", "three"]


@pytest.mark.parametrize("why", ["refused", "gone"])
def test_an_edit_river_refuses_is_not_shown_as_done(room, river, why):
    message = room.say("zero")
    room.edit(message, "one")
    assert wait_for(lambda: room.in_river("one"))
    room.settle()
    if why == "refused":
        river.make_trouble(edit="refuse")
    else:  # riverctl reports success, but nothing changes
        river.do("prune", message_id=room.message("one")["id"])
    before = len(room.client.inbox)
    room.edit(message, "ONE")
    assert wait_for(lambda: [e for e in room.client.inbox[before:] if e.get("type") == "error"])
    room.settle()
    assert room.texts() == ["one"]


def test_the_last_edit_wins_even_if_the_check_of_the_one_before_failed(room, river):
    message = room.say("zero")
    room.settle()
    river.make_trouble(list="refuse")
    room.edit(message, "one")
    room.edit(message, "two")
    assert wait_for(lambda: room.in_river("two"))
    room.settle()
    assert room.texts() == ["two"]


def test_your_edit_wins_over_an_earlier_one_from_another_river_client(room, river):
    message = room.say("zero")
    room.settle()
    river.do("edit", message_id=message["id"], author=room.me["key"], content="from the web")
    room.edit(message, "from here")
    assert wait_for(lambda: room.in_river("from here"))
    room.settle()
    assert room.texts() == ["from here"]


def test_someone_can_remove_a_quote_they_typed(room, river):
    number = river.write(river.owner, "> wrong\n\nI agree")
    room.message("> wrong\n\nI agree")
    river.do("edit", message_id=number, author=river.owner["key"], content="I agree")
    room.message("I agree")


def test_an_edit_to_nothing_changes_nothing(room, river):
    message_id = river.write(river.owner, "hello")
    room.message("hello")
    river.do("edit", message_id=message_id, author=river.owner["key"], content="")
    room.settle()
    time.sleep(3)  # the gateway looks after 2 seconds
    assert not room.edits_seen
    assert room.texts() == ["hello"]


def correct_like_profanity(room, last, text):
    """Name the last correction, though the standard wants the original."""
    number = f"{text}-{last}"
    room.client.send(
        "message", room.address,
        f"<origin-id xmlns='{NS['sid']}' id='{number}'/><body>{text}</body>"
        f"<replace xmlns='{NS['correct']}' id='{last}'/>", type="groupchat", id=number)
    return number


def test_a_correction_can_name_the_correction_before_it(room, river):
    first = room.say("one")
    last = first["stanza"]
    for text in ("two", "three", "four"):
        last = correct_like_profanity(room, last, text)
        assert wait_for(lambda: room.in_river(text))
    room.settle()
    assert room.texts() == ["four"]
    assert list(room.edits_seen.values()) == ["two", "three", "four"]
    river.make_trouble(edit="refuse")
    correct_like_profanity(room, last, "five")
    assert wait_for(lambda: list(room.update().edits_seen.values())[3:] == ["four"])
    river.do("delete", message_id=first["id"], author=room.me["key"])
    assert wait_for(lambda: not room.texts())


@pytest.mark.parametrize("trouble", ["edit", "list"])  # refused, or done but not confirmed
def test_after_a_correction_that_failed_the_next_one_works(room, river, trouble):
    last = correct_like_profanity(room, room.say("one")["stanza"], "two")
    assert wait_for(lambda: room.in_river("two"))
    room.settle()
    river.make_trouble(**{trouble: "refuse"})
    last = correct_like_profanity(room, last, "three")
    assert wait_for(lambda: list(room.update().edits_seen.values())[1:])  # it is undone
    for text in ("four", "five"):
        last = correct_like_profanity(room, last, text)
        assert wait_for(lambda: room.in_river(text))
    assert wait_for(lambda: room.texts() == ["five"])


def test_a_correction_can_name_one_from_before_a_restart(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    last = correct_like_profanity(room, room.say("one")["stanza"], "two")
    assert wait_for(lambda: room.in_river("two"))
    room.settle()
    own_gateway.stop()
    own_gateway.start()
    room.enter()
    for text in ("three", "four"):
        last = correct_like_profanity(room, last, text)
        assert wait_for(lambda: room.in_river(text))
    assert wait_for(lambda: room.texts() == ["four"])
