import time
from datetime import UTC, datetime, timedelta

import pytest

from .fake_riverctl import new_person, now
from .stand_in import NS, wait_for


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
    assert wait_for(lambda: set(room.update().deletions_seen) == {number, *room.edits_seen})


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
    time.sleep(0.01)  # River orders by the millisecond
    oops = river.write(river.owner, "oops")
    river.write(dave, "from dave")
    room.message("from dave")
    time.sleep(3)  # the gateway looks after 2 seconds
    own_gateway.stop()
    joined = [i for i, m in river.state().messages.items() if m["content"] == "joined the room"]
    for message_id in (*joined, old):
        river.do("prune", message_id=message_id)
    river.do("delete", message_id=oops, author=river.owner["key"])
    river.ban(dave)
    river.write(river.owner, "newest")
    own_gateway.start()
    room.enter()
    assert wait_for(lambda: "oops" not in room.texts(), 6)
    time.sleep(1)
    assert room.texts() == ["too old", "stays", "from dave", "newest"]


def test_a_new_client_does_not_see_a_deleted_message(room, river):
    number = river.write(river.owner, "oops")
    room.message("oops")
    river.do("delete", message_id=number, author=river.owner["key"])
    assert wait_for(lambda: room.texts() == [])
    room.messages, room.archive_read_up_to = [], None
    room.enter()
    room.settle()
    assert room.texts() == []


def restart_after(own_gateway, change):
    own_gateway.stop()
    change()
    own_gateway.start()


def test_a_missed_deletion_of_the_newest_message_waits_for_a_newer_one(own_gateway):
    river = own_gateway.new_river_room()
    river.carol = new_person("carol")
    river.do("join", person=river.carol)
    room = own_gateway.client("alice").join(river)
    river.write(river.owner, "older")
    time.sleep(0.01)  # River orders by the millisecond
    oops = river.write(river.owner, "oops")
    room.message("oops")
    restart_after(own_gateway, lambda: river.do(
        "delete", message_id=oops, author=river.owner["key"]))
    room.enter()
    time.sleep(4)
    # River's answer could also be older than the message.
    assert room.texts() == ["older", "oops"]
    river.write(river.carol, "newer")
    assert wait_for(lambda: room.texts() == ["older", "newer"], 6)


