# Architecture Decision Records

This directory contains design decisions for riverjabber, formatted as
ADRs (Architecture Decision Records). Each file documents a single
decision with its context, rationale, and consequences.

## Index

| # | Decision | Status |
|---|----------|--------|
| [001](001-single-user-local-only-gateway.md) | Single-user local-only gateway | Accepted |
| [002](002-nickname-derived-from-xmpp-username.md) | Nickname derived from XMPP username | Accepted |
| [003](003-local-user-is-admin-owner-of-every-muc.md) | Local user is admin/owner of every MUC | Accepted |
| [004](004-room-leave-is-explicit-via-leave-group-command-only.md) | Room leave is explicit via leave-group command | Accepted |
| [005](005-no-hardcoded-nicknames.md) | No hardcoded nicknames | Accepted |
| [006](006-on-demand-riverctl-room-list-not-cached.md) | On-demand riverctl room list, not cached | Accepted |
| [007](007-no-attachments-avatars-or-typing-indicators-for-now.md) | No attachments, avatars, or typing indicators | Accepted |
| [008](008-standalone-process-not-a-prosody-module.md) | Standalone process, not a Prosody module | Accepted |
| [009](009-separate-data-directories-for-riverctl-and-slidge.md) | Separate data directories for riverctl and slidge | Accepted |
| [010](010-proper-python-package.md) | Proper Python package | Accepted |
| [011](011-in-memory-participant-cache-bypass-slidge-participant-db.md) | In-memory participant cache (bypass slidge's DB) | Accepted |
| [012](012-xmpp-links-for-room-joining-no-iq-privileges-required.md) | xmpp: links for room joining (no IQ privileges) | Accepted |
| [013](013-history-fill-on-room-join-via-initial-messages-100.md) | History fill on room join (--initial-messages 100) | Accepted |
| [014](014-reply-to-rendering-via-quote-prefix.md) | Reply-to rendering via "> " quote prefix | Accepted |
| [015](015-block-1-to-1-contact-creation-to-prevent-room-name-corruption.md) | Block 1:1 contact creation to prevent room name corruption | Accepted |
| [016](016-content-hash-echo-suppression-replaces-nickname-based-suppression.md) | Content-hash echo suppression (supersedes nickname-based) | Accepted |
| [017](017-improved-rooms-command-output-with-clickable-join-links.md) | Improved rooms command output with clickable join links | Accepted |
| [018](018-test-suite-with-pure-function-extraction.md) | Test suite with pure-function extraction | Accepted |
| [019](019-slidge-0.4.0-compatibility.md) | Slidge 0.4.0 compatibility | Accepted |
| [020](020-slidge-0.4.1-bump-and-on-leave-fix.md) | Slidge 0.4.1 bump and on_leave fix | Accepted |
| [021](021-message-identity-via-river-message-id.md) | Message identity via River `message_id` | Accepted |
| [022](022-replay-dedup-and-echo-suppression-via-id-map-and-author-lookup.md) | Replay de-dup and echo suppression via `id_map` and author-lookup | Accepted |
| [023](023-message-edit-bridging-via-xep-0308.md) | Message edit bridging via XEP-0308 | Accepted |
| [024](024-emoji-reactions-bridging-via-xep-0444.md) | Emoji reactions bridging via XEP-0444 | Accepted |
| [025](025-direct-message-bridging-via-in-room-dms.md) | Direct Message (DM) bridging via River in-room DMs | Proposed |
| [026](026-message-send-dash-hardening-via-double-dash.md) | Extract outgoing riverctl wrappers into `riverctl.py` (with `--` hardening for `message send`) | Accepted |

## Superseded decisions

- [ADR-016](016-content-hash-echo-suppression-replaces-nickname-based-suppression.md)
  supersedes the nickname-based echo suppression originally described
  in [ADR-002](002-nickname-derived-from-xmpp-username.md).
- [ADR-022](022-replay-dedup-and-echo-suppression-via-id-map-and-author-lookup.md)
  supersedes [ADR-016](016-content-hash-echo-suppression-replaces-nickname-based-suppression.md).
  Content-hash echo suppression is replaced by `message_id`-based
  `id_map` de-duplication (durable) plus author-lookup (race-window
  fallback), now that River's `message_id` is threaded through the
  pipeline ([ADR-021](021-message-identity-via-river-message-id.md)).
