import json

import pytest

from .fake_riverctl import new_person
from .stand_in import ADDRESS, NS, ClientRoom, wait_for


def shown(person):
    return f"{person['nickname']}.{person['id']}"


def test_others_appear_with_their_member_id(room, river):
    river.write(river.owner, "hello")
    assert room.message("hello")["nick"] == shown(river.owner)
    assert shown(river.owner) in room.people


def test_you_appear_with_your_member_id(room):
    assert room.nick == shown(room.me)


def test_two_people_with_one_nickname_stay_separate(room, river):
    other = new_person("bob")
    river.join(other)
    river.write(river.owner, "I am bob")
    river.write(other, "So am I")
    first, second = room.message("I am bob"), room.message("So am I")
    assert (first["nick"], second["nick"]) == (shown(river.owner), shown(other))
    assert first["person"] != second["person"]


def test_two_people_with_the_same_short_id_stay_separate(room, river):
    forger = new_person("bob", member_id=river.owner["id"])
    river.join(forger)
    river.write(river.owner, "I am bob")
    river.write(forger, "So am I")
    assert room.message("I am bob")["person"] != room.message("So am I")["person"]


def test_someone_with_your_short_id_is_not_you(room, river):
    forger = new_person("alice", member_id=room.me["id"])
    river.join(forger)
    river.write(forger, "I am alice")
    mine, theirs = room.say("No, I am"), room.message("I am alice")
    assert mine["person"] != theirs["person"]
    river.do("drop", key=forger["key"])
    river.write(forger, "Still alice")  # River no longer gives their key
    assert room.message("Still alice")["person"] != mine["person"]


@pytest.mark.parametrize("bad", ["\x01", "\ufffe"])
def test_characters_that_xmpp_forbids_do_not_stop_the_gateway(own_gateway, bad):
    river = own_gateway.new_river_room(name=f"Ca{bad}ts", owner=f"b{bad}ob")
    alice = own_gateway.client("alice")
    room = alice.join(river)
    number = river.write(river.owner, f"he{bad}llo")
    river.do("react", message_id=number, author=river.owner["key"], emoji=f"{bad}👍")
    river.write(river.owner, "bye", reply_to=number)
    room.settle()
    alice.ask(room.address, f"<query xmlns='{NS['disco']}'/>")
    room.enter()
    assert f"bob.{river.owner['id']}" in room.people
    assert room.texts()[0] == "hello"


def test_after_a_nickname_change_messages_still_belong_to_the_same_person(room, river):
    number = river.write(river.owner, "one")
    first = room.message("one")
    river.do("rename", key=river.owner["key"], nickname="robert")
    river.write(river.owner, "two")
    second = room.message("two")
    assert second["nick"] == f"robert.{river.owner['id']}"
    assert first["person"] == second["person"]
    river.do("edit", message_id=number, author=river.owner["key"], content="ONE")
    room.message("ONE")
    assert room.texts() == ["ONE", "two"]


def test_entering_a_room_shows_everyone_river_currently_lists_as_a_member(alice, river):
    silent = new_person("dave")
    river.do("join", person=silent)
    room = alice.join(river)
    everyone = {shown(river.owner), shown(river.carol), shown(silent)}
    assert wait_for(lambda: everyone <= set(room.update().people), 1)


def test_the_list_of_people_follows_joins_leaves_and_renames(room, river):
    dave = new_person("dave")
    river.write(river.carol, "bye")
    room.message("bye")
    river.join(dave)
    river.do("drop", key=river.carol["key"])
    river.do("rename", key=river.owner["key"], nickname="robert")
    everyone = {room.nick, shown(dave), f"robert.{river.owner['id']}"}
    assert wait_for(lambda: set(room.update().people) == everyone, 1), room.people


def test_only_the_rooms_owner_is_shown_as_owner(room, river):
    river.write(river.owner, "hello")
    room.message("hello")
    owners = {nick for nick, item in room.people.items() if item["affiliation"] == "owner"}
    assert owners == {shown(river.owner)}


def test_you_are_shown_as_owner_of_your_own_room(own_gateway):
    river = own_gateway.new_river_room()
    mine = own_gateway.home / ".local/share/riverjabber/alice@localhost/rooms.json"
    mine.parent.mkdir(parents=True)
    mine.write_text(json.dumps({"rooms": {river.key: river.owner}}))
    room = ClientRoom(own_gateway.client("alice"), river)
    room.enter()
    assert room.nick == shown(river.owner)
    assert room.people[room.nick]["affiliation"] == "owner"


