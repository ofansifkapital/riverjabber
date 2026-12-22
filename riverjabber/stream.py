"""Bringing what happens in a River room to XMPP."""

import asyncio
import json
import logging
from datetime import UTC, datetime
from subprocess import PIPE

from slidge.util import strip_illegal_chars

from .riverctl import command
from .settings import CATCH_UP_DELAY, INITIAL_MESSAGES, RECONNECT_DELAY

log = logging.getLogger(__name__)


async def follow(session, room_id, key):
    """Pass on a room's events for as long as the gateway runs."""
    await session.rooms.ready
    while True:
        try:
            await read_stream(session, room_id, key)
        except Exception:
            log.exception("Cannot follow room %s", key)
        await asyncio.sleep(RECONNECT_DELAY)


async def read_stream(session, room_id, key):
    # riverctl's errors go straight to our own log.
    process = await asyncio.create_subprocess_exec(
        *command(session.user_jid.bare, "message", "stream", "--subscribe",
                 "--initial-messages", str(INITIAL_MESSAGES), "--", key),
        stdout=PIPE, limit=2**24)  # room for very long messages
    catching_up = asyncio.create_task(catch_up(session, room_id))
    try:
        async for line in process.stdout:
            async with session.room_lock(room_id):
                deliver(session, room_id, line)
        log.warning("riverctl stopped with status %s, room %s", await process.wait(), key)
    finally:
        catching_up.cancel()
        if process.returncode is None:
            process.kill()


async def catch_up(session, room_id):
    """Look for messages sent while riverctl was subscribing to the room.

    Its stream shows them only with the next change in the room, or after 5 minutes.
    """
    await asyncio.sleep(CATCH_UP_DELAY)
    room = session.rooms.get(room_id)
    try:
        async with room.sending():
            for message in await room.newest_messages():
                deliver(session, room_id, json.dumps({"type": "message", **message}))
    except Exception:
        log.exception("Cannot look for missed messages in room %s", room.key)


def deliver(session, room_id, line):
    try:
        # A room object does not notice who enters later, so get a new one.
        show(session.rooms.get(room_id), json.loads(line))
    except Exception:
        # The next start of the stream tries this message again.
        log.exception("Skipped an event: %s", line)


def show(room, event):
    kind, message_id = event["type"], event.get("message_id")
    if kind not in ("message", "edit", "reaction"):
        return
    if kind == "reaction":
        room.person(event["author"], event["nickname"]).react(message_id, event["reactions"])
        return

    known = room.has_message(message_id)
    if known and not event["edited"]:
        return  # the echo of our own message, or a replay
    person = room.person(event["author"], event["nickname"])
    text = event["content"]
    if event["reply_to"]:
        text = f"> {event['reply_to']['preview']}\n\n{text}"
    text = strip_illegal_chars(text, "\N{REPLACEMENT CHARACTER}")  # as Slidge stores it
    if known:
        if text != room.archive.newest_text(message_id):
            person.correct(message_id, text)
    elif text == "joined the room":
        room.get_system_participant().send_text(
            f"{person.nickname}: {text}", message_id, when=time_of(event))
    else:
        person.send_text(text, message_id, when=time_of(event))
        if event["reactions"]:
            person.react(message_id, event["reactions"])


def time_of(event):
    """When a message was written. Its author can claim any time, even a future one."""
    now = datetime.now(UTC)
    try:
        return min(datetime.fromisoformat(event["timestamp"]), now)
    except ValueError:  # a year after 9999
        return now
