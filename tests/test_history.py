import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest

from .stand_in import ClientRoom, Gateway, wait_for


def ago(**time):
    moment = datetime.now(timezone.utc) - timedelta(**time)
    return moment.replace(microsecond=0).isoformat()


def test_someones_message_arrives_once_under_the_right_name(room, river):
    river.write(river.owner, "hello")
    assert room.message("hello")["nick"] == f"bob.{river.owner['id']}"
    room.settle()
    assert room.texts() == ["hello"]


@pytest.mark.parametrize("trouble", [{}, {"send": "echo first"}])
def test_your_message_is_not_doubled_when_you_reenter_the_room(room, river, trouble):
    river.make_trouble(**trouble)
    room.say("hello")
    room.leave()
    room.while_away(river.owner, "hi")
    room.enter()
    room.settle()
    assert room.texts() == ["hello", "hi"]


def test_what_you_write_in_another_river_client_appears_at_once_as_you(room, river):
    river.write(room.me, "from the web")
    room.settle()
    assert room.texts() == ["from the web"]
    assert room.message("from the web")["nick"] == room.nick


def test_a_message_shows_when_it_was_sent_not_when_the_gateway_received_it(room, river):
    sent = ago(hours=8)
    river.write(river.owner, "Lunch?", timestamp=sent)
    assert room.message("Lunch?")["when"] == datetime.fromisoformat(sent)


@pytest.mark.parametrize("time", [ago(days=-400), "+262142-12-31T23:59:59.999999999+00:00"],
                         ids=["next year", "the last year"])
def test_a_message_from_the_future_shows_when_it_arrived(room, river, time):
    river.write(river.owner, "Greetings from the future", timestamp=time)
    when = room.message("Greetings from the future")["when"]
    assert abs(datetime.now(timezone.utc) - when) < timedelta(seconds=10)


def test_after_a_gateway_restart_you_get_only_what_you_missed_from_others(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    river.write(river.owner, "before")
    room.message("before")
    own_gateway.stop()
    river.write(river.owner, "meanwhile")
    own_gateway.start()
    room.enter()
    room.message("meanwhile")
    room.settle()
    assert room.texts() == ["before", "meanwhile"]


@pytest.mark.parametrize("minutes_older", [0, 5])
def test_a_message_that_arrives_late_still_reaches_you_even_if_you_were_offline(
        room, river, minutes_older):
    first = ago(minutes=5)
    late = datetime.fromisoformat(first) - timedelta(minutes=minutes_older)
    river.write(river.owner, "See you at 6", timestamp=first)
    room.message("See you at 6")
    room.leave()
    room.enter()  # jabber.el now asks for what came after this message
    room.leave()
    room.while_away(river.carol, "I'm bringing cake", timestamp=late.isoformat())
    room.enter()
    room.settle()
    assert room.message("I'm bringing cake")["when"] == late


def test_catching_up_page_by_page_loses_nothing(room, river):
    texts = [f"message {n}" for n in range(6)]
    room.leave()
    for n in (3, 0, 5, 1, 4, 2):
        room.while_away(river.owner, texts[n], timestamp=ago(minutes=n))
    for _ in range(6):
        room.catch_up(page=2)
    assert sorted(room.texts()) == texts


HASTY_SLIDGE = """
import asyncio, sys
sleep = asyncio.sleep
asyncio.sleep = lambda time, *rest: sleep(1 if time > 3600 else time, *rest)
from slidge.main import main
main()
"""


@pytest.fixture
def hasty_gateway(tmp_path):
    """A gateway that clears out old messages every second, not every few hours."""
    gateway = Gateway(tmp_path, [sys.executable, "-c", HASTY_SLIDGE])
    yield gateway
    gateway.stop()


def test_being_away_for_more_than_a_week_loses_nothing_the_gateway_received(hasty_gateway):
    river = hasty_gateway.new_river_room()
    room = hasty_gateway.client("alice").join(river)
    room.leave()
    room.while_away(river.owner, "Happy birthday!")
    archive = sqlite3.connect(hasty_gateway.home / "slidge/slidge.sqlite", timeout=5)
    archive.execute("UPDATE mam SET timestamp = "
                    "strftime('%Y-%m-%d %H:%M:%f', timestamp, '-8 days')")
    archive.commit()
    time.sleep(1.5)
    room.enter()
    assert "Happy birthday!" in room.texts()


def test_messages_arrive_even_if_river_cannot_say_who_is_in_the_room(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    own_gateway.stop()
    river.make_trouble(**{"member list": "keep refusing"})
    river.write(river.owner, "hello")
    own_gateway.start()
    room.enter()
    room.message("hello", 10)


@pytest.fixture
def changed(room, river):
    """A room with a reply, edited messages and a deleted one, which the user left."""
    lunch = river.write(river.owner, "Lunch?")
    room.message("Lunch?")
    river.do("edit", message_id=river.write(river.carol, "Yess", reply_to=lunch),
             author=river.carol["key"], content="Yes")
    oops = river.write(river.owner, "Oops")
    room.message("Oops")
    room.say("At onne")
    time.sleep(1.5)  # so that the time of an edit is not that of the message
    room.edit(room.message("At onne"), "At one")
    assert wait_for(lambda: room.in_river("At one"))
    for text in ("Lunch!", "Dinner?"):
        river.do("edit", message_id=lunch, author=river.owner["key"], content=text)
        room.message(text)
    river.do("delete", message_id=oops, author=river.owner["key"])
    assert wait_for(lambda: "Oops" not in room.texts())
    assert [t.splitlines()[-1] for t in room.texts()] == ["Dinner?", "Yes", "At one"]
    room.leave()
    return room


def enter_anew(room):
    """The same room for a client that knows nothing yet."""
    again = ClientRoom(room.client, room.river)
    again.read_up_to = len(room.client.inbox)
    return again


def test_a_client_that_cannot_ask_the_archive_gets_each_message_as_it_is_now(changed):
    """Profanity shows changes to older messages as new ones."""
    database = sqlite3.connect(next(changed.client.gateway.home.rglob("slidge.sqlite")))
    stored = database.execute("SELECT * FROM mam ORDER BY id").fetchall()
    again = enter_anew(changed)
    again.enter_like_profanity()
    assert database.execute("SELECT * FROM mam ORDER BY id").fetchall() == stored
    assert not again.edits_seen and not again.deletions_seen
    assert len(again.messages) == len(changed.messages)
    for new, old in zip(again.messages, changed.messages):
        for what in ("id", "stanza", "nick", "person", "text", "reply_to"):
            assert new[what] == old[what]
        assert abs(new["when"] - old["when"]) < timedelta(seconds=1)


def test_a_client_that_cannot_ask_the_archive_gets_the_last_day_or_less(room, river):
    river.write(river.owner, "Two days ago", timestamp=ago(days=2))
    for text in ("one", "two"):
        river.write(river.owner, text)
        room.message(text)
    room.message("Two days ago")
    room.leave()
    assert enter_anew(room).enter_like_profanity() == ["one", "two"]
    room.leave()
    assert enter_anew(room).enter_like_profanity("<history maxstanzas='1'/>") == ["two"]


def test_a_client_that_asks_the_archive_still_gets_every_change(changed):
    """jabber.el and Gajim apply them, also to messages that they stored before."""
    again = enter_anew(changed)
    again.catch_up()
    assert again.texts() == changed.texts()
    assert {"At one", "Lunch!", "Dinner?"} <= set(again.edits_seen.values())
    assert again.deletions_seen
