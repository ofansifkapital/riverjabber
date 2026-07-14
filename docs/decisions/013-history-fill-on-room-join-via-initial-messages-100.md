# ADR-013: History fill on room join via --initial-messages 100

## Status
Accepted

## Context
When a user joins a River room, the XMPP side should see recent context, not just live messages going forward. Without history replay, the user opens an empty room and has no idea what was recently said.

## Decision
`stream_from_river()` passes `--initial-messages 100` to `riverctl message stream`. This replays the most recent 100 displayable messages from the River contract's `recent_messages` ring buffer before live streaming.

Rationale:

- River's default `max_recent_messages` is 100; messages beyond this are evicted and unrecoverable, so replaying the full window guarantees zero message loss.
- If fewer exist, `riverctl` handles gracefully.
- The flag is compatible with `--subscribe`.

No XMPP-side deduplication: re-opening a room re-sends the same 100 messages (harmless, clients display duplicates gracefully). XEP-0313 (MAM) was considered for dedup but adds ~50+ LOC for marginal benefit.

## Consequences

- Users always see the most recent 100 messages on join, providing immediate context.
- Re-opening a room re-sends the same 100 messages; clients handle this gracefully but it is not strictly clean.
- MAM-based dedup is explicitly deferred as low-value complexity.
- The 100-message window matches River's default; if River's `max_recent_messages` changes, this flag should be updated to match.
