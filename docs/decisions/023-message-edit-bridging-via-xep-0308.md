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

In `RiverMUC.on_message()` (in `__init__.py`), check `message.replace` (a string containing the original message's legacy id, or `None` for a non-edit message). If set, call `riverctl message edit`:

- slidge's dispatcher calls `__get_replace()` which calls
  `_xmpp_msg_id_to_legacy()` to translate the XMPP `replace` id to the
  legacy `message_id` via `id_map.GroupMessagesOrigin`. The translated
  value is passed as `message.replace` to `on_message()`.
- **Critical caveat:** this translation only works if `id_map` has been
  populated. See §2a below for why the naive approach fails and how we
  work around it.
- If `message.replace` is `None`, this is a normal new message — the
  existing `riverctl message send` path is unchanged.
- **Negative message_ids:** River uses signed i64 IDs, so roughly half
  are negative (e.g. `-8205672813333549473`). clap (riverctl's CLI
  parser) interprets a leading `-` as a flag prefix. We insert `--`
  before the positional args so clap treats them as values. The
  `--format json` global arg must come before `--` (everything after
  `--` is positional).

### 2a. Populating id_map for user-sent messages

**The problem:** slidge's dispatcher populates `id_map` (via
`set_origin()` and `set_msg()`) only when `on_message()` returns a
non-None `legacy_msg_id`. But `riverctl message send` does not output
the message_id — it prints `{"status":"success","message":"sent"}`.
So `on_message()` returns `None`, and the dispatcher skips `id_map`
population entirely. When the user later edits the message, the
dispatcher's `_xmpp_msg_id_to_legacy()` queries the empty
`GroupMessagesOrigin` table, finds nothing, and falls back to
returning the raw XMPP stanza id (e.g. `emacs-msg-1784753748.752764`).
The gateway then calls `riverctl message edit <room> emacs-msg-...`,
which riverctl rejects as an invalid message_id.

