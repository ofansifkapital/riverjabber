import time

from .stand_in import ACCEPT, LIST, ClientRoom, known_bug, not_built, wait_for


def test_invite_accept_joins_a_room(alice, river):
    answer = alice.command(f"invite-accept invitation-{river.key}")
    assert river.key in answer
    ClientRoom(alice, river).enter()


def test_room_list_lists_your_rooms(alice, river):
    alice.accept(river)
    assert river.key in alice.command("room-list")


def test_room_links_work_whatever_address_the_gateway_has(alice, river):
    answer = alice.accept(river)
    assert f"xmpp:{ClientRoom(alice, river).address}?join" in answer


@not_built
def test_room_create_and_room_create_private_make_such_a_room(alice, shared_gateway):
    alice.command("room-create Dog walkers")
    alice.command("room-create-private Birthday plans")
    public, private = map(shared_gateway.river_room, ("Dog walkers", "Birthday plans"))
    assert public and not public.private
    assert private and private.private


@not_built
def test_a_failed_command_shows_the_exact_riverctl_command_to_run(alice):
    answer = alice.command(f"{ACCEPT} invitation-broken")
    assert "invite accept invitation-broken" in answer
    assert "--config-dir" in answer


def test_closing_a_chat_does_not_leave_the_room(room, river):
    room.leave()
    river.write(river.owner, "hello")
    assert river.key in room.client.command(LIST)
    room.enter()
    room.message("hello")


def test_leave_group_stops_the_room_and_forgets_it_on_your_side(own_gateway):
    river = own_gateway.new_river_room()
    alice = own_gateway.client("alice")
    alice.join(river)
    assert river.key in alice.command(LIST)
    for answer in ("leave-group", "0", "yes"):
        alice.command(answer)
    assert wait_for(lambda: not own_gateway.streams(river))
    assert river.key not in alice.command(LIST)


def test_leaving_a_room_while_a_message_is_being_sent_gives_no_error(own_gateway):
    river = own_gateway.new_river_room()
    alice = own_gateway.client("alice")
    room = alice.join(river)
    alice.command("leave-group")
    alice.command("0")
    river.make_trouble(send="slow")
    room.post("<body>bye</body>")
    river.write(river.owner, "hello")
    time.sleep(0.3)  # now the stream waits for the send
    alice.command("yes")
    assert wait_for(lambda: not own_gateway.streams(river))
    assert room.in_river("bye")
    assert not [e for e in alice.inbox if e.get("type") == "error"]


def test_leave_group_also_removes_a_room_you_left_with_riverctl(own_gateway):
    river = own_gateway.new_river_room()
    alice = own_gateway.client("alice")
    alice.join(river)
    mine = own_gateway.home / ".local/share/riverjabber/alice@localhost/rooms.json"
    mine.write_text('{"rooms": {}}')
    for answer in ("leave-group", "0", "yes"):
        alice.command(answer)
    assert wait_for(lambda: not own_gateway.streams(river))
    assert "Cats" not in alice.command("rooms")


def test_two_xmpp_accounts_can_be_in_one_room_as_two_people(alice, river, shared_gateway):
    hers = alice.join(river)
    his = shared_gateway.client("dave").join(river)
    hers.say("I am alice")
    his.message("I am alice")
    his.say("I am dave")
    authors = {m["content"]: m["author"] for m in river.state().messages.values()}
    assert authors["I am alice"] == hers.me["key"]
    assert authors["I am dave"] == his.me["key"]
    for room in (hers, his):
        room.message("I am dave")
        room.settle()
        assert room.texts() == ["I am alice", "I am dave"]


@known_bug
def test_two_accounts_cannot_become_one_person_with_the_same_invitation(
        alice, river, shared_gateway):
    for client in (alice, shared_gateway.client("dave")):
        client.command(f"{ACCEPT} invitation-{river.key}")
    nicknames = [p["nickname"] for p in river.state().members.values()]
    assert "alice" in nicknames and "dave" not in nicknames


def test_one_account_does_not_see_or_leave_the_rooms_of_another(own_gateway):
    river = own_gateway.new_river_room()
    alice, dave = own_gateway.client("alice"), own_gateway.client("dave")
    room = alice.join(river)
    assert river.key not in dave.command(LIST)
    dave.accept(river)
    for answer in ("leave-group", "0", "yes"):
        dave.command(answer)
    assert wait_for(lambda: len(own_gateway.streams(river)) == 1)
    river.write(river.owner, "Still there?")
    room.message("Still there?")
    own_gateway.restart()
    assert river.key not in dave.command(LIST)
    assert river.key in alice.command(LIST)


def test_an_account_that_registers_again_is_still_the_same_person(own_gateway):
    river = own_gateway.new_river_room()
    alice = own_gateway.client("alice")
    alice.accept(river)
    alice.unregister()
    assert wait_for(lambda: not own_gateway.streams(river))
    alice.register()
    assert river.key in alice.command(LIST)
