# ADR-021: Message identity via River `message_id`

Date: 2026-07-21

## Status

Accepted

## Context

River assigns every message a stable, unique `message_id` (a signature-derived
i64, e.g. `"1571083066883263764"`). The `riverctl message stream --format json`
JSONL output carries this field on every event:

```json
{"type":"message","message_id":"1571083066883263764","author":"XZH7MX7W",
 "content":"...","edited":false,"reactions":{},...}
```

The same id is used by `riverctl message edit`, `riverctl message react`, and
`riverctl message unreact` to target the message being modified:

```
riverctl message edit   <room> <message_id> <new-content>
riverctl message react  <room> <message_id> <emoji>
riverctl message unreact <room> <message_id> <emoji>
```

Until now, riverjabber has discarded this field entirely.
`stream_from_river()` reads only `author`, `nickname`, `content`, and
`reply_to` from the JSONL line; `message_id`, `edited`, `reactions`, and
`type` are ignored. As a result:

- slidge's `id_map` table (legacy_msg_id ↔ XMPP stanza-id) is never
  populated, because `part.send_text()` is called without a
  `legacy_msg_id` argument.
- The MAM archive has no River-side identifier attached to archived
  messages.
- De-duplication, message edits (XEP-0308), and emoji reactions
  (XEP-0444) all require a stable legacy-side message identifier to
  function — slidge's `correct()`, `react()`, and `retract()` methods all
  take `legacy_msg_id` as their first argument and use `id_map` to look up
  the corresponding XMPP stanza-id.

This is the root cause behind three separate limitations the user has
identified: replay flooding on riverctl restart, lost message edits, and
lost emoji reactions. All three share the same fix: stop discarding
`message_id`.

## Decision

Thread the River `message_id` through the pipeline as slidge's
`legacy_msg_id`. Specifically:

1. **In `stream_from_river()`**, read `data["message_id"]` from every
   JSONL event and pass it as the `legacy_msg_id` positional argument to
   `part.send_text()`:

   ```python
   message_id = str(data["message_id"])
   part.send_text(content, legacy_msg_id=message_id, when=timestamp)
   ```

   After this change, slidge automatically:
   - Writes the `legacy_msg_id → stanza-id` mapping into `id_map`.
   - Archives the message in the MAM store with the River message_id
     attached.
   - Enables the read-marker pathway (XEP-0333): slidge's `on_read()`
     handler can now translate XMPP stanza-ids to River message_ids.
     River does not currently have a read-receipt concept, so we do not
     forward markers anywhere — but the plumbing is in place if River
     ever adds one.

2. **In `on_message()`** (XMPP → River), the situation is asymmetric:
   `riverctl message send` does **not** return the assigned `message_id`
   in its output (verified by reading `cli/src/commands/message.rs:163-166`
   in the river source — the JSON output is a hardcoded
   `{"status":"success","message":"sent"}` with no id field). So we
   cannot record the id at send time. The echo-suppression implication is
   handled separately in ADR-022.

3. **No new database.** We do not create a riverjabber-owned SQLite store.
   We populate slidge's existing `id_map` and MAM archive, which already
   live in `~/.local/share/riverjabber/slidge/slidge.sqlite`. The dedup
   query is a read against this existing store.

4. **The `type` field is now read.** Every JSONL line carries a `type`
   (`"message"`, `"edit"`, `"delete"`). Branching on `type` in
   `stream_from_river()` is the foundation for ADR-023 (edits) and the
   delete handling deferred to future work. ADR-021 itself only handles
   `type:"message"`; unknown types are logged and passed through as
   messages for forward-compatibility (per riverctl's README: "Bridges
   should key off `type` and tolerate unknown future types").

## Consequences

- **slidge's `id_map` table becomes the source of truth** for "has this
  River message already been delivered to the XMPP client?" This is a
  durable, restart-surviving store — exactly what de-duplication needs
  (ADR-022).

- **No user-visible behavior change from ADR-021 alone.** Messages are
  still delivered the same way; the only difference is that slidge now
  records their River message_id internally. This makes ADR-021 safe to
  implement and test in isolation: verify `id_map` rows appear in
  `slidge.sqlite` after a message round-trip.

- **Enables ADR-022** (de-duplication against `id_map` + author-lookup
  echo suppression), **ADR-023** (edits via `part.correct()`), and
  **ADR-024** (reactions via `part.react()`). None of these are possible
  without this change.

- **`legacy_msg_id` is a string.** River message_ids are BLAKE3 hashes
  of Ed25519 signature bytes (`MessageId(fast_hash(&self.signature.
  to_bytes()))` — `common/src/room_state/message.rs:824-825`), serialized
  as signed `i64` in the JSONL output. Roughly half will be negative
  (high bit of the `u64` hash set, reinterpreted as `i64`). We pass them
  as `str(message_id)` to slidge, which accepts `str` for
  `legacy_msg_id` throughout its API. They are **not** timestamps.

- **Future upstream riverctl improvement.** If `riverctl message send`
  is ever patched to return the assigned `message_id` in its JSON output,
  `on_message()` could record the id at send time, eliminating the
  echo-suppression race window entirely (see ADR-022, "Race window"
  section). This is noted as a desirable upstream contribution but is
  not a dependency for the current design.

## References

- slidge `LegacyParticipant.send_text(body, legacy_msg_id=...)` —
  `slidge/core/mixins/message_text.py:48`
- slidge `id_map` store — populates when `legacy_msg_id` is passed to
  `send_text()`
- riverctl `message send` source (no id in output) —
  `~/.local/gits/river/cli/src/commands/message.rs:163-166`
- riverctl `message stream` JSONL `type` field —
  `~/.local/gits/river/cli/README.md` ("event types" table)
- Supersedes the content-hash approach's underlying assumption (ADR-016
  assumed no stable id existed; it did, we just weren't reading it)
