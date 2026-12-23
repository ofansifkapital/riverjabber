import sqlite3
import subprocess
import time
from xml.sax.saxutils import escape

import pytest

from .fake_riverctl import new_person
from .stand_in import NS, ClientChat, ClientRoom, wait_for


@pytest.fixture
def carol(room, river):
    """The chat between alice and carol, who are both in the room."""
    return ClientChat(room.client, river.carol)


def look(river):
    """Make the gateway look at the room soon, instead of after 10 quiet seconds."""
    river.write(river.owner, "look")


def arrive(chat, river, *texts, seconds=6):
    look(river)
    wait_for(lambda: len(chat.texts()) >= len(texts), seconds)
    assert chat.texts() == list(texts)


def sent(river):
    """The texts of River's direct messages, each with its recipient's key."""
    return [(dm["body"], dm["recipient"]) for dm in river.state().dms.values()]


def test_a_direct_message_opens_a_chat_with_its_author(room, river, carol):
    river.write_dm(river.carol, room.me, "Just for you")
    arrive(carol, river, "Just for you")
    nick = carol.stanzas()[0].findtext("{http://jabber.org/protocol/nick}nick")
    assert nick == f"carol.{river.carol['id']}"
    assert "Just for you" not in room.texts()


def test_a_direct_message_arrives_without_other_activity(room, river, carol):
    river.write_dm(river.carol, room.me, "Quiet")
    assert wait_for(carol.texts, 14) == ["Quiet"]


@pytest.mark.parametrize("age", [0, 60, 86400 + 3, 90 * 86400])
def test_a_direct_message_keeps_its_date(room, river, carol, age):
    written = int(time.time()) - age
    river.write_dm(river.carol, room.me, "dated", timestamp=written)
    arrive(carol, river, "dated")
    assert carol.messages() == [("dated", written)]


def test_a_direct_message_from_the_future_gets_the_present_time(room, river, carol):
    river.write_dm(river.carol, room.me, "soon", timestamp=time.time() + 250)
    arrive(carol, river, "soon")
    assert abs(carol.messages()[0][1] - time.time()) < 10


@pytest.mark.parametrize("claimed", [253402300800, 2**62])
def test_an_impossible_date_blocks_nobody(room, river, carol, claimed):
    dave = new_person("dave")
    river.join(dave)
    chat = ClientChat(room.client, dave)
    river.write_dm(river.carol, room.me, "from the year 10000", timestamp=claimed)
    river.write_dm(river.carol, room.me, "from carol")
    river.write_dm(dave, room.me, "from dave")
    arrive(chat, river, "from dave")
    assert wait_for(lambda: len(carol.texts()) == 2)
    assert sorted(carol.texts()) == ["from carol", "from the year 10000"]


def test_all_direct_messages_that_river_has_arrive_in_order(room, river, carol):
    texts = [f"number {i}" for i in range(70)]  # riverctl shows only 50 unless asked
    for i, text in enumerate(texts):
        river.write_dm(river.carol, room.me, text, timestamp=time.time() - 1000 + i)
    arrive(carol, river, *texts)


