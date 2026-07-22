# ADR-016: Content-hash echo suppression (replaces nickname-based suppression)

## Status

Superseded by [ADR-022](022-replay-dedup-and-echo-suppression-via-id-map-and-author-lookup.md)

## Context
The previous nickname/member_id-based echo suppression had two problems:

1. It suppressed the user's own messages during history replay (`--initial-messages 100`), creating "holes" where only replies to the user were visible.
2. It required discovering `member_id` via `riverctl member list` at join time (a subprocess call that could fail).

## Decision
Use content-hash comparison. `RiverSession._sent_hashes` is a dict mapping `legacy_id` → `set` of `hash(content)`.

- In `on_text()`: stash `hash(text)` before spawning the `riverctl send` subprocess. Discard if send fails.
- In `stream_from_river()`: replace the ~15-line nickname/member_id comparison with a single hash lookup — if `content_hash in session._sent_hashes`, discard it and continue. The hash is discarded on match so future identical content from other authors is not suppressed.

This supersedes the nickname-based approach from ADR-002.

## Consequences

- History replay messages are never suppressed (hashes are per-session).
- No subprocess call at join time.
- No fallback mode needed.
- ~35 lines removed, ~10 added.
- Edge case: after gateway restart, the first live echo is not suppressed (hash was from previous session) — a single message, harmless.
- Memory: `_sent_hashes` shrinks as echoes arrive; steady state 0–3 entries.
