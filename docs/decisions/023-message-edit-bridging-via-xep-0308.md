# ADR-023: Message edit bridging via XEP-0308 (Last Message Correction)

Date: 2026-07-21

## Status

Accepted

## Context

River supports message editing. When a message is edited, `riverctl
message stream --format json` emits a JSONL event with `type:"edit"`,
carrying the same `message_id` as the original message but with the new
`content` and `edited:true`:

```json
{"type":"edit","message_id":"1571083066883263764","author":"XZH7MX7W",
 "content":"corrected text","edited":true,...}
```

Until now, riverjabber has ignored the `type` field entirely and treated
every JSONL line as a new message. This means edits from the River side
appear in XMPP as brand-new messages rather than in-place corrections —
the user sees the original message followed by a separate message with
the corrected text, with no indication that the second replaces the
first.

XMPP has a native protocol for this: XEP-0308 (Last Message Correction).
A client sends a new message stanza with a `<replace id="..."/>` child
pointing at the original message's stanza-id, and the receiving client
inline-edits the original message. Gajim, Conversations, and jabber.el
all support XEP-0308.

Despite the name "Last Message Correction," the protocol itself does
not enforce that only the most recent message can be corrected — the
`<replace id>` can target any previous message by stanza-id. The "Last"
in the name is historical (the spec was written in 2010 for the "fix a
typo you just made" use case). River allows editing any of your own
messages with no time limit (confirmed by Ian Clarke, 2026-07-21), and
XEP-0308 supports this: the receiving side applies the correction to
whatever message matches the `replace` id, regardless of age.

slidge 0.4.1 exposes this via `LegacyParticipant.correct(legacy_msg_id,
new_text)` (in `slidge/core/mixins/message_text.py:120`). It looks up the
XMPP stanza-id via `id_map`, sets the `<replace/>` element, and sends the
correction stanza. It has no "last message" check — it will correct any
`legacy_msg_id` in `id_map`. The `legacy_msg_id` argument is the River
`message_id` — which, after ADR-021, is what we pass to `send_text()` on
the original delivery, so `id_map` has the mapping.

### Outgoing edits (XMPP → River)

The XMPP user editing their own message in the XMPP client triggers
slidge's `on_message()` with `message.replace` set to the original
message's XMPP id. slidge's dispatcher translates this to a `replace`
parameter passed to `on_message()` (visible as `XMPPTextMessage.replace`
in `slidge/util/types.py:324`). The gateway can then call `riverctl
message edit <room> <message_id> <new_content>` to propagate the edit to
River.

### Deletes

River also has `type:"delete"` events and `riverctl message delete`.
XEP-0424 (Message Retraction) is the XMPP equivalent, and slidge has
`LegacyParticipant.retract(legacy_msg_id)`. However, retraction is a
stronger semantic statement than "message disappeared" — some clients
show a tombstone ("this message was retracted"). Per user decision
(2026-07-21 discussion), deletes are **not bridged in this ADR**. They
are noted as future work.

## Decision

### 1. Incoming edits (River → XMPP)

In `stream.handle_stream()` (in `stream.py`), branch on `data["type"]`:

- `type == "message"` → existing path: `part.send_text(content,
  legacy_msg_id=message_id, ...)` (after ADR-021/022 de-dup checks).
- `type == "edit"` → `part.correct(message_id, content)` — slidge looks
  up the stanza-id via `id_map` and sends a XEP-0308 correction stanza.
- `type == "delete"` → log and skip (future work).
- Unknown `type` → log a warning and pass through as a message, per
  riverctl's forward-compatibility guidance ("Bridges should key off
  `type` and tolerate unknown future types").

The `part.correct()` call requires that the original message was
previously delivered with `legacy_msg_id=message_id` so that `id_map`
has the mapping. If the original message predates the gateway's
`id_map` population (sent before ADR-021 was deployed), `part.correct()`
will fail to find a stanza-id and slidge will fall back to using the
`legacy_msg_id` as the stanza-id — the correction will likely not render
in-place on old clients. This is an acceptable degradation for
pre-existing history.

### 2. Outgoing edits (XMPP → River)

In `RiverMUC.on_message()` (in `__init__.py`), check `message.replace` (a string containing the
original message's XMPP stanza-id, or `None` for a non-edit message). If
set, translate it to a River `message_id` and call `riverctl message
edit`:

- slidge's dispatcher translates the XMPP `replace` id to a
  `legacy_msg_id` before calling `on_message()` — we receive
  `message.replace` as the **legacy** id (the River `message_id`), not
  the XMPP stanza-id, because slidge's `_xmpp_msg_id_to_legacy()` is
  called in `__get_replace()` (`slidge/core/dispatcher/message/
  message.py:174-183`).
- So `message.replace` is already the River `message_id`. We call:

  ```
  riverctl message edit <room> <message.replace> <message.body>
  ```

If `message.replace` is `None`, this is a normal new message — the
existing `riverctl message send` path is unchanged.

### 3. Edits to our own messages (the echo case)

When we edit our own message from XMPP, River emits a `type:"edit"`
event with `author == our_author`. ADR-022's author-lookup fallback only
applies to `type:"message"` events, so the edit event is **not**
suppressed — it flows into the `type == "edit"` branch and
`part.correct()` is called. This confirms the edit to the XMPP client
(the client sees its own correction echoed back as a correction stanza,
which is correct XEP-0308 behavior).

## Consequences

- **River-side edits now render in-place in XMPP clients** that support
  XEP-0308 (Gajim, Conversations, jabber.el), instead of appearing as
  separate new messages.

- **XMPP-side edits now propagate to River** via `riverctl message edit`.

- **Asymmetry between receiving and sending edits.** River → XMPP edits
  work for any message regardless of age (the XEP-0308 `<replace id>`
  targets any stanza-id, slidge's `correct()` has no "last" check, and
  jabber.el's receiving side applies corrections to any matching message
  in its DB). XMPP → River edits are limited by the XMPP client's UI:
  jabber.el's `jabber-correct-last-message` command (`C-c C-e`) only
  lets you correct your most recently sent message (it walks backward to
  find the last `:local` message). This is a client UI limitation, not a
  protocol or gateway limitation — `riverctl message edit` accepts any
  `message_id`, and riverjabber's `RiverMUC.on_message()` will forward any
  `message.replace` it receives. A client that supports correcting older
  messages would work without gateway changes.

- **Depends on ADR-021** (`id_map` population) and **ADR-022** (de-dup,
  so that the original message is in `id_map` and `part.correct()` can
  find its stanza-id). Implementing ADR-023 before ADR-021/022 would
  result in edits that fail to render in-place because `id_map` is empty.

- **Pre-existing history edits are degraded.** Messages delivered before
  ADR-021 was deployed have no `id_map` entry. Edits to those messages
  will not render in-place. This is acceptable — it only affects the
  transition period.

- **Deletes are not handled.** `type:"delete"` events are logged and
  dropped. Future work may bridge these to XEP-0424 retraction via
  `part.retract()`, but the user has decided to defer this.

## References

- Depends on [ADR-021](021-message-identity-via-river-message-id.md)
  (`id_map` population)
- Depends on [ADR-022](022-replay-dedup-and-echo-suppression-via-id-map-and-author-lookup.md)
  (de-dup, so original messages are in `id_map`)
- slidge `LegacyParticipant.correct()` —
  `slidge/core/mixins/message_text.py:120`
- slidge `__get_replace()` (translates XMPP replace id to legacy id) —
  `slidge/core/dispatcher/message/message.py:174-183`
- `XMPPTextMessage.replace` field — `slidge/util/types.py:324`
- riverctl `message edit` subcommand —
  `~/.local/gits/river/cli/src/commands/message.rs:428-444`
- XEP-0308: Last Message Correction — https://xmpp.org/extensions/xep-0308.html
