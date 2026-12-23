import shlex
import subprocess
import time

import pytest

from .stand_in import ACCEPT, LIST, ClientRoom, wait_for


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


def test_room_create_makes_a_public_room_that_you_own(alice, shared_gateway):
    answer = alice.command("room-create Dog walkers")
    state = shared_gateway.river_room("Dog walkers")
    assert state and not state.private
    room = ClientRoom(alice, shared_gateway.river_at(state.key))
    assert f"xmpp:{room.address}?join" in answer
    room.enter()
    assert room.me["key"] == state.key
    room.say("Welcome")


def test_invite_create_makes_a_new_invitation_for_each_person(alice, shared_gateway):
    how = alice.command("room-create Bird watchers").splitlines()[-1].partition("send: ")[2]
    first, second = (alice.command(how).splitlines()[-1] for _ in range(2))
    assert first != second
    river = shared_gateway.river_at(shared_gateway.river_room("Bird watchers").key)
    for name, invitation in (("dave", first), ("erin", second)):
        guest = shared_gateway.client(name)
        assert river.key in guest.command(f"{ACCEPT} {invitation}")
        room = ClientRoom(guest, river)
        room.enter()
        room.say(f"Hello from {name}")
    assert len(river.state().members) == 3


def test_invite_create_takes_a_link_too(alice, river):
    [link] = [s for s in alice.accept(river).splitlines() if s.startswith("xmpp:")]
    assert f"invitation-{river.key}" in alice.command(f"invite-create {link}")


def test_invite_create_refuses_a_room_you_are_not_in(alice, river):
    for unknown in (river.key, "Cats"):
        assert alice.command(f"invite-create {unknown}").startswith("You are in no River room")
    assert "invite-create ROOM" in alice.command("invite-create")


@pytest.mark.parametrize("why", ["banned", "quiet for long"])
def test_invite_create_refuses_if_river_does_not_list_you(room, river, why):
    """River ignores a newcomer if it does not know who invited them."""
    if why == "banned":
        river.ban(room.me)
    else:
        river.do("drop", key=room.me["key"])
    answer = room.client.command(f"invite-create {river.key}")
    assert "does not list you" in answer and "invitation-" not in answer


def test_a_room_name_can_start_with_a_dash(alice, shared_gateway):
    alice.command("room-create --private")
    assert not shared_gateway.river_room("--private").private


def test_spaces_and_line_breaks_around_words_do_not_matter(alice, shared_gateway):
    how = alice.command("room-create  Bee\nkeepers ").splitlines()[-1].partition("send: ")[2]
    assert shared_gateway.river_room("Bee keepers")
    assert "invitation-" in alice.command(how.replace(" ", "  ") + "\n")


def test_room_create_without_a_name_makes_no_room(alice, shared_gateway):
    for command in ("room-create", "room-create  "):
        assert "room-create NAME" in alice.command(command)
    assert not shared_gateway.river_room("")


def test_room_create_private_points_to_the_web_app_instead(alice, shared_gateway):
    answer = alice.command("room-create-private Birthday plans")
    assert "web app" in answer
    assert not shared_gateway.river_room("Birthday plans")


def test_a_failed_command_shows_the_exact_riverctl_command_to_run(alice, shared_gateway):
    answer = alice.command(f"{ACCEPT} invitation-broken")
    assert answer.count("Failed to deserialize invitation") == 1
    line = shlex.split(answer.partition("The command was:\n")[2].splitlines()[0])
    assert "--config-dir" in line
    result = subprocess.run(line, env={"FAKE_RIVER": str(shared_gateway.river)},
                            capture_output=True, text=True)
    assert "Failed to deserialize invitation" in result.stderr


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


def test_leave_group_keeps_a_room_you_own(own_gateway):
    """riverctl would delete the only copy of the owner's key."""
    alice = own_gateway.client("alice")
    alice.command("room-create Mine")
    river = own_gateway.river_at(own_gateway.river_room("Mine").key)
    for answer in ("leave-group", "0"):
        alice.command(answer)
    answer = alice.command("yes")
    assert "owner key" in answer and "To do it anyway, run:" in answer
    assert f"room leave -- {river.key}" in answer
    assert river.key in alice.command(LIST)
    room = ClientRoom(alice, river)
    room.enter()
    room.say("Still mine")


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
