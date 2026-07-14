# ADR-012: xmpp: links for room joining (no IQ privileges required)

Date: 2026-06-04

## Status
Accepted

## Context
slidge's `add_to_bookmarks()` pushes MUC bookmarks via XEP-0402 PubSub, but this requires IQ privileges (XEP-0356) not configured in our Prosody setup. Without these, clients are never notified about new rooms. Users had no reliable way to discover or join newly created rooms.

## Decision
`CmdJoin._do_join()` returns a clickable `xmpp:` link (`xmpp:<owner_key_lower>@riverjabber.localhost?join`) in the success message. Clicking this opens the room as a proper group chat, triggering `fill_participants()` and the stream listener.

`add_to_bookmarks()` is still called as a best-effort fallback. This also solves pre-existing rooms that need re-joining after a fresh install.

## Consequences

- Room joining works without requiring XEP-0356 privileged IQs on the Prosody side.
- Users get an explicit, clickable link they can use immediately.
- Bookmarks may still be pushed, but they are not relied upon for discovery.
- Pre-existing rooms (from before a reinstall) can be re-joined by re-running the join command.
- The link format is client-agnostic: Gajim renders it as a clickable link; Profanity users can use the lowercased key directly.
