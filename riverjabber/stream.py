"""Incoming stream handler: riverctl JSONL → XMPP delivery.

This module contains :func:`handle_stream`, the core event loop that
reads ``riverctl message stream`` JSONL output and delivers messages to
the XMPP MUC via slidge's participant API.

ADR-022 (replay de-dup + echo suppression), ADR-023 (edit bridging via
``correct()``), and ADR-024 (reaction bridging via ``react()``) will all
modify this file.  Keeping the stream loop here scopes each ADR's diff
to ``stream.py`` + tests, rather than the gateway's class hierarchy.
"""

import asyncio
import json
import logging

from .settings import CONFIG_DIR, RIVERCTL_PATH
from .riverctl import get_real_owner_key, _parse_stream_event

log = logging.getLogger(__name__)


async def handle_stream(muc):
    """Run the riverctl message stream loop for a MUC.

    This is the incoming pathway: ``riverctl message stream`` → XMPP MUC.
    It reads JSONL events from the subprocess stdout, parses each event
    via :func:`_parse_stream_event`, and delivers messages to the XMPP
    client through slidge's participant API.

    The loop reconnects automatically when the subprocess exits (crash,
    network loss, etc.) with a 3-second delay.

    *muc* is the :class:`RiverMUC` instance.  Passed as a parameter
    rather than using ``self`` so this function can live outside the
    class hierarchy and grow independently with each ADR.
    """
    real_key = await get_real_owner_key(muc.legacy_id)

    log.info("Started Freenet stream listener for room: %s", real_key)

    muc._stream_proc = None

    while True:
        proc = await asyncio.create_subprocess_exec(
            RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
            "message", "stream", real_key,
            "--subscribe", "--format", "json",
            "--initial-messages", "100",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL
        )
        muc._stream_proc = proc
        muc.session._stream_procs[muc.legacy_id] = proc

        while True:
            line = await proc.stdout.readline()
            if not line:
                break

            try:
                raw_json = line.decode().strip()
                log.info("Incoming River JSON: %s", raw_json)

                data = json.loads(raw_json)
                event_type, message_id, content, author_key, \
                    nickname = _parse_stream_event(data)

                # Per ADR-021: branch on the ``type`` field.  Only
                # ``type:"message"`` is actively handled; ``"edit"`` and
                # ``"delete"`` are logged and passed through as plain
                # messages for forward compatibility.  Unknown future
                # types get the same treatment (riverctl README:
                # "Bridges should key off type and tolerate unknown
                # future types").
                if event_type not in ("message", "edit", "delete"):
                    log.warning(
                        "Unknown stream event type %r, passing through "
                        "as message: %s", event_type, raw_json
                    )
                elif event_type in ("edit", "delete"):
                    log.info(
                        "Stream event type=%s message_id=%s — not yet "
                        "handled, passing through as message (ADR-023/"
                        "ADR-024 will handle these)",
                        event_type, message_id,
                    )

                # Content-hash echo suppression: suppress only messages
                # the gateway itself sent via on_message().  History replay
                # messages from past sessions are never suppressed because
                # their hashes are not in the sent set.
                # NOTE: This mechanism is superseded by ADR-022 (id_map
                # de-dup + author-lookup) and will be removed when ADR-022
                # is implemented.
                content_hash = hash(content)
                room_hashes = muc.session._sent_hashes.get(
                    muc.legacy_id, set()
                )
                if content_hash in room_hashes:
                    room_hashes.discard(content_hash)
                    continue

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

            except Exception as e:
                log.error("Stream decode error: %s", e)
                # After a DB error, the SQLAlchemy session is corrupted.
                # Break out to restart the riverctl subprocess, which will
                # create a fresh Room object with a clean session.
                break

        log.warning("Riverctl stream ended. Reconnecting in 3 seconds...")
        await asyncio.sleep(3)
