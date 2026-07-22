# ADR-022: Replay de-duplication and echo suppression via `id_map` and author-lookup

Date: 2026-07-21

## Status

Accepted

Supersedes [ADR-016](016-content-hash-echo-suppression-replaces-nickname-based-suppression.md).

## Context

When riverjabber (re)starts the `riverctl message stream` subprocess for a
room, it passes `--initial-messages 100`, which replays the last 100
messages as fresh `type:"message"` events. The same happens on subprocess
crash and automatic reconnect (the `while True` loop in
`stream.handle_stream()`). Today, every replayed message is delivered to
the XMPP MUC again, flooding the chat with duplicates.

Separately, when the XMPP user sends a message via `RiverMUC.on_message()`, the
message is sent to River via `riverctl message send`, and River echoes it
back on the stream. Without suppression, the user sees their own message
twice — once from their XMPP client's local echo, once from the River
round-trip.

### Why ADR-016's content-hash approach is being superseded

ADR-016 introduced a content-hash set (`_sent_hashes`) to suppress echoes:
hash the message text before sending, and when the echo arrives, match
and drop. This has three fragility problems:

1. **Content collision.** Two distinct messages with identical text
   collapse to the same hash, causing a legitimate second message to be
   falsely suppressed.
2. **Lost on restart.** The `_sent_hashes` set is in-memory and
   per-session. After a gateway restart, the first echo of a message sent
   just before the restart is not suppressed.
3. **Content identity, not message identity.** Content hashing is a
   workaround for not having a stable message identifier. River provides
   one (`message_id`), and ADR-021 now threads it through. The workaround
   is no longer necessary.

### Why author-lookup alone is not sufficient

The user asked why we can't simply suppress by `author` — drop any stream
message whose `author` matches our own per-room author key. This is
strictly better than content-hash for the echo case, and we adopt it for
that narrow purpose. But author-lookup alone breaks edits and reactions
on our own messages:

- When someone reacts to our message, River re-emits it with `reactions`
  populated and `author` still ours. Author-suppression would drop the
  reaction update.
- When we edit our own message from XMPP, River emits a `type:"edit"`
  event with `author` ours. Author-suppression would drop the edit
  confirmation.

So author-lookup handles the echo race window (ADR-021, "In
`RiverMUC.on_message()`" — riverctl doesn't return the id at send time) but
cannot be the sole mechanism. `message_id`-based `id_map` lookup is the
primary, durable mechanism.

## Decision

Two complementary mechanisms, both identity-based (no content hashing):

### 1. Primary: `id_map` de-duplication (durable, survives restart)

After ADR-021 populates `id_map` by passing `legacy_msg_id=message_id` to
`send_text()`, every delivered River message has a row in slidge's
`id_map` table. On each incoming stream event, before delivering, query
`id_map` for this `(room, message_id)` pair. If a row exists, the message
was already delivered — skip it.

This survives restarts, reboots, and subprocess reconnects. It is the
durable de-duplication layer.

Additionally, maintain an in-memory `_seen_ids: dict[legacy_id,
set[message_id]]` per room as a fast-path cache. On each delivered
message, add its `message_id` to the room's set. On replay, check the
in-memory set first (O(1), no DB hit); if not found, fall through to the
`id_map` query. This avoids a SQLite read on every replayed message
during the common case of a subprocess reconnect within the same gateway
process lifetime.

### 2. Race-window fallback: author-lookup + silent archiving (in-memory, session-scoped)

There is a brief race window between `RiverMUC.on_message()` calling
`riverctl message send` and the echo arriving on the stream. During this
window, the message has a River-assigned `message_id` (River assigns it,
not us), but we don't know it yet (riverctl doesn't return it — see
ADR-021), so it's not in `id_map` or `_seen_ids`. Without a fallback, the
echo would be delivered as a new message.

The fallback has two parts:

**Identification (author-lookup):** record our own per-room `author`
key (the `MemberId` that appears in the `author` field of our messages
on the stream). When a `type:"message"` event arrives with
`author == our_author` and its `message_id` is not in `id_map` or
`_seen_ids`, it is the echo of a message we just sent.

