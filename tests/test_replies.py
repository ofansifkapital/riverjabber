import time

from .stand_in import wait_for


def quoted(message, answer):
    """A reply, as clients show it that do not know replies."""
    quote = "".join(f"> {line}\n" for line in message["text"].split("\n"))
    return f"> {message['nick']}:\n{quote}{answer}"


def errors(room, before):
    return [e for e in room.client.inbox[before:] if e.get("type") == "error"]


def test_someones_reply_is_linked_to_the_original_and_quotes_it(room, river):
    number = river.write(river.owner, "Tea or coffee?\nOr water?")
    original = room.message("Tea or coffee?\nOr water?")
    river.write(river.carol, "Tea", reply_to=number)
    reply = room.message(quoted(original, "Tea"))
    assert reply["reply_to"] == original["id"]


def test_someones_reply_to_you_is_linked_too(room, river):
    mine = room.say("Tea or coffee?")
    river.write(river.carol, "Tea", reply_to=mine["id"])
    assert room.message(quoted(mine, "Tea"))["reply_to"] == mine["id"]


def test_a_reply_quotes_only_the_start_of_a_long_message(room, river):
    number = river.write(river.owner, "long " * 100)
    original = room.message("long " * 100)
    river.write(river.carol, "Tea", reply_to=number)
    room.message(quoted({**original, "text": "long " * 10 + "..."}, "Tea"))


def test_a_reply_to_a_reply_quotes_only_the_answer(room, river):
    first = river.write(river.owner, "Tea or coffee?")
    second = river.write(river.carol, "Tea", reply_to=first)
    answer = room.message(quoted(room.message("Tea or coffee?"), "Tea"))
    river.write(river.owner, "Fine", reply_to=second)
    room.message(quoted({**answer, "text": "Tea"}, "Fine"))


def test_your_reply_arrives_in_river_as_a_reply(room, river):
    number = river.write(river.owner, "Tea or coffee?")
    room.reply(room.message("Tea or coffee?"), "Tea")
    assert wait_for(lambda: room.in_river("Tea"))
    assert room.in_river("Tea")[0]["reply_to"] == number
    room.settle()
    assert len([t for t in room.texts() if t.endswith("Tea")]) == 1


def test_your_reply_to_a_message_river_dropped_is_sent_with_its_quote(room, river):
    number = river.write(river.owner, "Tea or coffee?")
    original = room.message("Tea or coffee?")
    river.do("prune", message_id=number)
    room.reply(original, "Tea")
    assert wait_for(lambda: room.in_river(quoted(original, "Tea")))
    room.settle()
    assert room.texts() == ["Tea or coffee?", quoted(original, "Tea")]


def test_a_reply_river_refuses_gives_an_error(room, river):
    river.write(river.owner, "Tea or coffee?")
    original = room.message("Tea or coffee?")
    river.make_trouble(reply="refuse")
    before = len(room.client.inbox)
    room.reply(original, "Tea")
    assert wait_for(lambda: errors(room, before))
    assert not room.in_river("Tea")


def test_a_refused_edit_of_your_reply_brings_back_the_reply_with_its_quote(room, river):
    river.write(river.owner, "Tea or coffee?")
    original = room.message("Tea or coffee?")
    room.reply(original, "Tea")
    reply = room.message(quoted(original, "Tea"))
    river.make_trouble(edit="refuse")
    room.edit(reply, "Coffee")
    assert wait_for(lambda: quoted(original, "Tea") in room.texts())


def test_an_edited_reply_is_shown_once_and_keeps_its_quote(room, river):
    number = river.write(river.owner, "Tea or coffee?")
    original = room.message("Tea or coffee?")
    answer = river.write(river.carol, "Te", reply_to=number)
    room.message(quoted(original, "Te"))
    river.do("edit", message_id=answer, author=river.carol["key"], content="Tea")
    room.message(quoted(original, "Tea"))
    time.sleep(3)  # the gateway looks after 2 seconds
    room.settle()
    assert list(room.edits_seen.values()) == [quoted(original, "Tea")]


def test_an_edited_reply_keeps_its_quote_when_the_original_is_gone(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    question = river.write(river.owner, "Tea or coffee?")
    answer = river.write(river.owner, "Te", reply_to=question)
    river.do("edit", message_id=answer, author=river.owner["key"], content="Tea")
    expected = quoted(room.message("Tea or coffee?"), "Tea")
    room.message(expected)
    river.do("prune", message_id=question)
    own_gateway.restart()
    room.enter()
    room.settle()
    assert room.texts()[1:] == [expected]
