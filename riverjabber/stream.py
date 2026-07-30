"""Incoming stream handler: riverctl JSONL → XMPP delivery.

This module contains :func:`handle_stream`, the core event loop that
reads ``riverctl message stream`` JSONL output and delivers messages to
the XMPP MUC via slidge's participant API.

ADR-022 (replay de-dup + echo suppression) and ADR-023 (edit bridging
via ``correct()``) modify this file.  ADR-024 (reaction bridging via
``react()``) will also modify it.  Keeping the stream loop here scopes
each ADR's diff to ``stream.py`` + tests, rather than the gateway's
class hierarchy.
"""

import asyncio
import json
import logging

from .settings import CONFIG_DIR, RIVERCTL_PATH, INITIAL_MESSAGES
from .riverctl import get_real_owner_key, get_own_member_id, _parse_stream_event

log = logging.getLogger(__name__)


async def handle_stream(muc):
    """Run the riverctl message stream loop for a MUC.

    This is the incoming pathway: ``riverctl message stream`` → XMPP MUC.
    It reads JSONL events from the subprocess stdout, parses each event
    via :func:`_parse_stream_event`, and delivers messages to the XMPP
    client through slidge's participant API.

    ADR-022 implements two complementary de-duplication mechanisms:

    1. **id_map de-dup (primary, durable):** before delivering any
       message, check whether its ``message_id`` is already in slidge's
       ``id_map`` table (or the in-memory ``_seen_ids`` fast-path cache).
       If so, skip it — it was already delivered.  This survives restarts
       and eliminates replay flooding from ``--initial-messages``.

    2. **Author-lookup echo suppression (race-window fallback):** when a
       ``type:"message"`` event has ``author == our own MemberId`` and
       its ``message_id`` is *not* in ``id_map``/``_seen_ids``, it is the
       echo of a message we just sent (the echo arrives before riverctl
       could tell us the id).  Instead of delivering a duplicate, archive
       it silently via ``archive_only=True`` — the MAM store gets the
       message, but the XMPP client never sees the duplicate.

    The loop reconnects automatically when the subprocess exits (crash,
    network loss, etc.) with a 3-second delay.

    *muc* is the :class:`RiverMUC` instance.  Passed as a parameter
    rather than using ``self`` so this function can live outside the
    class hierarchy and grow independently with each ADR.
    """
    real_key = await get_real_owner_key(muc.legacy_id)
    legacy_id = muc.legacy_id

    # ADR-022: refresh our own MemberId for this room.  This is critical
    # for the leave/rejoin case: when the user leaves and rejoins with a
    # new invite code, River assigns a new signing key → new MemberId.
    # RiverBookmarks.fill() only runs once at startup, so _own_author
    # would be stale.  Refreshing here ensures the echo-suppression
    # fallback always has the current MemberId.
    own_member_id = await get_own_member_id(real_key)
    if own_member_id:
        muc.session._own_author[legacy_id] = own_member_id
        log.info(
            "Refreshed own MemberId for room %s: %s",
            real_key, own_member_id,
        )
    else:
        log.warning(
            "Could not determine own MemberId for room %s — "
            "echo suppression will not fire until riverctl reports "
            "self_member_id", real_key,
        )

    log.info("Started Freenet stream listener for room: %s", real_key)

    muc._stream_proc = None

    while True:
        proc = await asyncio.create_subprocess_exec(
            RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
            "message", "stream", real_key,
            "--subscribe", "--format", "json",
            "--initial-messages", str(INITIAL_MESSAGES),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL
        )
        muc._stream_proc = proc
        muc.session._stream_procs[legacy_id] = proc

        while True:
            line = await proc.stdout.readline()
            if not line:
                break

            try:
                raw_json = line.decode().strip()
                log.info("Incoming River JSON: %s", raw_json)

                data = json.loads(raw_json)
                event_type, message_id, content, author_key, \
                    nickname, reactions = _parse_stream_event(data)

                # Per ADR-021/023: branch on the ``type`` field.
                #
                # ``type:"message"`` → existing de-dup + delivery path.
                # ``type:"edit"``     → ADR-023: bridge as XEP-0308
                #                       correction via part.correct().
                # ``type:"delete"``   → log and skip (future work, ADR
                #                       for retraction not yet written).
                # Unknown future types → log a warning and pass through
                #   as a plain message, per riverctl's forward-compat
                #   guidance ("Bridges should key off type and tolerate
                #   unknown future types").

                # ---------------------------------------------------
                # ADR-023: incoming edit (River → XMPP)
                # ---------------------------------------------------
                # Edits carry the same message_id as the original
                # message.  They must NOT enter the de-dup path — the
                # original is already in _seen_ids/MAM, so de-dup would
                # silently drop the edit.  Instead, look up the
                # participant and call part.correct(legacy_msg_id,
                # new_text), which sends a XEP-0308 <replace/> stanza.
                if event_type == "edit":
                    if message_id is None:
                        log.warning(
                            "Edit event without message_id, skipping: %s",
                            raw_json,
                        )
                        continue

                    short_hash = author_key[:8]
                    display_name = (
                        f"{nickname}.{short_hash}" if nickname else short_hash
                    )
                    part = await muc.get_participant(
                        display_name, occupant_id=author_key, store=False
                    )
                    if part.nickname != display_name:
                        part.nickname = display_name

                    log.info(
                        "Bridging edit message_id=%s author=%s as "
                        "XEP-0308 correction",
                        message_id, author_key,
                    )
                    part.correct(message_id, content)
                    continue

                # ---------------------------------------------------
                # ADR-023: delete events are logged and skipped.
                # Future work: bridge as XEP-0424 retraction via
                # part.retract().
                # ---------------------------------------------------
                if event_type == "delete":
                    log.info(
                        "Delete event message_id=%s — not bridged "
                        "(future work)",
                        message_id,
                    )
                    continue

                # ---------------------------------------------------
                # ADR-024: incoming reaction (River → XMPP)
                # ---------------------------------------------------
                # River emits a dedicated type:"reaction" event when
                # reactions on an already-streamed message change
                # (someone adds or removes a reaction).  It carries the
                # current full reaction state ({emoji: count}), not a
                # delta.  The ``author`` field is the message author
                # (not the reactor — verified in production, see ADR-024
                # Context).  We look up the participant by the message
                # author and call part.react(legacy_msg_id, emojis),
                # which sends a XEP-0444 stanza.
                #
                # This branch sits before the de-dup block (like
                # type:"edit" and type:"delete") because a reaction is
                # not a message delivery — it's an update to an
                # already-delivered message.
                #
                # When reactions is {} (empty — last reaction removed),
                # emojis is an empty list.  part.react(msg_id, []) sends
                # a XEP-0444 stanza with an empty reaction set, which
                # tells the XMPP client to clear all reactions on that
                # message.
                if event_type == "reaction":
                    if message_id is None:
                        log.warning(
                            "Reaction event without message_id, "
                            "skipping: %s",
                            raw_json,
                        )
                        continue

                    emojis = list(reactions.keys())

                    short_hash = author_key[:8]
                    display_name = (
                        f"{nickname}.{short_hash}"
                        if nickname else short_hash
                    )
                    part = await muc.get_participant(
                        display_name, occupant_id=author_key,
                        store=False,
                    )
                    if part.nickname != display_name:
                        part.nickname = display_name

                    log.info(
                        "Bridging reaction message_id=%s author=%s "
                        "emojis=%s as XEP-0444 reaction",
                        message_id, author_key, emojis,
                    )
                    part.react(message_id, emojis)
                    continue

                if event_type != "message":
                    log.warning(
                        "Unknown stream event type %r, passing through "
                        "as message: %s", event_type, raw_json
                    )

                # ---------------------------------------------------
                # ADR-022: replay de-duplication + echo suppression
                # ---------------------------------------------------

                # Skip events without a message_id (system events).
                if message_id is None:
                    # Handle system messages (join/leave) before
                    # participant lookup to avoid DB crashes from
                    # duplicate participant inserts.
                    if content in ("joined the room", "left the room"):
                        display_name = f"{nickname}.{author_key[:8]}"
                        msg = f"{display_name}: {content}"
                        muc.get_system_participant().send_text(
                            msg, legacy_msg_id=message_id,
                        )
                    continue

                # 1a. In-memory fast-path: check _seen_ids first (O(1)).
                room_seen = muc.session._seen_ids.get(legacy_id, set())
                if message_id in room_seen:
                    log.info(
                        "Skipping duplicate message_id=%s (in-memory cache)",
                        message_id,
                    )
                    continue

                # 1b. Durable fallback: query slidge's MAM archive for
                # an existing entry with this legacy_id.  This catches
                # replays after a gateway restart (the in-memory cache
                # is cold, but MAM persists in SQLite).
                #
                # We check the MAM archive (not id_map) because slidge
                # only populates id_map (group_msg table) for messages
                # the *user* sends (via the dispatcher's echo path).
                # Incoming messages from the legacy side are archived in
                # MAM but never enter id_map.  was_sent_by_user() would
                # always return False for incoming messages.
                with muc.xmpp.store.session() as orm:
                    existing = muc.xmpp.store.mam.get_by_legacy_id(
                        orm, muc.stored.id, message_id,
                    )
                if existing is not None:
                    log.info(
                        "Skipping duplicate message_id=%s (MAM archive hit)",
                        message_id,
                    )
                    # Add to in-memory cache so subsequent replays in
                    # this process lifetime skip the DB query.
                    room_seen.add(message_id)
                    muc.session._seen_ids[legacy_id] = room_seen
                    continue

                # 2. Echo suppression: if the author is us and the
                # message_id is not in id_map, this is the echo of a
                # message we just sent (race window: riverctl doesn't
                # return the id at send time, so it's not in id_map yet).
                # Archive it silently — the MAM store gets it, but the
                # XMPP client doesn't see a duplicate.
                #
                # ADR-023: also populate id_map (set_origin) so that
                # outgoing XEP-0308 edits can translate the XMPP replace
                # id back to the River message_id.  The XMPP stanza id
                # was stashed by RiverMUC.echo() when the message was
                # originally sent.
                own_author = muc.session._own_author.get(legacy_id)
                if (
                    own_author
                    and author_key == own_author
                    and event_type == "message"
                ):
                    log.info(
                        "Silently archiving own echo message_id=%s "
                        "(author=%s matches our MemberId)",
                        message_id, author_key,
                    )
                    short_hash = author_key[:8]
                    display_name = (
                        f"{nickname}.{short_hash}" if nickname else short_hash
                    )
                    part = await muc.get_participant(
                        display_name, occupant_id=author_key, store=False
                    )
                    if part.nickname != display_name:
                        part.nickname = display_name
                    part.send_text(
                        content,
                        legacy_msg_id=message_id,
                        archive_only=True,
                    )

                    # ADR-023/024: populate id_map so outgoing edits
                    # and incoming/outgoing reactions can translate
                    # between XMPP ids and River message_ids.
                    #
                    # The deque holds (xmpp_id, stanza_id) tuples:
                    # - xmpp_id (msg.get_id()) is the XMPP stanza id
                    #   that jabber.el assigned (e.g. "emacs-msg-...").
                    #   Used by set_origin() → GroupMessagesOrigin,
                    #   which _xmpp_msg_id_to_legacy() queries for
                    #   outgoing edits (ADR-023).
                    # - stanza_id is the UUID slidge's echo() generated
                    #   for the stanza_id element.  jabber.el uses this
                    #   as the message's :server-id, which XEP-0444
                    #   reaction stanzas target.  Used by set_msg() →
                    #   GroupMessages, which _legacy_to_xmpp() queries
                    #   for incoming reactions (ADR-024) and
                    #   _xmpp_msg_id_to_legacy() queries for outgoing
                    #   reactions (ADR-024).
                    pending = muc.session._pending_xmpp_ids.get(
                        legacy_id
                    )
                    if pending:
                        xmpp_id, stanza_id = pending.popleft()
                        with muc.xmpp.store.session() as orm:
                            muc.xmpp.store.id_map.set_origin(
                                orm, muc.stored.id,
                                str(message_id), xmpp_id,
                            )
                            muc.xmpp.store.id_map.set_msg(
                                orm, muc.stored.id,
                                str(message_id), [stanza_id], True,
                            )
                            orm.commit()
                        log.info(
                            "Populated id_map: river_msg_id=%s → "
                            "xmpp_id=%s (edits), stanza_id=%s "
                            "(reactions)",
                            message_id, xmpp_id, stanza_id,
                        )
                    else:
                        log.debug(
                            "No pending XMPP id for echo message_id=%s "
                            "(edit/reaction mapping not populated)",
                            message_id,
                        )

                    # Record so subsequent replays skip entirely.
                    room_seen.add(message_id)
                    muc.session._seen_ids[legacy_id] = room_seen
                    continue

                # ---------------------------------------------------
                # Normal delivery path
                # ---------------------------------------------------

                # Handle system messages (join/leave) before participant
                # lookup to avoid DB crashes from duplicate participant
                # inserts.  Use the system participant (room itself) to
                # avoid DB lookups.
                if content in ("joined the room", "left the room"):
                    display_name = f"{nickname}.{author_key[:8]}"
                    msg = f"{display_name}: {content}"
                    muc.get_system_participant().send_text(
                        msg, legacy_msg_id=message_id,
                    )
                    room_seen.add(message_id)
                    muc.session._seen_ids[legacy_id] = room_seen
                    continue

                short_hash = author_key[:8]
                display_name = (
                    f"{nickname}.{short_hash}" if nickname else short_hash
                )

                # Use slidge's get_participant with store=False to create
                # in-memory participants without DB persistence (ADR-011).
                # get_participant handles DB lookup for re-encountered
                # occupant_ids and creates new ones in memory when
                # store=False.
                part = await muc.get_participant(
                    display_name, occupant_id=author_key, store=False
                )

                # Update nickname if it changed (no update_participant needed
                # in slidge 0.4.0+ — just set the attribute directly)
                if part.nickname != display_name:
                    part.nickname = display_name

                # Deliver the message via the official MUC router.
                # Per ADR-021: thread the River message_id as
                # legacy_msg_id so slidge populates id_map and the MAM
                # archive, enabling de-dup (ADR-022), edits (ADR-023),
                # and reactions (ADR-024).
                part.send_text(content, legacy_msg_id=message_id)

                # ADR-024: apply initial reactions snapshot if the
                # message already has reactions at delivery time (e.g.
                # during --initial-messages replay, a message that was
                # reacted to before the gateway started).  Subsequent
                # reaction changes come via type:"reaction" events.
                if reactions:
                    emojis = list(reactions.keys())
                    log.info(
                        "Initial reactions on new message_id=%s: %s",
                        message_id, emojis,
                    )
                    part.react(message_id, emojis)

                # Record in the in-memory cache for fast-path de-dup.
                room_seen.add(message_id)
                muc.session._seen_ids[legacy_id] = room_seen

            except Exception as e:
                log.error("Stream decode error: %s", e)
                # After a DB error, the SQLAlchemy session is corrupted.
                # Break out to restart the riverctl subprocess, which will
                # create a fresh Room object with a clean session.
                break

        log.warning("Riverctl stream ended. Reconnecting in 3 seconds...")
        await asyncio.sleep(3)
