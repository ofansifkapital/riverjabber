"""Bringing what happens in a River room to XMPP."""

import asyncio
import json
import logging
from collections import defaultdict
from datetime import UTC, datetime
from subprocess import PIPE

from slidge.util.util import remove_emoji_variation_selector_16 as bare

from .riverctl import command, parse
from .settings import (
    INITIAL_MESSAGES, LOOK_INTERVAL, QUIET_DELAY, RECONNECT_DELAY)

log = logging.getLogger(__name__)

EVENTS = "messages,reactions,deletes,members,nicknames"
UNREADABLE = "<encrypted>"  # riverctl's text for a message it has no key for, yet


async def follow(session, room_id, key):
    """Pass on a room's events for as long as the gateway runs."""
    await session.rooms.ready
    while True:
        try:
            await look_at_settings(session, room_id)
            await look_at_people(session, room_id)
        except Exception:
            log.exception("Cannot see who is in room %s", key)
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
    activity = asyncio.Event()
    activity.set()  # the stream misses what happens while it starts
    looking = asyncio.create_task(look_for_missed(session, room_id, activity))
    try:
        async for line in process.stdout:
            async with session.room_lock(room_id):
                deliver(session, room_id, line)
            activity.set()
        log.warning("riverctl stopped with status %s, room %s", await process.wait(), key)
    finally:
        looking.cancel()
        if process.returncode is None:
            process.kill()


async def look_at_settings(session, room_id):
    """Remember the room's settings from the start: see hide_deleted."""
    room = session.rooms.get(room_id)
    async with room.sending():
        await room.settings_since()


async def look_at_people(session, room_id):
    """See who is in the room now. riverctl's stream never lists who is already there."""
    room = session.rooms.get(room_id)
    async with room.sending():
        members = await room.members()
        banned_at = await room.banned_at(members)
        # Get the room again: the user may have entered it meanwhile.
        session.rooms.get(room_id).update_people(members)
        if banned_at is not None:
            for message in await room.newest_messages():
                if (time_of(message).timestamp() < banned_at + 1
                        and message["content"] != UNREADABLE):
                    deliver_listed(session, room_id, message)
            session.rooms.get(room_id).stop_after_ban()


async def look_for_missed(session, room_id, activity):
    """Look for changes that riverctl's stream missed, after each burst and regularly.

    It misses a change while it subscribes, or while it reads the room for an earlier
    one. If several come at once, it can even go silent without stopping.
    """
    while True:
        try:
            await asyncio.wait_for(activity.wait(), LOOK_INTERVAL)
            while True:
                activity.clear()
                await asyncio.wait_for(activity.wait(), QUIET_DELAY)
        except TimeoutError:
            pass
        for look in (look_at_people, look_at_messages):  # a ban must show first
            try:
                await look(session, room_id)
            except Exception:
                log.exception("Cannot look for missed changes in room %s", room_id)


async def look_at_messages(session, room_id):
    room = session.rooms.get(room_id)
    async with room.sending():
        messages = await room.newest_messages()
        for message in messages:
            deliver_listed(session, room_id, message)
        await hide_deleted(session.rooms.get(room_id), messages)
        show_reactions(session.rooms.get(room_id), messages)


async def hide_deleted(room, messages):
    """Hide messages that are gone from River while it has an older one by their author.

    River drops someone's oldest messages first: those that are too old, those of a
    newcomer who writes many, and all of someone who was banned and came back. It also
    drops messages above a new size limit. The list itself can be out of date.
    """
    listed = {m["message_id"] for m in messages}
    room.confirm(listed)
    now = datetime.now(UTC)
    times = [time_of(m) for m in messages]
    newest = max((t for t in times if t < now), default=now)  # some claim a future time
    first = {}
    for message, when in zip(messages, times):
        if key := message["author_verifying_key"]:  # None for those who left
            first.setdefault(room.occupant_id(message["author"], key), (when, message))
    gone = room.archive.gone(listed, {who: when for who, (when, _) in first.items()}, newest)
    # Ask for the settings only if they can matter: this runs every few seconds.
    if any(when > room.settings_known_since for _, _, when in gone):
        since = await room.settings_since()
        for message_id, who, when in gone:
            if when > since and message_id not in room.unconfirmed:
                author = first[who][1]
                room.hide(message_id, room.person(
                    author["author"], author["nickname"], author["author_verifying_key"]))


