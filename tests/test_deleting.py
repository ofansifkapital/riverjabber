import time

import pytest

from .fake_riverctl import new_person
from .stand_in import wait_for


def errors(room, before):
    return [e for e in room.client.inbox[before:] if e.get("type") == "error"]


def test_someones_deletion_removes_the_message(room, river):
    number = river.write(river.owner, "oops")
    room.message("oops")
    river.do("delete", message_id=number, author=river.owner["key"])
    assert wait_for(lambda: room.texts() == [])


def test_a_deletion_also_names_the_edits(room, river):
    """Gajim shows a message until all its versions are deleted."""
    number = river.write(river.owner, "oops")
    room.message("oops")
    river.do("edit", message_id=number, author=river.owner["key"], content="ooops")
    room.message("ooops")
    river.do("delete", message_id=number, author=river.owner["key"])
    assert wait_for(lambda: room.texts() == [])
    assert set(room.deletions_seen) == {number, *room.edits_seen}


def test_you_can_delete_all_versions_of_your_message_as_gajim_does(room):
    message = room.say("oops")
    room.edit(message, "ooops")
    assert wait_for(lambda: room.in_river("ooops") and room.update().edits_seen)
    before = len(room.client.inbox)
    [edit] = room.edits_seen
    room.delete(message)
    room.delete({"id": edit})
    assert wait_for(lambda: set(room.update().deletions_seen) >= {message["id"], edit})
    room.settle()
    assert not room.in_river("ooops") and not errors(room, before)


def test_an_edit_does_not_bring_back_a_deleted_message(room):
    message = room.say("oops")
    room.settle()
    room.delete(message)
    assert wait_for(lambda: room.texts() == [])
    before = len(room.client.inbox)
    room.edit(message, "ooops")
    assert wait_for(lambda: errors(room, before))
    room.settle()
    assert not room.edits_seen


@pytest.mark.parametrize("how", ["moderate", "delete"])
def test_your_deletion_removes_it_in_river_and_here(room, river, how):
    message = room.say("oops")
    room.say("fine")
    room.settle()
    getattr(room, how)(message)
    assert wait_for(lambda: not room.in_river("oops"))
    assert wait_for(lambda: room.texts() == ["fine"])
    assert room.in_river("fine")


def test_a_deletion_from_your_other_river_client_removes_the_message(room, river):
    message = room.say("oops")
    room.settle()
    river.do("delete", message_id=message["id"], author=room.me["key"])
    assert wait_for(lambda: room.texts() == [])


@pytest.mark.parametrize("how", ["moderate", "delete"])
@pytest.mark.parametrize("why", ["refused", "not yours"])
def test_a_deletion_river_does_not_do_gives_an_error(room, river, how, why):
    if why == "refused":
        message = room.say("stays")
        river.make_trouble(delete="refuse")
    else:  # riverctl reports success, but nothing changes
        river.write(river.owner, "stays")
        message = room.message("stays")
    before = len(room.client.inbox)
    getattr(room, how)(message)
    assert wait_for(lambda: errors(room, before))
    room.settle()
    assert room.in_river("stays") and room.texts() == ["stays"]


def test_a_deletion_the_stream_missed_is_found(room, river):
    number = river.write(river.owner, "oops")
    room.message("oops")
    time.sleep(3)  # the gateway looks after 2 seconds
    river.make_trouble(stuck_after_next=True)
    river.write(river.owner, "one")
    river.do("delete", message_id=number, author=river.owner["key"])
    assert wait_for(lambda: room.texts() == ["one"], 6)


def test_a_deletion_while_the_gateway_was_off_is_found_but_nothing_else_is_hidden(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    dave = new_person("dave")
    river.join(dave)
    old = river.write(river.owner, "too old")
    river.write(river.owner, "stays")
    oops = river.write(river.owner, "oops")
    river.write(dave, "from dave")
    room.message("from dave")
    time.sleep(3)  # the gateway looks after 2 seconds
    own_gateway.process.terminate()
    own_gateway.process.wait(5)
    joined = [i for i, m in river.state().messages.items() if m["content"] == "joined the room"]
    for message_id in (*joined, old):
        river.do("prune", message_id=message_id)
    river.do("delete", message_id=oops, author=river.owner["key"])
    river.ban(dave)
    own_gateway.restart()
    room.enter()
    assert wait_for(lambda: "oops" not in room.texts(), 6)
    time.sleep(1)
    assert room.texts() == ["too old", "stays", "from dave"]


def test_a_new_client_does_not_see_a_deleted_message(room, river):
    number = river.write(river.owner, "oops")
    room.message("oops")
    river.do("delete", message_id=number, author=river.owner["key"])
    assert wait_for(lambda: room.texts() == [])
    room.messages, room.archive_read_up_to = [], None
    room.enter()
    room.settle()
    assert room.texts() == []
