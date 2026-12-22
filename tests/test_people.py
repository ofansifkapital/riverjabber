from .fake_riverctl import new_person
from .stand_in import ADDRESS, NS, known_bug, not_built, wait_for


def shown(person):
    return f"{person['nickname']}.{person['id']}"


def test_others_appear_with_their_member_id(room, river):
    river.write(river.owner, "hello")
    assert room.message("hello")["nick"] == shown(river.owner)
    assert shown(river.owner) in room.people


@not_built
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


@not_built
def test_two_people_with_the_same_short_id_stay_separate(room, river):
    forger = new_person("bob", member_id=river.owner["id"])
    river.join(forger)
    river.write(river.owner, "I am bob")
    river.write(forger, "So am I")
    assert room.message("I am bob")["person"] != room.message("So am I")["person"]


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


@not_built
def test_entering_a_room_shows_everyone_river_currently_lists_as_a_member(alice, river):
    silent = new_person("dave")
    river.do("join", person=silent)
    room = alice.join(river)
    everyone = {shown(river.owner), shown(river.carol), shown(silent)}
    assert wait_for(lambda: everyone <= set(room.update().people), 1)


@not_built
def test_the_list_of_people_follows_joins_leaves_and_renames(room, river):
    dave = new_person("dave")
    river.write(river.carol, "bye")
    room.message("bye")
    river.join(dave)
    river.do("drop", key=river.carol["key"])
    river.do("rename", key=river.owner["key"], nickname="robert")
    everyone = {room.nick, shown(dave), f"robert.{river.owner['id']}"}
    assert wait_for(lambda: set(room.update().people) == everyone, 1), room.people


@known_bug
def test_only_the_rooms_owner_is_shown_as_owner(room, river):
    river.write(river.owner, "hello")
    room.message("hello")
    owners = {nick for nick, item in room.people.items() if item["affiliation"] == "owner"}
    assert owners == {shown(river.owner)}


@not_built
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