def test_a_direct_message_arrives_once_even_after_a_restart(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    chat = ClientChat(room.client, river.owner)
    river.write_dm(river.owner, room.me, "once")
    arrive(chat, river, "once")
    own_gateway.restart()
    river.write_dm(river.owner, room.me, "twice")
    arrive(chat, river, "once", "twice")
    time.sleep(3)
    assert chat.texts() == ["once", "twice"]


def test_a_direct_message_arrives_once_even_if_you_leave_and_return(own_gateway):
    river = own_gateway.new_river_room()
    alice = own_gateway.client("alice")
    invitation = f"invite-accept invitation-{river.key}-1"
    alice.command(invitation)
    room = ClientRoom(alice, river)
    room.enter()
    chat = ClientChat(alice, river.owner)
    river.write_dm(river.owner, room.me, "once")
    arrive(chat, river, "once")
    for answer in ("leave-group", "0", "yes"):
        alice.command(answer)
    assert river.key in alice.command(invitation)  # the same one, so the same person
    river.write_dm(river.owner, room.me, "twice")
    arrive(chat, river, "once", "twice")


def test_a_direct_message_arrives_while_the_room_is_busy(room, river, carol):
    river.write_dm(river.carol, room.me, "Psst")
    end = time.monotonic() + 16
    while not carol.texts() and time.monotonic() < end:
        river.write(river.owner, "chatter")
        time.sleep(1)
    assert carol.texts() == ["Psst"]


def test_direct_messages_between_others_or_sent_elsewhere_do_not_show(room, river, carol):
    river.write_dm(river.carol, river.owner, "not for alice")
    river.write_dm(room.me, river.carol, "from the web app", locked=True)
    river.write_dm(river.carol, room.me, "for alice")
    arrive(carol, river, "for alice")


def test_an_unreadable_direct_message_shows_once_it_can_be_read(room, river, carol):
    token = river.write_dm(river.carol, room.me, "secret", locked=True)
    river.write_dm(river.carol, room.me, "plain")
    arrive(carol, river, "plain")
    river.do("unlock_dm", token=token)
    arrive(carol, river, "plain", "secret")


def test_an_invitation_shows_the_command_that_accepts_it(room, river, carol):
    river.write_dm(river.carol, room.me, "[Invitation to room 6MkTArGe…] Join us",
                   invitation=True)
    look(river)
    [text] = wait_for(carol.texts, 6)
    assert text.startswith("[Invitation to room 6MkTArGe…] Join us\n")
    assert f"dm accept --nickname alice --from {river.carol['id']} --room 6MkTArGe" in text
    assert text.endswith(f"-- {river.key}")


def test_people_with_the_same_short_id_have_separate_chats(room, river, carol):
    twin = new_person("twin", river.carol["id"])
    river.join(twin)
    chat = ClientChat(room.client, twin)
    river.write_dm(river.carol, room.me, "from carol")
    river.write_dm(twin, room.me, "from the twin")
    arrive(chat, river, "from the twin")
    arrive(carol, river, "from carol")
    chat.say("to the twin")
    assert wait_for(lambda: ("to the twin", twin["key"]) in sent(river))


def test_nobody_can_pose_as_someone_with_the_same_short_id(room, river, carol):
    """riverctl does not list members without a nickname."""
    river.do("join", person={**new_person("", river.carol["id"]), "nickname": None})
    forger = list(river.state().members.values())[-1]
    river.write_dm(forger, room.me, "I am carol")
    river.write_dm(river.carol, room.me, "no, I am")
    arrive(carol, river, "no, I am")


def test_someone_with_a_forged_short_id_blocks_nobody(room, river):
    """riverctl lists people who joined by proof of work, but refuses `--with` for them."""
    dave = new_person("dave")
    river.join({**new_person("abel", dave["id"]), "provisional": True})
    river.join(dave)
    river.write_dm(dave, room.me, "from dave")
    arrive(ClientChat(room.client, dave), river, "from dave")


@pytest.mark.parametrize("text", ["Hello carol ✓", "--with a dash", "two\nlines"])
def test_what_you_write_to_a_person_reaches_only_them(room, river, carol, text):
    carol.say(text)
    assert wait_for(lambda: sent(river)) == [(text, river.carol["key"])]
    look(river)
    time.sleep(3)
    assert not carol.texts() and not carol.errors()


def test_you_can_write_to_the_owner(room, river):
    ClientChat(room.client, river.owner).say("Hello bob")
    assert wait_for(lambda: sent(river)) == [("Hello bob", river.owner["key"])]


def test_an_error_says_why_river_refused(room, river):
    old = {**new_person("olga"), "old_client": True}
    river.join(old)
    assert wait_for(lambda: f"olga.{old['id']}" in room.update().people)
    chat = ClientChat(room.client, old)
    chat.say("Hello")
    assert "has not published a post-quantum key" in chat.error()


def test_an_error_says_that_river_lost_the_message(room, river, carol):
    river.make_trouble(**{"dm send": "lose"})
    carol.say("Hello")
    assert "River lost this message" in carol.error()


def test_no_error_if_nobody_knows_whether_river_has_the_message(room, river, carol):
    """An error would invite the user to send it twice."""
    river.make_trouble(**{"dm list": "keep refusing"})
    carol.say("Hello")
    assert wait_for(lambda: sent(river))
    time.sleep(2)
    assert not carol.errors()


@pytest.mark.parametrize("trouble", ["fail but land", "hang but land", "hang after success"])
def test_no_error_if_river_has_the_message_after_all(room, river, carol, trouble):
    river.make_trouble(**{"dm send": trouble})
    carol.say("Hello")
    assert wait_for(lambda: sent(river))
    time.sleep(18 if trouble.startswith("hang") else 3)
    assert not carol.errors()


def test_no_error_if_both_the_sending_and_the_check_are_slow(room, river, carol):
    river.make_trouble(**{"dm send": "slow"})
    carol.say("Hello")
    time.sleep(6)
    river.make_trouble(**{"dm list": "hang"})
    assert wait_for(lambda: sent(river), 14)
    time.sleep(7)
    assert not carol.errors()


def test_an_error_if_you_share_no_room_any_more(room, river, carol):
    river.do("drop", key=river.carol["key"])
    assert wait_for(lambda: f"carol.{river.carol['id']}" not in room.update().people)
    carol.say("Hello")
    assert "not in a River room with you" in carol.error()


def test_an_error_even_if_they_wrote_the_same_with_a_fast_clock(room, river, carol):
    river.write_dm(river.carol, room.me, "ok", timestamp=time.time() + 3600)
    arrive(carol, river, "ok")
    river.make_trouble(**{"dm send": "refuse"})
    carol.say("ok")
    assert "refused" in carol.error(8)


def test_an_error_even_if_they_write_the_same_meanwhile(room, river, carol):
    river.make_trouble(**{"dm send": "hang"})
    carol.say("Hello")
    time.sleep(3)
    river.write_dm(river.carol, room.me, "Hello")
    assert "did not answer in time" in carol.error(20)


def test_an_error_even_if_you_wrote_the_same_in_that_second(room, river, carol):
    time.sleep(3)
    time.sleep(1.02 - time.time() % 1)  # until a second starts
    carol.say("ok")
    assert wait_for(lambda: sent(river))
    river.make_trouble(**{"dm send": "refuse"})
    carol.say("ok")
    assert "refused" in carol.error(8)


def test_a_useful_error_for_someone_stored_by_an_older_version(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    assert wait_for(lambda: f"bob.{river.owner['id']}" in room.update().people)
    own_gateway.stop()
    with sqlite3.connect(own_gateway.home / "slidge/slidge.sqlite") as contacts:
        contacts.execute("UPDATE contact SET extra_attributes = NULL")
    river.make_trouble(**{"member list": "refuse"})
    own_gateway.start()
    chat = ClientChat(room.client, river.owner)
    chat.say("Too early")
    assert "not in a River room with you" in chat.error()
    river.write_dm(river.owner, room.me, "from bob")
    assert wait_for(chat.texts, 14) == ["from bob"]  # once River lists people again
    chat.say("Hello")
    assert wait_for(lambda: ("Hello", river.owner["key"]) in sent(river))


def test_a_direct_message_that_hangs_gives_an_error(room, river, carol):
    river.make_trouble(**{"dm send": "hang"})
    carol.say("Hello")
    assert "did not answer in time" in carol.error(18)


def test_an_edit_gets_an_error_and_sends_nothing(room, river, carol):
    number = carol.say("Helo")
    assert wait_for(lambda: sent(river))
    carol.post(f"<body>Hello</body><replace xmlns='{NS['correct']}' id='{number}'/>")
    assert "cannot edit" in carol.error()
    assert [text for text, _ in sent(river)] == ["Helo"]


def test_reactions_and_deletions_get_an_error(room, river, carol):
    token = river.write_dm(river.carol, room.me, "Hello")
    arrive(carol, river, "Hello")
    carol.post(f"<reactions xmlns='{NS['react']}' id='{token}'><reaction>👍</reaction>"
               "</reactions>")
    assert "cannot react" in carol.error()
    number = carol.say("Oops")
    assert wait_for(lambda: len(sent(river)) == 2)
    carol.post(f"<retract xmlns='{NS['retract']}' id='{number}'/><body>/me retracted</body>")
    assert wait_for(lambda: any("not support message retraction" in e for e in carol.errors()))
    assert [text for text, _ in sent(river)] == ["Hello", "Oops"]


def test_typing_notices_and_read_markers_get_no_error(room, river, carol):
    """jabber.el would show it in the chat."""
    token = river.write_dm(river.carol, room.me, "Hello")
    arrive(carol, river, "Hello")
    carol.post("<composing xmlns='http://jabber.org/protocol/chatstates'/>")
    carol.post(f"<displayed xmlns='urn:xmpp:chat-markers:0' id='{token}'/>")
    carol.say("Hi")
    assert wait_for(lambda: len(sent(river)) == 2)
    assert not carol.errors()


@pytest.mark.parametrize("author", ["address", "me", None])
def test_a_reply_starts_with_the_quote_without_an_address(room, river, carol, author):
    """jabber.el calls people by their address, which holds a whole key."""
    token = river.write_dm(river.carol, room.me, "Tea?")
    arrive(carol, river, "Tea?")
    name = carol.address.partition("@")[0] if author == "address" else author
    quote = (f"> {name}:\n" if name else "") + "> Tea?\n"
    carol.post(
        f"<body>{escape(quote)}Yes</body><reply xmlns='{NS['reply']}' id='{token}'/>"
        f"<fallback xmlns='{NS['fallback']}' for='{NS['reply']}'>"
        f"<body start='0' end='{len(quote)}'/></fallback>")
    assert wait_for(lambda: len(sent(river)) == 2)
    assert sent(river)[1][0] == "> Tea?\nYes"


def test_two_rooms_at_once_with_the_same_person_lose_nothing(own_gateway):
    cats, dogs = own_gateway.new_river_room("Cats"), own_gateway.new_river_room("Dogs")
    carol = new_person("carol")
    cats.join(carol)
    dogs.join(carol)
    alice = own_gateway.client("alice")
    in_cats, in_dogs = alice.join(cats), alice.join(dogs)
    time.sleep(4)
    chat = ClientChat(alice, carol)
    cats.make_trouble(**{"dm list with": "slow"})
    cats.write_dm(carol, in_cats.me, "in cats")
    look(cats)
    assert wait_for(lambda: "dm list with" not in cats.trouble_path.read_text(), 14)
    dogs.write_dm(carol, in_dogs.me, "in dogs")
    look(dogs)
    time.sleep(16)
    assert sorted(chat.texts()) == ["in cats", "in dogs"]


def test_an_answer_goes_to_a_room_that_did_not_ban_you(own_gateway):
    cats, dogs = own_gateway.new_river_room("Cats"), own_gateway.new_river_room("Dogs")
    carol = new_person("carol")
    cats.join(carol)
    dogs.join(carol)
    alice = own_gateway.client("alice")
    in_cats = alice.join(cats)
    alice.join(dogs)
    chat = ClientChat(alice, carol)
    cats.write_dm(carol, in_cats.me, "in cats")
    look(cats)
    assert wait_for(chat.texts, 14)
    cats.ban(in_cats.me)
    assert wait_for(lambda: any("You were banned" in t for t in in_cats.texts()), 5)
    chat.say("Hello")
    assert wait_for(lambda: sent(dogs)) == [("Hello", carol["key"])]


def test_an_answer_goes_to_a_room_that_you_did_not_leave_by_hand(own_gateway):
    cats, dogs = own_gateway.new_river_room("Cats"), own_gateway.new_river_room("Dogs")
    carol = new_person("carol")
    cats.join(carol)
    dogs.join(carol)
    alice = own_gateway.client("alice")
    chat = ClientChat(alice, carol)
    for there in alice.join(cats), alice.join(dogs):
        assert wait_for(lambda: f"carol.{carol['id']}" in there.update().people, 6)
    own_gateway.stop()
    folder = next(own_gateway.home.rglob("rooms.json")).parent
    subprocess.run([str(own_gateway.riverctl), "--config-dir", str(folder), "--format", "json",
                    "room", "leave", "--", cats.key], check=True,
                   env={"FAKE_RIVER": str(own_gateway.river)})
    own_gateway.start()
    chat.say("Hello")
    wait_for(lambda: sent(dogs) or chat.errors(), 10)
    assert (sent(dogs), chat.errors()) == ([("Hello", carol["key"])], [])


def test_an_answer_goes_to_the_room_where_they_wrote(room, river, carol, shared_gateway):
    """An invitation can give someone the same key in two rooms."""
    other = shared_gateway.new_river_room("Dogs")
    other.join(river.carol)
    second = ClientRoom(room.client, other)
    room.client.accept(other)
    second.enter()
    assert wait_for(lambda: f"carol.{river.carol['id']}" in second.update().people)
    for there in (other, river):
        before = len(sent(there))
        there.write_dm(there.carol if there is river else river.carol,
                       (second if there is other else room).me, f"in {there.key}")
        look(there)
        assert wait_for(lambda: f"in {there.key}" in carol.texts(), 6)
        carol.say(f"answer {there.key}")
        assert wait_for(lambda: len(sent(there)) == before + 2)