**The fix:** The River message_id arrives asynchronously via the
stream echo (the same mechanism ADR-022's echo suppression handles).
We populate `id_map` at that point, using the XMPP stanza id stashed
by `echo()`:

1. **`RiverMUC.echo()` override** (`__init__.py`): The dispatcher
   calls `echo(msg, legacy_msg_id)` after `on_message()` returns.
   `msg.get_id()` is the XMPP stanza id (e.g.
   `emacs-msg-1784753748.752764`). We stash it in a per-room
   `deque` (`session._pending_xmpp_ids`), then call `super().echo()`.

   **Filtering:** The dispatcher calls `echo()` for *every* outgoing
   MUC message, not just real text messages. We must only stash ids
   for messages that will produce a River echo event (i.e.,
   `type:"message"` with our author). Two cases are filtered out:

   - **Correction messages** (`<replace/>` present): Edit echoes
     come back as `type:"edit"` via the stream, which takes the edit
     branch and never reaches the echo suppression path that pops
     the queue. Stashing these would leave orphaned entries.
   - **Chat-state notifications** (no `<body/>`): jabber.el sends
     `<active xmlns="http://jabber.org/protocol/chatstates"/>`
     typing indicators with no body. The dispatcher calls `echo()`
     for these, but `__dispatch_msg` returns `None` without calling
     `on_message()` — no River echo event comes back. Stashing these
     would misalign the FIFO queue and cause subsequent normal
     messages to pop the wrong XMPP id.

   The guard is: `if xmpp_id and not is_correction and has_body:`.

2. **Echo suppression path** (`stream.py`): When the echo event
   arrives via the stream with the real River `message_id`, we pop
   the stashed XMPP id from the queue and call
   `id_map.set_origin(orm, room_id, river_msg_id, xmpp_id)` to
   populate the mapping. Now `_xmpp_msg_id_to_legacy()` can translate
   the XMPP replace id to the River message_id for outgoing edits.

The `deque` has `maxlen=50` to bound memory. It assumes echoes arrive
in order (FIFO), which is reasonable for a single room. If the echo
event arrives before `echo()` stashes the id (impossible — `echo()` is
called synchronously by the dispatcher before the stream can deliver
the echo), or if the queue is empty (e.g. the message was sent before
the gateway started), `id_map` is not populated and the edit will fail
with a warning log. This is an acceptable degradation for edge cases.

### 3. Edits to our own messages (the echo case)

When we edit our own message from XMPP, River emits a `type:"edit"`
event with `author == our_author`. ADR-022's author-lookup fallback only
applies to `type:"message"` events, so the edit event is **not**
suppressed — it flows into the `type == "edit"` branch and
`part.correct()` is called. This confirms the edit to the XMPP client
(the client sees its own correction echoed back as a correction stanza,
which is correct XEP-0308 behavior). This was verified in dispVM
testing on 2026-07-23.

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

- **Depends on ADR-021** (`id_map` population for incoming messages
  via `legacy_msg_id` in `send_text()`) and **ADR-022** (de-dup +
  echo suppression, so that the original message is in MAM and the
  echo suppression path can populate `id_map` for user-sent messages).
  The outgoing edit path additionally depends on the `echo()` override
  + echo suppression `id_map.set_origin()` mechanism described in
  §2a, because `riverctl message send` does not return the message_id
  synchronously.

- **Pre-existing history edits are degraded.** Messages delivered before
  ADR-021 was deployed have no `id_map` entry. Edits to those messages
  will not render in-place. This is acceptable — it only affects the
  transition period.

- **Deletes are not handled.** `type:"delete"` events are logged and
  dropped. Future work may bridge these to XEP-0424 retraction via
  `part.retract()`, but the user has decided to defer this.

## Known limitations (observed in production testing, 2026-07-22/23)

### jabber.el "rejected correction" warning on outgoing edits

When the user edits a message from jabber.el, the full round-trip is:
jabber.el sends `<replace>` → gateway calls `riverctl message edit` →
River echoes `type:"edit"` → gateway bridges it as `part.correct()` →
sends a `<replace>` correction stanza back to jabber.el.

jabber.el **rejects** this echo correction with the message:

```
XEP-0308: rejected correction from <room>/<participant> for message by <room>/<user>
```

This happens because the echo correction comes from the MUC participant
JID (`user.HASH`) while jabber.el's XEP-0308 implementation checks that
the correction sender matches the original message sender (`user`). The
edit itself works — River applies it, jabber.el shows "(edited)". The
rejection only affects the redundant echo stanza. This is a jabber.el
client-side strictness, not a gateway bug. Suppressing the echo
correction for own-author edits would break multi-client scenarios
where a second XMPP client needs to see the correction.

### First incoming edit after reconnect/redeploy may be skipped

When the stream reconnects (e.g. after a gateway restart or redeploy),
`--initial-messages 500` replays recent messages. If a message was
edited while the gateway was down, the replay delivers its current
state as `type:"message"` with `edited:true`, which gets added to
`_seen_ids`. When the real-time `type:"edit"` event arrives for the
same `message_id`, it is skipped by de-dup. This only affects the
transition window during reconnect. The edited *content* is still
delivered (as a `type:"message"`), just not as an in-place correction.

## References

- Depends on [ADR-021](021-message-identity-via-river-message-id.md)
  (`id_map` population)
- Depends on [ADR-022](022-replay-dedup-and-echo-suppression-via-id-map-and-author-lookup.md)
  (de-dup, so original messages are in `id_map`)
- slidge `LegacyParticipant.correct()` —
  `slidge/core/mixins/message_text.py:120`
- slidge `__get_replace()` (translates XMPP replace id to legacy id) —
  `slidge/core/dispatcher/message/message.py:174-183`
- slidge `_xmpp_msg_id_to_legacy()` (queries `id_map`, falls back to
  raw XMPP id) — `slidge/core/dispatcher/util.py:82-95`
- slidge `IdMapStore.set_origin()` — `slidge/db/store.py:160-169`
- slidge `RiverMUC.echo()` (overridden to stash XMPP stanza id) —
  `slidge/group/room.py:656-676`
- slidge dispatcher `id_map` population (skipped when `on_message()`
  returns `None`) — `slidge/core/dispatcher/message/message.py:120-148`
- `XMPPTextMessage.replace` field — `slidge/util/types.py:324`
- riverctl `message edit` subcommand —
  `~/.local/gits/river/cli/src/commands/message.rs:428-444`
- XEP-0308: Last Message Correction — https://xmpp.org/extensions/xep-0308.html
