import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest

from .stand_in import Gateway, known_bug


def ago(**time):
    moment = datetime.now(timezone.utc) - timedelta(**time)
    return moment.replace(microsecond=0).isoformat()


def test_someones_message_arrives_once_under_the_right_name(room, river):
    river.write(river.owner, "hello")
    assert room.message("hello")["nick"] == f"bob.{river.owner['id']}"
    room.settle()
    assert room.texts() == ["hello"]


@known_bug
@pytest.mark.parametrize("trouble", [{}, {"send": "echo first"}])
def test_your_message_is_not_doubled_when_you_reenter_the_room(room, river, trouble):
    river.make_trouble(**trouble)
    room.say("hello")
    room.leave()
    room.while_away(river.owner, "hi")
    room.enter()
    room.settle()
    assert room.texts() == ["hello", "hi"]


@known_bug
def test_what_you_write_in_another_river_client_appears_at_once_as_you(room, river):
    river.write(room.me, "from the web")
    room.settle()
    assert room.texts() == ["from the web"]
    assert room.message("from the web")["nick"] == room.nick


@known_bug
def test_a_message_shows_when_it_was_sent_not_when_the_gateway_received_it(room, river):
    sent = ago(hours=8)
    river.write(river.owner, "Lunch?", timestamp=sent)
    assert room.message("Lunch?")["when"] == datetime.fromisoformat(sent)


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


def test_a_message_that_arrives_late_still_reaches_you_even_if_you_were_offline(room, river):
    river.write(river.owner, "See you at 6", timestamp=ago(minutes=5))
    room.message("See you at 6")
    room.leave()
    room.enter()  # jabber.el now asks for what came after this message
    room.leave()
    room.while_away(river.carol, "I'm bringing cake", timestamp=ago(minutes=10))
    room.enter()
    room.settle()
    assert "I'm bringing cake" in room.texts()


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


@known_bug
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
