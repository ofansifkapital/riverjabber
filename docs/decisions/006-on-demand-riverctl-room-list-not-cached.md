# ADR-006: On-demand riverctl room list, not cached

## Status
Accepted

## Context
Each room interaction (send, receive, join, info) needs the case-sensitive owner key for a room. The only source for this is `riverctl room list`, which produces mixed-case keys. A caching strategy could reduce subprocess spawns, but adds invalidation complexity.

## Decision
`get_real_owner_key()` runs `riverctl room list` for every room interaction (send, receive, join, info). This is a subprocess spawn (~50ms per call). With 1–3 rooms and intermittent message bursts, this overhead is acceptable.

If scaling to many rooms, a polling-based cache with invalidation on leave/join should be added. A future optimization would be to store the case-sensitive key alongside the lowercased version in the slidge DB at join time.

## Consequences

- No cache invalidation bugs are possible because there is no cache.
- Latency is predictable (~50ms per room interaction) but nonzero.
- Scaling to many rooms or high message rates would make the per-call subprocess cost prohibitive.
- A DB-side optimization is identified but not yet implemented; it remains future work.
