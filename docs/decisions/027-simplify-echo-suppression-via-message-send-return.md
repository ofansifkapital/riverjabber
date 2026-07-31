# ADR-027: Simplify public-message echo suppression via `message send` return value

Date: 2026-07-30

## Status

Proposed — not yet implemented. Depends on riverctl ≥ 0.2.9.

## Context

ADR-022 implemented echo suppression for public messages using a
multi-layered approach because `riverctl message send` historically
returned only `{"status":"success","message":"sent"}` — no message
identifier. The echo of a sent message arrives via the stream before
the gateway knows its `message_id`, creating a race window.

The current echo suppression in `stream.py` (lines 279–366) uses:

1. **Author-lookup:** when a `type:"message"` event's `author` matches
   our own `MemberId` (`_own_author`), it's identified as our echo.
2. **`archive_only=True`:** the echo is silently archived in MAM but
   not delivered to the XMPP client (no duplicate).
3. **`_pending_xmpp_ids` deque:** `RiverMUC.echo()` stashes
   `(xmpp_id, stanza_id)` tuples on send. When the echo arrives, the
   tuple is popped and `id_map` is populated
   (`set_origin` + `set_msg`) so outgoing edits (ADR-023) and
   reactions (ADR-024) can translate between XMPP ids and River
   message_ids.

This works but is complex — the FIFO deque can misalign if chat-state
notifications or edits interleave with normal messages, and the
author-lookup fallback is only needed because the identifier is unknown
at send time.

### Upstream change: `message send` now returns `message_id`

As of riverctl 0.2.9 (#574, 2026-07-30), `riverctl message send
--format json` now returns:

```json
{"status":"success","message":"sent","message_id":"-5834489367457911236"}
```

The `message_id` was always computed internally by
`ApiClient::send_message` — it was just dropped in the CLI output.
The same fix was applied to `message reply` in 0.2.8 (#568).

This is the same pattern that `dm send` has always had with
`purge_token` (ADR-025 §5). The DM echo suppression is simpler exactly
because the identifier is known at send time.

**Prerequisite:** The installed riverctl must be ≥ 0.2.9. The current
dev-qube install is 0.2.7. The git repo is at 0.2.10.

## Decision

Simplify the public-message echo suppression to match the DM approach:
stash the `message_id` at send time, skip the echo by `message_id`
match in the stream, eliminate the author-lookup fallback and
`_pending_xmpp_ids` deque.

### Proposed changes

1. **`riverctl.py:send_message()`** — parse the JSON output and return
   the `message_id` string (or `None` if the field is absent, for
   backward compatibility with older riverctl).

2. **`RiverMUC.on_message()`** — after `send_message()` returns the
   `message_id`, stash it in `session._seen_ids[legacy_id]` immediately.
   When the stream echo arrives with the same `message_id`, it's already
   in `_seen_ids` and is skipped by the existing de-dup path (lines
   244–251). No `archive_only`, no author-lookup needed.

3. **`id_map` population** — currently done in the echo suppression
   path by popping from `_pending_xmpp_ids`. With the new approach, the
   `message_id` is known at send time, so `id_map` can be populated
   immediately in `on_message()` (or in `echo()`) rather than waiting
   for the stream echo. This eliminates the FIFO deque misalignment risk
   for edits and reactions.

4. **`RiverMUC.echo()`** — the override that stashes `(xmpp_id,
   stanza_id)` tuples can be simplified or removed, depending on how
   `id_map` population is restructured.

5. **`_own_author` / author-lookup** — no longer needed for echo
   suppression. Keep `_own_author` only if it's used elsewhere (check
   — it may be used for participant display or other purposes).

### What stays the same

- **Replay de-dup via `_seen_ids` and MAM** — unchanged. The
  `message_id` check against `_seen_ids` and the MAM archive is the
  primary de-dup mechanism and stays as-is.
- **`--initial-messages` replay** — unchanged. Replay de-dup handles
  this.
- **ADR-023 (edits) and ADR-024 (reactions)** — the `id_map` population
  moves from the echo-suppression path to the send-time path, but the
  translation mechanism (`set_origin`, `set_msg`, `_xmpp_msg_id_to_legacy`,
  `_legacy_to_xmpp`) is unchanged.

## Consequences

- **Simpler echo suppression.** No author-lookup fallback, no race
  window, no `archive_only` workaround. The `message_id` is known at
  send time, same as the DM path.

- **No FIFO deque misalignment.** The `_pending_xmpp_ids` deque can
  misalign when chat-state notifications or edits interleave with
  normal messages (each calls `echo()` but only normal messages have a
  corresponding stream echo). Eliminating the deque eliminates this
  class of bug.

- **Requires riverctl ≥ 0.2.9.** The installed riverctl must be
  upgraded. The current dev-qube has 0.2.7; the git repo is at 0.2.10.
  On the dispVM, the user would need to install a riverctl ≥ 0.2.9
  build.

- **Backward compatibility.** If `send_message()` returns `None`
  (older riverctl without the `message_id` field), fall back to the
  current author-lookup + deque approach. This allows a gradual
  transition.

## Open questions

1. **Should the author-lookup fallback be kept permanently?** If
   riverctl ≥ 0.2.9 is a hard requirement, we can remove it. If we want
   backward compatibility, keep it as a fallback when `message_id` is
   `None`.

2. **Should `echo()` still be overridden?** The current override stashes
   `(xmpp_id, stanza_id)` for `id_map` population. If `id_map` is
   populated at send time instead, the override may be unnecessary.
   Need to verify the exact slidge dispatcher flow.

3. **Does `_own_author` serve any purpose beyond echo suppression?**
   If it's only used for echo suppression, it can be removed. If it's
   used for participant display or other purposes, keep it.

## References

- Upstream commit: `2a37974e` (#574, 2026-07-30) — `message send`
  returns `message_id`
- Upstream commit: `9e663e3a` (#568, 2026-07-30) — `message reply`
  returns `message_id`
- [ADR-022](022-replay-dedup-and-echo-suppression-via-id-map-and-author-lookup.md)
  — current echo suppression design (would be simplified)
- [ADR-023](023-message-edit-bridging-via-xep-0308.md) — edit bridging
  (uses `id_map` populated by echo suppression path)
- [ADR-024](024-emoji-reactions-bridging-via-xep-0444.md) — reaction
  bridging (uses `id_map` populated by echo suppression path)
- [ADR-025](025-direct-message-bridging-via-in-room-dms.md) §5 — DM
  echo suppression (simpler model using `purge_token` at send time)
- `riverjabber/stream.py:279-366` — current echo suppression code
- `riverjabber/__init__.py:215-261` — `RiverMUC.echo()` override
- `riverjabber/riverctl.py:181-200` — `send_message()` wrapper (would
  return `message_id`)
