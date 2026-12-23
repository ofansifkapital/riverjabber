"""Bringing what happens in a River room to XMPP."""

import asyncio
import json
import logging
import re
from datetime import UTC, datetime
from subprocess import PIPE
from textwrap import indent

from slidge.util import strip_illegal_chars

from .riverctl import command
from .settings import CATCH_UP_DELAYS, INITIAL_MESSAGES, RECONNECT_DELAY

log = logging.getLogger(__name__)

EVENTS = "messages,reactions,members,nicknames"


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
        *command(session.user_jid.bare, "message", "stream", "--subscribe", "--events", EVENTS,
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
    """Look for what happened while riverctl was subscribing to the room.

    Its stream shows that only with the next change in the room, or after 5 minutes.
    It never lists the people who are already there.
    """
    for delay in (0, *CATCH_UP_DELAYS):
        await asyncio.sleep(delay)
        room = session.rooms.get(room_id)
        try:
            if delay:
                async with room.sending():
                    for message in await room.newest_messages():
                        if room.expected_echoes(message["message_id"]):
                            continue  # the stream has yet to repeat the user's edits
                        deliver(session, room_id, json.dumps({"type": "message", **message}))
            async with room.sending():
                members = await room.members()
                # Get the room again: the user may have entered it meanwhile.
                session.rooms.get(room_id).update_people(members)
        except Exception:
            log.exception("Cannot look for missed changes in room %s", room.key)


def deliver(session, room_id, line):
    try:
        # A room object does not notice who enters later, so get a new one.
        show(session.rooms.get(room_id), json.loads(line))
    except Exception:
        # The next start of the stream tries this message again.
        log.exception("Skipped an event: %s", line)


def show(room, event):
    kind, message_id = event["type"], event.get("message_id")
    if kind in ("member_added", "nickname_changed"):
        room.person(event["member"], event["nickname"], event["member_verifying_key"])
        return
    if kind == "member_removed":
        room.remove_person(event["member"], event["member_verifying_key"])
        return
    author = event["author"], event["nickname"], event["author_verifying_key"]
    if kind == "reaction":
        room.person(*author).react(message_id, event["reactions"])
        return

    known = room.has_message(message_id)
    if known and (not event["edited"] or is_shown(room, event)):
        return  # the echo of our own message, or a replay
    person = room.person(*author)
    text = event["content"]
    if event["reply_to"]:
        quote = indent(event["reply_to"]["preview"], "> ", lambda line: True)
        text = f"{quote}\n\n{text}"
    if known:
        person.correct(message_id, text)
    elif text == "joined the room":
        room.get_system_participant().send_text(
            f"{person.nickname}: {text}", message_id, when=time_of(event))
    else:
        person.send_text(text, message_id, when=time_of(event))
        if event["reactions"]:
            person.react(message_id, event["reactions"])


def is_shown(room, event):
    """Whether the client already shows this version of an edited message."""
    message_id, content = event["message_id"], event["content"]
    echoes = room.expected_echoes(message_id)
    if content in echoes:
        del echoes[:echoes.index(content) + 1]  # riverctl can skip some
        if echoes:
            return True  # and a newer edit, which is still to come
    shown = [room.archive.newest_text(message_id)]
    if event["type"] == "message":
        # A replay, not a new edit. Its quote changes when the original does.
        shown.append(re.sub(r"\A(> .*\n)+\n", "", shown[0]))
    stored = strip_illegal_chars(content, "\N{REPLACEMENT CHARACTER}")  # as Slidge does
    return stored.strip() in [text.strip() for text in shown]


def time_of(event):
    """When a message was written. Its author can claim any time, even a future one."""
    now = datetime.now(UTC)
    try:
        return min(datetime.fromisoformat(event["timestamp"]), now)
    except ValueError:  # a year after 9999
        return now
