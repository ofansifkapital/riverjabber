# ADR-007: No attachments, avatars, or typing indicators (for now)

## Status
Accepted

## Context
River supports file attachments and reactions. Bridging these to XMPP requires implementing XEPs that are nontrivial and have spotty client support. The initial gateway scope is text chat only.

## Decision
Attachments, avatars, and typing indicators are not bridged to XMPP in the current version.

Future work may include:

- Message attachments (XEP-0367).
- Message reactions (XEP-0444).
- Typing indicators (XEP-0085).

The `riverctl` JSONL output format includes fields for reactions and edits, so the data path exists; it just needs bridge code.

## Consequences

- Users cannot send or receive files, reactions, or typing notifications through the gateway.
- The JSONL stream already carries the relevant fields, so adding these features later is a bridge-code problem, not a data-format problem.
- Scope is intentionally limited to reduce complexity and risk in the initial release.