def test_a_new_nickname_of_yours_shows_in_the_room(room, river):
    me = room.me
    river.do("rename", key=me["key"], nickname="alicia")
    new_name = f"alicia.{me['id']}"
    assert wait_for(lambda: room.update().nick == new_name)
    assert shown(me) not in room.people
    room.enter()
    assert room.nick == new_name
    room.say("Still me")
    assert room.texts() == ["Still me"]


def test_going_away_gives_no_error_in_a_room(room):
    room.client.send("presence", f"{room.address}/{room.nick}", "<show>away</show>")
    room.settle()
    errors = [e for e in room.client.inbox if e.get("type") == "error"]
    assert not [e for e in errors if e.get("from", "").startswith(room.address)]


def test_someone_river_dropped_for_being_quiet_returns_when_they_write(room, river):
    river.write(river.carol, "one")
    first = room.message("one")
    river.do("drop", key=river.carol["key"])
    assert wait_for(lambda: shown(river.carol) not in room.update().people)
    river.do("join", person=river.carol)
    river.write(river.carol, "two")
    assert room.message("two")["person"] == first["person"]
    assert shown(river.carol) in room.people


def test_the_list_of_people_is_right_after_the_gateway_was_off(own_gateway):
    river = own_gateway.new_river_room()
    carol, dave = new_person("carol"), new_person("dave")
    river.join(carol)
    alice = own_gateway.client("alice")
    room = alice.join(river)
    assert wait_for(lambda: shown(carol) in room.update().people)
    own_gateway.stop()
    river.do("drop", key=carol["key"])
    river.do("join", person=dave)
    river.do("rename", key=river.owner["key"], nickname="robert")
    own_gateway.start()
    room.enter()
    everyone = {room.nick, shown(dave), f"robert.{river.owner['id']}"}
    assert wait_for(lambda: set(room.update().people) == everyone), room.people


def test_a_message_from_someone_who_has_left_does_not_list_them_again(own_gateway):
    river = own_gateway.new_river_room()
    carol = new_person("carol")
    river.join(carol)
    river.write(carol, "bye")
    river.do("drop", key=carol["key"])
    room = own_gateway.client("alice").join(river)
    room.message("bye")
    room.settle()
    room.enter()
    assert set(room.people) == {room.nick, shown(river.owner)}


def test_entering_a_room_does_not_claim_that_others_see_your_address(room):
    assert "110" in room.notices
    assert "100" not in room.notices


def test_only_known_members_have_a_contact_address(room, river):
    river.write(river.owner, "hello")
    room.message("hello")
    address = room.people[shown(river.owner)]["jid"]
    question = f"<query xmlns='{NS['disco']}'/>"
    assert room.client.ask(address, question).get("type") == "result"
    stranger = f"abcdefgh.{'x' * 44}@{ADDRESS}"
    assert room.client.ask(stranger, question).get("type") == "error"


def test_members_are_contacts_but_never_added_to_your_roster(room, river):
    river.write(river.owner, "hello")
    room.message("hello")
    contact = room.people[shown(river.owner)].get("jid", "")
    assert contact.partition("/")[0].endswith(f"@{ADDRESS}")
    added = [item.get("jid") for element in room.client.inbox if element.get("type") == "set"
             for item in element.findall("roster:query/roster:item", NS)]
    asked = [e.get("from") for e in room.client.inbox if e.get("type") == "subscribe"]
    assert set(added + asked) <= {ADDRESS}  # the gateway itself may be there


def test_a_room_never_turns_into_a_contact_and_keeps_its_name(alice, river):
    address = f"{river.key.lower()}@{ADDRESS}"

    def ask_who_it_is():
        alice.ask(address, "<vCard xmlns='vcard-temp'/>")
        return alice.ask(address, f"<query xmlns='{NS['disco']}'/>")

    ask_who_it_is()
    alice.accept(river)
    ask_who_it_is()
    identity = ask_who_it_is().find("disco:query/disco:identity", NS)
    assert identity.get("category") == "conference"
    assert "Cats" in identity.get("name")