**Handling (silent archiving, not suppression):** instead of dropping
the echo, call `part.send_text(content, legacy_msg_id=message_id,
archive_only=True)`. slidge archives the message in the MAM store with
the River `message_id` attached, but does **not** deliver it to the XMPP
client — no duplicate appears in the live chat. This uses slidge's
`archive_only` kwarg (`slidge/core/mixins/message_text.py:84-85`),
which is designed for exactly this purpose: "Do not send this message
to user, but store it in the archive."

The moment we see the same `message_id` again (on replay), the `id_map`
check takes over and the echo is skipped entirely (already archived).

**Why archive instead of suppress:** the XMPP client's own local echo
(from the user hitting send) is what the user sees in their chat
history. The River echo, if delivered, would create a duplicate.
Archiving it silently means the MAM archive stays complete — the user's
sent messages are in MAM for future catch-up — while the client never
sees the duplicate. This is better hygiene than dropping the echo
entirely, and costs only one extra kwarg (`archive_only=True`).

**BLOCKED: How we learn our own author key.** The original design
proposed learning our `MemberId` from the first echo that arrives after
we send a message. This is **fundamentally broken**: when we first join
a room and don't know our own `MemberId`, we cannot distinguish "this
incoming message is my echo" from "this incoming message is someone
else's" — that distinction *is* what we need the `MemberId` for. The
logic is circular. If another user's message arrives before our echo,
we would wrongly record their `MemberId` as ours, silently archiving
their messages and delivering our own echoes as duplicates.

Riverctl knows our `MemberId` (it stores our signing key in
`rooms.json`, and `MemberId = BLAKE3(verifying_key_bytes)` — see
`common/src/room_state/member.rs:714-723`), but does not expose it
through any subcommand. `riverctl room list` outputs only `name`,
`owner_key`, and `contract_key`. `riverctl member list` outputs all
members' `member_id` and `nickname` but does not flag which one is
"you."

We have requested an upstream riverctl improvement to expose our own
`MemberId` directly — specifically, a `self_member_id` field in
`riverctl room list --format json` output. This piggybacks on a call
riverjabber already makes (`RiverBookmarks.fill()` calls `riverctl
room list` on startup), so we get our `MemberId` for every room as a
side effect of an existing call, with zero extra subprocesses.

Ian Clarke (Freenet lead developer) has confirmed he will implement
this in `riverctl room list --format json` and cut a new riverctl
release (confirmed on the Freenet River development room on
2026-07-21). Once the new release ships, we upgrade riverctl and
verify `self_member_id` appears in the JSON output before updating
this ADR and implementing the echo-suppression fallback.

**Until the upstream change ships:** the author-lookup fallback is
**not functional on cold start**. We cannot identify our own echoes
without our `MemberId`, and we cannot learn it reliably from the
stream. The consequences are:

- The `id_map` de-dup (primary mechanism, section 1 above) works
  correctly regardless — it does not need our `MemberId`.
- On cold start, before we've learned our `MemberId`, our own
  freshly-sent messages echo back and appear as duplicates in the XMPP
  client. This is annoying but non-fatal: it self-corrects once the
  upstream fix ships and we can read our `MemberId` on startup.