def deliver_listed(session, room_id, message):
    """Pass on a message from `message list`."""
    if not session.rooms.get(room_id).expected_echoes(message["message_id"]):
        deliver(session, room_id, json.dumps({"type": "message", **message}))
    # Otherwise the stream has yet to repeat the user's edits.


def deliver(session, room_id, line):
    try:
        # A room object does not notice who enters later, so get a new one.
        show(session.rooms.get(room_id), parse(line))
    except Exception:
        # The next look tries this message again.
        log.exception("Skipped an event: %s", line)


def show(room, event):
    if room.banned:
        return  # riverctl may have printed more before we stopped it
    kind, message_id = event["type"], event.get("message_id")
    if kind in ("member_added", "nickname_changed"):
        room.person(event["member"], event["nickname"], event["member_verifying_key"])
        return
    if kind == "member_removed":
        if event["reason"] == "banned" and room.is_me(event["member_verifying_key"]):
            room.stop_after_ban()
        else:
            room.remove_person(event["member"], event["member_verifying_key"])
        return
    if kind == "reaction":
        return  # the next look shows it; this event can be old, or lack a key

    if kind == "delete":
        room.hide(message_id, room.person(
            event["author"], event["nickname"], event["author_verifying_key"]))
        return

    if not event["content"]:
        return  # XMPP has no empty messages, so Slidge would not remember it

    first_text = room.first_text(message_id)
    known = first_text is not None
    # riverctl does not call it edited when a message becomes readable.
    changed = event["edited"] or first_text == UNREADABLE
    if known and (not changed or is_shown(room, event)):
        return  # the echo of our own message, or a replay
    if known and event["content"] == UNREADABLE:
        return  # keep the text we have
    person = room.person(event["author"], event["nickname"], event["author_verifying_key"])
    text = event["content"]
    reply_to = room.quote(event["reply_to"] and event["reply_to"]["message_id"])
    if known:
        person.correct(message_id, text, reply_to=reply_to)
    elif text == "joined the room":
        room.get_system_participant().send_text(
            f"{person.nickname}: {text}", message_id, when=time_of(event))
    else:
        person.send_text(text, message_id, when=time_of(event), reply_to=reply_to)


def is_shown(room, event):
    """Whether the client already shows this version of an edited message."""
    message_id, content = event["message_id"], event["content"]
    echoes = room.expected_echoes(message_id)
    if content in echoes:
        del echoes[:echoes.index(content) + 1]  # riverctl can skip some
        if echoes:
            return True  # and a newer edit, which is still to come
    return content.strip() == room.archive.newest_text(message_id).strip()


def show_reactions(room, messages):
    """Send an update for everyone whose reactions are not what we last sent."""
    sent = room.archive.reactions([m["message_id"] for m in messages])
    changes = []
    for message in messages:
        if message["content"] == UNREADABLE:
            continue  # riverctl cannot read its reactions either
        message_id, now = message["message_id"], defaultdict(set)
        for emoji, member_ids in message["reactors"].items():
            for member_id in member_ids if bare(emoji) else ():
                now[member_id].add(bare(emoji))
        before = {room.member_id(o): emojis for o, emojis in sent.get(message_id, {}).items()}
        changes += [(message_id, member_id, now[member_id]) for member_id in {*now, *before}
                    if now[member_id] != before.get(member_id, set())]
    if not changes:
        return
    people = {room.member_id(p.occupant_id): p for p in room.participants}
    for message_id, member_id, emojis in changes:
        if member_id in people and room.first_text(message_id) is not None:
            people[member_id].react(message_id, emojis)


def time_of(event):
    """When a message was written. Its author can claim any time, even a future one."""
    now = datetime.now(UTC)
    try:
        return min(datetime.fromisoformat(event["timestamp"]), now)
    except ValueError:  # a year after 9999
        return now
