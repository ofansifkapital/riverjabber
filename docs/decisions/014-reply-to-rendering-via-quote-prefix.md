# ADR-014: Reply-to rendering via "> " quote prefix

## Status
Accepted

## Context
River messages can include a `reply_to` field referencing an earlier message. XMPP has XEPs for message replies (XEP-0461) and reactions (XEP-0444), but client support is spotty and inconsistent. A simpler, universally understood rendering is needed.

## Decision
When a River message includes a `reply_to` field, the gateway prepends the replied-to text with `> ` markers and a double newline before the message body:

```
> {reply_to.preview}

{content}
```

This is simple and client-agnostic, avoiding XEP-0461 (message replies/fastening) or XEP-0444 (message reactions) which have spotty client support. The `> ` convention is universally understood and styled by some clients automatically.

The `reply_to.preview` may have newlines stripped by `riverctl` (single-line preview). Implemented in `stream_from_river()` — 4 lines, no new state.

## Consequences

- Reply context is visible in every XMPP client, regardless of XEP support.
- The rendering is not semantically structured, so clients cannot treat it as a real reply (no threading, no collapsibility).
- Only a single-line preview of the replied-to message is shown, not the full original.
- The implementation is minimal (4 lines, no new state), keeping the stream path simple.