- Replays of our own *old* messages on cold start are handled correctly
  by `id_map` (they're already there from prior deliveries), so the
  cold-start duplication is limited to *new* sends, not replays.

**Implementation note:** once the upstream fix is available, the
implementation is straightforward — read our `MemberId` during
`RiverBookmarks.fill()` (which already calls `riverctl room list`) and
store it as `self._own_author[legacy_id]` before any stream starts. No
crypto dependencies, no heuristics.

### 3. Bump `--initial-messages` from 100 to 500

With durable `id_map`-backed de-duplication, replaying 500 messages on
stream (re)start is safe — already-delivered messages are skipped via
`id_map`. The higher count covers longer offline periods without
flooding. Per-room configurability is deferred to a separate future ADR.

## Consequences

- **`_sent_hashes` is removed.** The content-hash set
  (`self.session._sent_hashes`) and all hash-based suppression logic in
  `stream.handle_stream()` (in `stream.py`) and `RiverMUC.on_message()`
  (in `__init__.py`) are deleted. They are replaced by `_seen_ids`
  (in-memory message_id set) and `_own_author` (per-room MemberId dict,
  populated from riverctl once the upstream fix ships).

- **Replay flooding is eliminated.** Restarting the gateway or
  reconnecting the stream no longer re-delivers messages already in the
  MAM archive. This works regardless of whether we know our own
  `MemberId` — `id_map` de-dup does not require it.

- **Echo suppression is blocked on upstream riverctl release.** The
  author-lookup + `archive_only` design is correct, but we cannot
  identify our own echoes without our own `MemberId`, and riverctl does
  not currently expose it. Ian Clarke has confirmed a `self_member_id`
  field will be added to `riverctl room list --format json` in an
  upcoming release (2026-07-21). Until we upgrade and verify,
  freshly-sent messages on cold start will appear as duplicates in the
  XMPP client. Non-fatal; self-corrects once we can read our `MemberId`
  on startup.

- **Echoes are silently archived, not dropped.** The River echo of a
  message we just sent is archived in slidge's MAM store via
  `archive_only=True` (not delivered to the XMPP client, so no duplicate
  in the live chat). This keeps the MAM archive complete: the user's sent
  messages are in MAM for future catch-up, even though the client's own
  local echo is what the user sees in scrollback. Costs one extra kwarg
  compared to dropping the echo; the benefit is a correct MAM archive.

- **Edits and reactions on our own messages are not suppressed.** Because
  the author-lookup fallback only applies to `type:"message"` events
  where `message_id` is unknown, and `type:"edit"` / reaction-update
  events are handled by their respective branches (ADR-023, ADR-024)
  which check `id_map` (where the original message's id is already
  recorded), our own edits and reactions surface correctly.

- **Cold-start edge case.** On a completely fresh session (no prior
  sends, `_own_author` not yet known), the XMPP user's freshly-sent
  messages will echo as duplicates until the upstream riverctl fix
  ships and we can read our `MemberId` on startup. This is the
  known limitation described in the "BLOCKED" section above.

- **Future improvement: upstream riverctl patch for `message_id` at
  send time.** Separately from the `MemberId` request above, if
  `riverctl message send` is patched to return the assigned
  `message_id` in its JSON output (currently a hardcoded
  `{"status":"success","message":"sent"}` — see
  `~/.local/gits/river/cli/src/commands/message.rs:163-166`), the
  `RiverMUC.on_message()` path could record the id into `_seen_ids` at send
  time, eliminating the race window and the need for author-lookup
  entirely. This is a second desirable upstream contribution to the
  river project; the `MemberId` request is the higher priority.

- **Why the River WebUI doesn't have this problem.** The WebUI uses
  optimistic local application: it signs the message locally
  (`AuthorizedMessageV1::with_signature()`), computes the `message_id`
  immediately (`MessageId(fast_hash(&self.signature.to_bytes()))` —
  `common/src/room_state/message.rs:824-825`), and applies the delta to
  local state *before* sending to the network
  (`ui/src/components/conversation.rs:1772-1805`). When the network echo
  arrives via subscription, the message is already in local state and
  the CRDT's `apply_delta` deduplicates it naturally — no echo to
  suppress. riverjabber cannot use this approach because it shells out
  to `riverctl message send` as a subprocess, which signs, sends, and
  returns a static success string with no id. The first time riverjabber
  sees the message is when it arrives on the stream. This architectural
  difference is why we need the author-lookup fallback — it is the
  correct pragmatic choice for a subprocess-based bridge that cannot
  sign locally.

## References

- Supersedes [ADR-016](016-content-hash-echo-suppression-replaces-nickname-based-suppression.md)
- Depends on [ADR-021](021-message-identity-via-river-message-id.md)
  (populates `id_map`)
- slidge `id_map` store — `slidge.sqlite`, populated when `legacy_msg_id`
  is passed to `send_text()`
- slidge `send_text(..., archive_only=True)` —
  `slidge/core/mixins/message_text.py:84-85` ("Do not send this message
  to user, but store it in the archive")
- riverctl `message send` source (no id in output) —
  `~/.local/gits/river/cli/src/commands/message.rs:163-166`