def test_someone_banned_who_comes_back_keeps_their_old_messages(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    dave = new_person("dave")
    river.join(dave)
    river.write(river.owner, "older")
    river.write(dave, "from dave")
    room.message("from dave")
    time.sleep(3)  # the gateway looks after 2 seconds

    def ban_and_return():
        river.ban(dave)
        river.join(dave)
        river.write(dave, "I am back")
    restart_after(own_gateway, ban_and_return)
    room.enter()
    room.message("I am back")
    time.sleep(4)
    assert room.texts() == ["older", "from dave", "I am back"]


def test_a_newcomer_keeps_messages_that_river_drops_early(room, river):
    """In an open room River keeps only the last two of someone without an invitation."""
    river.write(river.owner, "older")
    newcomer = new_person("newcomer")
    river.do("join", person=newcomer)
    first = river.write(newcomer, "first")
    room.message("first")
    time.sleep(3)
    river.write(newcomer, "second")
    river.write(newcomer, "third")
    river.do("prune", message_id=first)
    room.message("third")
    time.sleep(4)
    assert room.texts() == ["older", "first", "second", "third"]


def test_of_two_messages_at_the_same_moment_neither_is_hidden(room, river):
    dave = new_person("dave")
    river.do("join", person=dave)
    moment = now()
    river.write(dave, "one", timestamp=moment)
    second = river.write(dave, "two", timestamp=moment)
    room.message("two")
    time.sleep(3)
    river.do("prune", message_id=second)
    river.write(river.carol, "three")
    room.message("three")
    time.sleep(4)
    assert room.texts() == ["one", "two", "three"]


@pytest.mark.parametrize("same_version", [False, True])
def test_long_messages_stay_when_the_owner_lowers_the_limit(room, river, same_version):
    """If the owner uses two devices, two different settings can have one version."""
    river.write(river.owner, "older")
    river.write(river.owner, "long " * 50)
    room.message("long " * 50)
    time.sleep(3)
    river.do("resize", max_message_size=200, same_version=same_version)
    river.write(river.owner, "newer")
    room.message("newer")
    time.sleep(4)
    assert room.texts() == ["older", "long " * 50, "newer"]


def test_a_long_message_whose_key_came_late_stays_when_the_limit_is_lowered(room, river):
    river.write(river.owner, "older")
    time.sleep(0.01)
    number = river.write(river.owner, "long " * 100, locked=True)
    room.message("<encrypted>")
    river.do("lock", message_id=number, locked=False)
    room.message("long " * 100)
    time.sleep(3)
    river.do("resize", max_message_size=400)
    river.write(river.owner, "newer")
    room.message("newer")
    time.sleep(4)
    assert room.texts() == ["older", "long " * 100, "newer"]


def test_after_a_new_limit_missed_deletions_of_newer_messages_are_found(room, river):
    river.write(river.owner, "older")
    time.sleep(0.01)
    old = river.write(river.owner, "long " * 50)
    room.message("long " * 50)
    river.do("resize", max_message_size=200)
    river.write(river.owner, "one")
    room.message("one")
    time.sleep(4)
    number = river.write(river.owner, "oops")
    room.message("oops")
    time.sleep(3)
    river.do("prune", message_id=number)
    river.write(river.owner, "two")
    assert wait_for(lambda: room.texts() == ["older", "long " * 50, "one", "two"], 6)
    assert room.deletions_seen == [number] != [old]


def test_a_missed_deletion_of_a_long_message_is_found_and_told_once(room, river):
    """River's usual limit is 1000 bytes."""
    river.write(river.owner, "older")
    time.sleep(0.01)
    number = river.write(river.owner, "x" * 990)
    room.message("x" * 990)
    time.sleep(3)
    river.do("prune", message_id=number)
    river.write(river.owner, "one")
    assert wait_for(lambda: room.texts() == ["older", "one"], 6)
    time.sleep(12)  # another look comes after 10 seconds
    assert room.update().deletions_seen == [number]


@pytest.mark.parametrize("ahead", [0, 6, 10**9])
def test_an_older_copy_of_the_room_hides_nothing(room, river, ahead):
    """riverctl or Freenet can answer with one, and nothing can bring a message back."""
    river.write(river.owner, "one")
    time.sleep(0.01)
    claimed = datetime.now(UTC) + timedelta(seconds=ahead)  # a clock can be wrong
    river.write(river.carol, "from carol", timestamp=claimed.isoformat())
    time.sleep(0.01)
    then = len(river.changes())
    for text in ("two", "three"):
        river.write(river.owner, text)
        time.sleep(0.01)
    room.message("three")
    time.sleep(7)
    river.make_trouble(list=then)
    assert wait_for(lambda: "list" not in river.trouble_path.read_text(), 14)
    time.sleep(3)
    assert room.texts() == ["one", "from carol", "two", "three"]


def test_an_older_copy_hides_nothing_if_messages_crossed(room, river):
    """What someone writes during a send reaches us after it, but is older in River."""
    room.say("first")
    time.sleep(16)  # longer than a send may take
    river.make_trouble(send="slow")
    before = len(river.changes())
    room.post("<body>mine</body>")
    time.sleep(0.25)
    river.write(river.carol, "from carol")
    room.message("mine")
    room.message("from carol")
    assert [c["with"]["content"] for c in river.changes(before)] == ["from carol", "mine"]
    time.sleep(3)
    river.make_trouble(list=before + 1)
    assert wait_for(lambda: "list" not in river.trouble_path.read_text(), 14)
    time.sleep(2)
    assert room.texts() == ["first", "mine", "from carol"]


def test_an_older_copy_hides_nothing_if_an_old_message_came_late(room, river):
    river.write(river.owner, "one")
    time.sleep(0.05)
    early = datetime.now(UTC).isoformat()
    time.sleep(0.05)
    two = river.write(river.owner, "two")
    room.message("two")
    river.write(river.carol, "late", timestamp=early)
    room.message("late")
    river.do("prune", message_id=two)  # a copy that has "late" but not yet "two"
    time.sleep(13)
    assert room.texts() == ["one", "two", "late"]


def test_someone_banned_who_returns_with_a_slow_clock_keeps_old_messages(room, river):
    river.write(river.carol, "before the ban")
    room.message("before the ban")
    time.sleep(3)
    river.ban(river.carol)
    river.do("join", person=river.carol)
    slow = datetime.now(UTC) - timedelta(seconds=20)
    river.write(river.carol, "I am back", timestamp=slow.isoformat())
    river.write(river.owner, "newer")
    room.message("newer")
    time.sleep(4)
    assert "before the ban" in room.texts()


def test_a_message_stays_if_its_author_once_had_a_fast_clock(room, river):
    """River drops the one with the earliest claimed time, even if another came before."""
    ahead = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    dave = new_person("dave")
    river.do("join", person=dave)
    river.write(dave, "ahead", timestamp=ahead)
    room.message("ahead")
    second = river.write(dave, "second")
    room.message("second")
    time.sleep(3)
    river.write(dave, "third")
    river.do("prune", message_id=second)
    room.message("third")
    time.sleep(4)
    assert room.texts() == ["ahead", "second", "third"]


def test_someone_who_enters_while_a_deletion_is_being_found_sees_it(room, river):
    river.write(river.owner, "older")
    time.sleep(0.01)
    oops = river.write(river.owner, "oops")
    room.message("oops")
    time.sleep(3)
    room.leave()
    river.make_trouble(**{"debug config": "very slow"})
    river.do("prune", message_id=oops)
    river.write(river.owner, "newer")
    assert wait_for(lambda: "debug config" not in river.trouble_path.read_text(), 14)
    room.enter()
    assert "oops" in room.texts()
    assert wait_for(lambda: room.texts() == ["older", "newer"], 8)


def test_your_message_is_not_hidden_if_nobody_knows_whether_river_has_it(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    room.say("first")
    time.sleep(16)  # longer than a send may take
    river.make_trouble(send="lose", list="refuse")
    room.post("<body>lost</body>")
    room.message("lost")
    river.write(river.owner, "newer")
    time.sleep(4)
    assert room.texts() == ["first", "lost", "newer"]
    restart_after(own_gateway, lambda: None)
    room.enter()
    time.sleep(4)
    assert room.texts() == ["first", "lost", "newer"]


def test_a_deletion_is_found_once_river_turned_out_to_have_your_message(room, river):
    room.say("first")
    time.sleep(16)  # longer than a send may take
    river.make_trouble(list="refuse")
    room.say("oops")
    number = river.message_ids()[-1]
    time.sleep(4)  # the gateway looks after 2 seconds
    river.do("prune", message_id=number)
    river.write(river.owner, "newer")
    assert wait_for(lambda: room.texts() == ["first", "newer"], 6)


def test_your_message_with_the_time_of_a_slow_send_is_not_hidden(room, river):
    """What you send gets the time when sending was done, later than River's."""
    river.make_trouble(send="slow")
    room.say("one")
    number = river.message_ids()[-1]
    time.sleep(3)
    river.write({"key": room.me["key"]}, "two", timestamp=river.time_of(number))
    river.do("prune", message_id=number)
    river.write(river.owner, "newer")
    room.message("newer")
    time.sleep(4)
    assert "one" in room.texts()


def test_someone_without_a_nickname_in_river_does_not_come_and_go(room, river):
    """riverctl's list of members leaves them out."""
    quiet = {**new_person(""), "nickname": None}
    river.do("join", person=quiet)
    river.write(quiet, "boo")
    room.message("boo")
    time.sleep(4)
    before = len(room.client.inbox)
    time.sleep(11)  # another look comes after 10 seconds
    assert not [e for e in room.client.inbox[before:]
                if e.tag.endswith("}presence") and quiet["id"] in e.get("from", "")]


def deletions_sent(river):
    return [c for c in river.changes() if c["do"] == "delete"]


def test_deleting_someone_elses_message_sends_nothing_to_river(room, river):
    """Even a deletion that River ignores takes the place of a message."""
    river.write(river.owner, "stays")
    assert room.moderate(room.message("stays")).get("type") == "error"
    assert not deletions_sent(river)


def test_deleting_all_versions_at_once_sends_one_deletion(room, river):
    message = room.say("one")
    for text in ("two", "three"):
        room.edit(message, text)
        assert wait_for(lambda: room.in_river(text))
    assert wait_for(lambda: len(room.update().edits_seen) == 2)
    before = len(room.client.inbox)
    room.delete(message)
    for edit in room.edits_seen:
        room.delete({"id": edit})
    assert wait_for(
        lambda: set(room.update().deletions_seen) >= {message["id"], *room.edits_seen})
    room.settle()
    assert len(deletions_sent(river)) == 1 and not errors(room, before)


@pytest.mark.parametrize("how", ["moderate", "delete"])
def test_a_message_river_no_longer_has_cannot_be_deleted(room, river, how):
    """jabber.el marks it as deleted in its own history if we report success."""
    number = river.write(river.owner, "too old")
    message = room.message("too old")
    river.do("prune", message_id=number)
    before = len(room.client.inbox)
    getattr(room, how)(message)
    assert wait_for(lambda: errors(room, before))
    assert room.texts() == ["too old"]


def test_deleting_only_the_original_deletes_its_edits_too(room):
    message = room.say("oops")
    room.edit(message, "ooops")
    assert wait_for(lambda: room.in_river("ooops") and room.update().edits_seen)
    room.delete(message)
    assert wait_for(lambda: set(room.edits_seen) <= set(room.update().deletions_seen))


def test_a_message_edited_at_once_can_be_deleted(room, river):
    """Then the edit is named after the client's id for the message, not River's."""
    river.make_trouble(send="slow")
    number = room.post("<body>oops</body>")
    room.post(f"<body>ooops</body><replace xmlns='{NS['correct']}' id='{number}'/>")
    assert wait_for(lambda: room.in_river("ooops") and room.update().edits_seen)
    before = len(room.client.inbox)
    [edit] = room.edits_seen
    room.delete({"id": edit})
    assert wait_for(lambda: edit in room.update().deletions_seen)
    assert not room.in_river("ooops") and not errors(room, before)
