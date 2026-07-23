# ADR-024: Emoji reactions bridging via XEP-0444 (both directions)

Date: 2026-07-21 (original), revised 2026-07-23

## Status

Accepted

## Context

River supports emoji reactions on messages. The `riverctl message stream
--format json` JSONL output carries reactions via **two mechanisms**:

1. **`reactions` field on `type:"message"` and `type:"edit"` events:** a
   map of `{emoji: count}` representing the *snapshot* of reactions at
   the time the message was emitted. An empty `{}` means no reactions.
   This field is always present on message/edit events (verified in
   production logs, 2026-07-23).

2. **`type:"reaction"` event (dedicated):** a separate event type emitted
   by riverctl when reactions on an already-streamed message *change*
   (someone adds or removes a reaction). It carries the **current full
   state** of reactions on the message, not a delta:

```json
{"type":"reaction","message_id":"-2311647350182800868",
 "author":"MAOKOLK5","nickname":"mynickname",
 "reactions":{"👍":1},
 "room":"JCAh8UePoF7xWtEtDG2Q4kPx4G8n1qdzao6qdsxbEXhL",
 "timestamp":"2026-07-23T10:02:25.731+00:00"}
```

Key properties of the `type:"reaction"` event (verified in production,
2026-07-23):

- **`author` is the message author, not the reactor.** When user A
  reacts to user B's message, the `type:"reaction"` event carries
  `author: B` (the message author) and `nickname: B's nickname`. The
  reactor's identity is not exposed in the stream JSON — River only
  reports *which message* was reacted to and *what* the current reaction
  set is. Internally, River's contract state stores per-reactor
  identities (`HashMap<String, Vec<MemberId>>` — each emoji maps to a
  list of MemberIds), and the River webUI uses this to show reactor
  nicknames on hover (e.g. "ofansifkapital-xmpp, Ian"). However,
  riverctl's stream JSON output deliberately strips this to just counts
  (`api.rs:4118`: `v.len()` discards the `Vec<MemberId>`), so the
  gateway has no access to reactor identities. This is a riverctl output
  limitation, not a River protocol limitation — a future riverctl version
  could expose per-reactor data, which would enable richer display in
  the gateway (e.g. per-reactor puppeting or tooltip-style attribution).
- **No `content` field.** Reaction events carry no message text.
- **`reactions` is the full current state.** When the last reaction is
  removed, `reactions` is `{}`.
- **No re-emission during initial replay.** riverctl seeds a reactions
  fingerprint for every initially-shown message
  (`subscribe_and_stream`, `api.rs:4910–4913`), so reactions already
  present at stream start are *not* re-emitted as `type:"reaction"`
  events. Only changes *after* the stream started produce them. This
  means no reaction-stanza flood on reconnect.

`reactions` is a map of `{emoji: count}` — the emoji is a Unicode
character, and the count is the number of distinct River users who
reacted with that emoji. XEP-0444 reactions are a *set of emojis from
one XMPP entity*, with no count concept. There is no way to represent
"3 people reacted with 👍" in a single XEP-0444 stanza.

**How other slidge-based gateways display counts.** Matridge (Matrix →
XMPP) shows reaction counts in jabber.el (e.g. `2⬆️  1👎️`). It achieves
this not through any count field in XEP-0444, but by sending **one
reaction stanza per reactor**: each Matrix user's reaction is sent from
that user's own slidge participant (`get_participant_by_legacy_id(
event.sender)` → `participant.react(msg_id, [emoji])`). jabber.el counts
distinct sender JIDs per emoji and displays the number. This requires
per-reactor identity, which Matrix exposes in its reaction events.

riverjabber cannot use this approach for two reasons:

1. **riverctl does not expose reactor identity.** The `type:"reaction"`
   event carries only the message author, not the reactor (see above).
   River's internal state tracks `Vec<MemberId>` per emoji, but
   riverctl's stream JSON strips this to just counts. Without knowing
   *who* reacted, we cannot send a stanza from the reactor's participant.

2. **ADR-011's in-memory participant model.** Even if riverctl exposed
   reactor identities, per-reactor reaction stanzas would require
   creating participants for every reactor (not just message authors),
   which expands the participant set beyond what ADR-011 envisioned.

If a future riverctl version exposes per-reactor MemberIds in the
stream JSON, the gateway could adopt matridge's approach and display
counts. Until then, the aggregate display model (emoji set only, no
counts) is the best we can do.

Until now, riverjabber discards reactions entirely. The `type:"reaction"`
event hits the "unknown stream event type" warning and is silently
dropped by de-dup (the `message_id` is already in `_seen_ids`). The
`reactions` field on `type:"message"` events is never read. Conversely,
the XMPP user cannot react to messages from their XMPP client and have
the reaction propagate to River, because the gateway does not override
slidge's `on_react()` handler.

XMPP has a native protocol for reactions: XEP-0444 (Message Reactions).
Gajim, Conversations, and jabber.el all support it. slidge 0.4.1 exposes
both directions:

- **River → XMPP:** `LegacyParticipant.react(legacy_msg_id, emojis)`
  (`slidge/core/mixins/message_text.py:171`). Sends a XEP-0444 reactions
  stanza with the given emoji set, looking up the XMPP stanza-id via
  `id_map` (`_legacy_to_xmpp()` → `id_map.get_xmpp()` → `GroupMessages`
  table). Falls back to using the `legacy_msg_id` itself as the
  stanza-id if `id_map` has no entry.
- **XMPP → River:** `async def on_react(self, legacy_msg_id, emojis,
  thread)` on `LegacyMUC` (`slidge/core/mixins/recipient.py:90`).
  slidge's dispatcher calls this when the XMPP user sends a reaction;
  `legacy_msg_id` is the River `message_id` (translated via `id_map`),
  and `emojis` is a `list[str]` (empty list = remove all reactions).

riverctl has the matching subcommands:

```
riverctl message react   <room> <message_id> <emoji>
riverctl message unreact <room> <message_id> <emoji>
```

### Reaction display model: aggregate

Per user decision (2026-07-21 discussion), we adopt the **aggregate**
display model: the gateway shows the union of all active emojis on a
message, regardless of how many River users reacted with each. So
`reactions: {"👍": 3, "❤️": 1}` is displayed as the emoji set `{"👍",
"❤️"}` in XMPP. The XMPP user can see *which* emojis are active but not
*how many* of each. This is the simplest correct mapping and does not
require per-author puppeting (which ADR-011 explicitly chose against).

## Decision

### 1. Incoming reactions (River → XMPP)

#### 1a. `type:"reaction"` event — the primary pathway

Add a new branch in `stream.handle_stream()` for `type:"reaction"`,
alongside the existing `type:"edit"` and `type:"delete"` branches. It
branches *before* the de-dup logic (like edit/delete), because a
reaction event is not a message delivery — it's an update to an
already-delivered message:

```python
if event_type == "reaction":
    if message_id is None:
        log.warning("Reaction event without message_id, skipping: %s", raw_json)
        continue

    emojis = list(reactions.keys())  # may be empty (last reaction removed)

    short_hash = author_key[:8]
    display_name = f"{nickname}.{short_hash}" if nickname else short_hash
    part = await muc.get_participant(
        display_name, occupant_id=author_key, store=False
    )
    if part.nickname != display_name:
        part.nickname = display_name

    log.info(
        "Bridging reaction message_id=%s author=%s emojis=%s",
        message_id, author_key, emojis,
    )
    part.react(message_id, emojis)
    continue
```

The `author` field on a `type:"reaction"` event is the **message
author** (verified in production, 2026-07-23 — reacting to someone
else's message produces `author` = their MemberId, not the reactor's).
We look up the participant by this author, so the reaction stanza
appears to come "from" the participant who sent the original message.
This is correct XMPP semantics: the reaction is attached to that
participant's message.

When `reactions` is `{}` (empty — the last reaction was removed),
`emojis` is an empty list. Calling `part.react(message_id, [])` sends a
XEP-0444 stanza with an empty reaction set, which tells the XMPP client
to clear all reactions on that message. This is the correct behavior.

`part.react()` calls `_legacy_to_xmpp(message_id)` which queries the
**`GroupMessages`** table in `id_map` (via `id_map.get_xmpp()`) for the
XMPP stanza-id. If the message was previously delivered via the normal
path (ADR-021 `send_text(legacy_msg_id=...)`), `_legacy_to_xmpp()`
finds no entry in `GroupMessages` (slidge only populates
`GroupMessages` for user-sent messages via the dispatcher) and falls
back to the River `message_id` itself. For incoming messages, this
fallback works correctly: slidge's `_set_msg_id()` sets the
`stanza_id` element to the `legacy_msg_id` (the River message_id), and
jabber.el stores this as the message's `:server-id` — so the reaction's
`to_id` matches.

For the user's **own messages** (echo-suppressed), the situation is
more complex and requires populating `GroupMessages` manually. See
§1d below.

#### 1b. `type:"message"` initial reactions

On the normal delivery path (after `send_text()`), check the `reactions`
field for the initial reaction snapshot:

```python
# Normal delivery path (after de-dup checks pass)
part.send_text(content, legacy_msg_id=message_id)
room_seen.add(message_id)
muc.session._seen_ids[legacy_id] = room_seen

# Initial reactions snapshot (if any reactions were present at delivery time)
if reactions:
    emojis = list(reactions.keys())
    log.info(
        "Initial reactions on new message_id=%s: %s",
        message_id, emojis,
    )
    part.react(message_id, emojis)
```

This handles the case where a message is delivered for the first time
and already has reactions (e.g., during `--initial-messages` replay, a
message that was reacted to before the gateway started). The reaction
snapshot is applied once, at delivery time. Subsequent reaction changes
come via `type:"reaction"` events (§1a).

No de-dup restructuring is needed. The `type:"reaction"` branch (§1a)
sits before the de-dup block (like `type:"edit"`), so it never hits the
`continue`-based de-dup paths. The initial-reactions check (§1b) sits in
the normal delivery path only — the only path where a new message is
being delivered. Echo-suppressed messages (our own echoes) have
`reactions:{}` at echo time (nobody has reacted yet), so no reactions
check is needed there.

#### 1c. `_parse_stream_event()` changes

Add `reactions` to the return tuple of `_parse_stream_event()` in
`riverctl.py`, following the established pattern (ADR-018) of routing
all field extraction through this pure function:

```python
def _parse_stream_event(data):
    event_type = data.get("type", "message")
    raw_msg_id = data.get("message_id")
    message_id = str(raw_msg_id) if raw_msg_id is not None else None
    author_key = data.get("author", "Unknown")
    nickname = data.get("nickname", "")
    content = data.get("content", "")
    content = _apply_reply_to(content, data.get("reply_to"))
    reactions = data.get("reactions", {})
    return (event_type, message_id, content, author_key, nickname, reactions)
```

The stream loop unpacks the 6-tuple and uses `reactions` in both the
`type:"reaction"` branch (§1a) and the `type:"message"` initial-reactions
check (§1b). `type:"edit"` and `type:"delete"` events also carry
`reactions` in their JSON, but we do not apply reactions in those
branches — edits are handled by `part.correct()` and the reaction
snapshot is stale by the time the edit arrives (any reactions on the
message will have already been applied via the initial delivery or a
prior `type:"reaction"` event).

#### 1d. `id_map` dual-table population for own messages

**The problem:** slidge's `id_map` has two separate tables for
legacy↔XMPP id mappings:

- **`GroupMessagesOrigin`** — populated by `set_origin()`, queried by
  `get_origin()` / `_xmpp_msg_id_to_legacy()` with `origin=True`. Used
  for **outgoing edits** (ADR-023): the dispatcher translates the XMPP
  `replace` id to the River `message_id` via this table.
- **`GroupMessages`** — populated by `set_msg()`, queried by
  `get_xmpp()` / `_legacy_to_xmpp()` and by `_xmpp_msg_id_to_legacy()`
  with `origin=False` (the default). Used for **reactions**: both
  `part.react()` (incoming, via `_legacy_to_xmpp()`) and the dispatcher's
  `on_reactions()` (outgoing, via `_xmpp_msg_id_to_legacy()`) query this
  table.

For **incoming messages** (other people's messages), `GroupMessages` is
never populated (slidge only populates it for user-sent messages via the
dispatcher). `_legacy_to_xmpp()` falls back to the River `message_id`
itself, which works because slidge's `_set_msg_id()` sets the
`stanza_id` element to the `legacy_msg_id` on incoming messages, and
jabber.el stores this as `:server-id`.

For the user's **own messages** (echo-suppressed), `on_message()` returns
`None`, so the dispatcher skips `id_map` population entirely. ADR-023
added a manual `set_origin()` call in the echo suppression path for
edits, but this only writes to `GroupMessagesOrigin` — reactions need
`GroupMessages`.

Furthermore, jabber.el matches XEP-0444 `to_id` against the message's
`:server-id`, which is the `stanza_id` element set by `echo()`. Since
`on_message()` returns `None`, `echo()` generates a random UUID for the
`stanza_id` (not the `legacy_msg_id`). ADR-023's `set_origin()` call
stored `msg.get_id()` (the XMPP stanza `id` attribute, e.g.
`"emacs-msg-..."`), which is what edits need — but reactions need the
`stanza_id` UUID.

**The fix:** The `echo()` override (§2a of ADR-023, updated for ADR-024)
now stashes a `(xmpp_id, stanza_id)` tuple instead of just `xmpp_id`:

- `xmpp_id` = `msg.get_id()` (jabber.el's stanza `id`, e.g.
  `"emacs-msg-..."`) — for `set_origin()` → `GroupMessagesOrigin` (edits).
- `stanza_id` = return value of `super().echo()` (slidge's UUID for the
  `stanza_id` element) — for `set_msg()` → `GroupMessages` (reactions).

In the echo suppression path (`stream.py`), we pop the tuple and call
both:

```python
xmpp_id, stanza_id = pending.popleft()
with muc.xmpp.store.session() as orm:
    muc.xmpp.store.id_map.set_origin(
        orm, muc.stored.id, str(message_id), xmpp_id,
    )
    muc.xmpp.store.id_map.set_msg(
        orm, muc.stored.id, str(message_id), [stanza_id], True,
    )
    orm.commit()
```

This ensures that:

- **Incoming reactions** on own messages: `_legacy_to_xmpp()` finds
  the `stanza_id` UUID in `GroupMessages`, returns it as `to_id`,
  jabber.el matches it against `:server-id` (also the `stanza_id` UUID).
- **Outgoing reactions** on own messages: the dispatcher's
  `_xmpp_msg_id_to_legacy()` finds the `stanza_id` UUID in
  `GroupMessages`, translates it to the River `message_id`, and
  `on_react()` passes the integer to `riverctl message react`.

Without this fix, outgoing reactions on own messages fail with
`"Invalid message ID (expected integer)"` (riverctl receives the raw
UUID instead of the River message_id), and incoming reactions on own
messages don't render (the `to_id` doesn't match jabber.el's
`:server-id`).

This was discovered and verified in dispVM testing on 2026-07-23.

### 2. Outgoing reactions (XMPP → River)

Override `on_react()` on `RiverMUC` (in `__init__.py`):

```python
async def on_react(self, legacy_msg_id, emojis, thread=None):
    real_key = await get_real_owner_key(self.legacy_id)
    for emoji in emojis:
        proc = await asyncio.create_subprocess_exec(
            RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
            "message", "react", "--", real_key, legacy_msg_id, emoji,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            log.error("Failed to react: %s", stderr.decode())
```

When `emojis` is an empty list (the XMPP user removed their reaction),
call `riverctl message unreact` for each emoji we previously reacted
with on that message. This requires tracking our own reactions per
message in an in-memory dict: `_our_reactions: dict[message_id,
set[emoji]]`. On `on_react()` with non-empty `emojis`, add to the set
and call `riverctl message react`. On `on_react()` with empty `emojis`,
iterate the set and call `riverctl message unreact` for each, then clear
the set.

**Negative message_ids:** River uses signed i64 IDs, so roughly half
are negative (e.g. `-2311647350182800868`). clap (riverctl's CLI parser)
interprets a leading `-` as a flag prefix. We insert `--` before the
positional args so clap treats them as values. The `--config-dir` global
arg must come before `--` (everything after `--` is positional). This is
the same pattern used in ADR-023's outgoing edit path:

```python
proc = await asyncio.create_subprocess_exec(
    RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
    "message", "react", "--", real_key, legacy_msg_id, emoji,
    ...
)
```

### 3. Aggregate display mismatch (acceptable)

When the XMPP user reacts via the gateway, it is the **gateway's River
identity** reacting — not the original message author. This is correct
and matches how message sending works (the gateway user is the one
sending). The aggregate display means the XMPP user's own reaction
appears in the aggregate set, and removing it (via XEP-0444 reaction
removal in the client) only removes the gateway's reaction, not other
River users' same-emoji reactions. This is the expected semantics for a
multi-user reaction system and is not a bug.

## Consequences

- **River-side reactions now appear in XMPP clients** that support
  XEP-0444 (Gajim, Conversations, jabber.el), displayed as the aggregate
  set of active emojis on each message.

- **XMPP-side reactions now propagate to River** via `riverctl message
  react` / `unreact`.

- **Depends on ADR-021** (`id_map` population, so `part.react()` can
  resolve the stanza-id) and **ADR-022** (de-dup logic — unchanged, but
  the `type:"reaction"` branch must sit before it).

- **No de-dup restructuring required.** The `type:"reaction"` event is a
  separate event type that branches before the de-dup block, like
  `type:"edit"` and `type:"delete"`. The existing `continue`-based
  control flow in `stream.py` is untouched.

- **No reconnect flood.** riverctl seeds reaction fingerprints for
  initially-shown messages (`api.rs:4910–4913`), so `type:"reaction"`
  events are not emitted during `--initial-messages` replay. Only live
  reaction changes produce them. The `reactions` field on replayed
  `type:"message"` events does carry the initial state, but that is
  applied once per message at delivery time (§1b), not repeatedly.

- **Aggregate display loses count information.** The `reactions` field
  we receive from riverctl does include counts (e.g. `{"👍": 2}`), and
  River's internal state even tracks per-reactor identities. However,
  XEP-0444 has no mechanism to express counts — a reactions stanza is
  just a set of emoji characters with no cardinality. We send
  `list(reactions.keys())`, which discards the count. This is a protocol
  limitation of XEP-0444, not a riverctl limitation. The XMPP user cannot
  see how many River users reacted with a given emoji. This is a
  deliberate trade-off to avoid per-author puppeting (ADR-011).

  Other slidge-based gateways (e.g. matridge) display counts by sending
  one reaction stanza per reactor from that reactor's own participant —
  jabber.el counts distinct sender JIDs per emoji. This requires
  per-reactor identity, which riverctl does not expose (see Context
  section for details). If a future riverctl version exposes per-reactor
  MemberIds, the gateway could adopt this approach.

- **In-memory `_our_reactions` tracking is session-scoped.** If the
  gateway restarts, we lose track of which emojis we reacted with. On
  restart, the first `on_react()` with empty `emojis` (removal) will not
  know which emoji to unreact. This is a minor edge case: the River
  reaction persists (we just can't remove it via the gateway after a
  restart until we react and unreact again). A future improvement could
  persist `_our_reactions` to `rooms.json` or slidge's DB.

- **REACTIONS_SINGLE_EMOJI is False by default** in slidge
  (`slidge/core/mixins/recipient.py:10`), so the XMPP user can react
  with multiple emojis on a single message. River supports multiple
  distinct emoji reactions per user, so this maps cleanly.

- **Pre-existing history reactions work for other people's messages.**
  Messages from other users that were delivered before the gateway
  session started are replayed via `--initial-messages`, which calls
  `send_text(legacy_msg_id=...)`. slidge's `_set_msg_id()` sets the
  `stanza_id` element to the River `message_id`, and jabber.el stores
  this as `:server-id`. When a `type:"reaction"` event arrives,
  `_legacy_to_xmpp()` falls back to the River `message_id` (no
  `GroupMessages` entry), which matches `:server-id`. Reactions render
  correctly (verified in dispVM testing, 2026-07-23).

  For the user's **own** old messages (sent before the current gateway
  session), `GroupMessages` has no entry (the echo suppression path that
  populates it did not run for those messages). `_legacy_to_xmpp()`
  falls back to the River `message_id`, but jabber.el's `:server-id` for
  own messages is the `stanza_id` UUID from `echo()` (not the River
  `message_id`), so they don't match. Reactions on own pre-session
  messages won't render. This is an acceptable edge case that only
  affects messages sent before the gateway was running with ADR-024.

## Known limitations (observed in dispVM testing, 2026-07-23)

### Outgoing reactions show doubled count (`2👍`) in jabber.el

When the XMPP user reacts to a message from jabber.el, the reaction
displays as `2👍` instead of `1👍`. This happens because:

1. jabber.el optimistically updates its display when the user toggles a
   reaction (local sender = the user's own MUC JID).
2. The gateway calls `riverctl message react`, River emits a
   `type:"reaction"` echo event, and the gateway bridges it as a
   XEP-0444 stanza from the **message author's** participant JID (a
   different JID than the user's).

jabber.el counts two distinct sender JIDs reacting with the same emoji
→ `2👍`. When the user retracts the reaction (toggles it off), jabber.el
sends an empty reaction set, the gateway calls `riverctl message unreact`
for the tracked emoji, River clears the reaction, and the gateway sends
an empty XEP-0444 stanza that clears all reaction markers. One retract
is sufficient — the `2👍` is purely cosmetic.

This is the aggregate display limitation described in §3 and the
Context section. It cannot be fixed without per-reactor identity (which
riverctl does not expose).

## References

- Depends on [ADR-021](021-message-identity-via-river-message-id.md)
  (`id_map` population via `send_text(legacy_msg_id=...)`)
- Depends on [ADR-022](022-replay-dedup-and-echo-suppression-via-id-map-and-author-lookup.md)
  (de-dup logic — `type:"reaction"` branch sits before it)
- Depends on [ADR-023](023-message-edit-bridging-via-xep-0308.md)
  (`echo()` override + echo suppression `set_origin()` for own messages.
  ADR-024 extends the `echo()` override to stash `(xmpp_id, stanza_id)`
  tuples and adds `set_msg()` alongside `set_origin()` — see §1d.)
- slidge `LegacyParticipant.react()` —
  `slidge/core/mixins/message_text.py:171`
- slidge `LegacyParticipant._legacy_to_xmpp()` (queries `GroupMessages`
  via `id_map.get_xmpp()`, falls back to `legacy_id`) —
  `slidge/core/mixins/message_maker.py:106`
- slidge `LegacyMUC.on_react()` (override target) —
  `slidge/core/mixins/recipient.py:90`
- slidge `REACTIONS_SINGLE_EMOJI = False` default —
  `slidge/core/mixins/recipient.py:10`
- slidge dispatcher `on_reactions()` (translates XMPP reaction id to
  legacy id via `_xmpp_msg_id_to_legacy()`, calls `on_react()`) —
  `slidge/core/dispatcher/message/message.py:322-373`
- slidge `id_map.set_origin()` (writes `GroupMessagesOrigin` table) —
  `slidge/db/store.py:160-169`
- slidge `id_map.set_msg()` (writes `GroupMessages` table, used by
  reactions) — `slidge/db/store.py:144-158`
- slidge `id_map.get_xmpp()` (reads `GroupMessages` table, used by
  `_legacy_to_xmpp()`) — `slidge/db/store.py:193-201`
- slidge `LegacyMUC.echo()` (sets `stanza_id` element, returns it) —
  `slidge/group/room.py:656-676`
- slidge `_set_msg_id()` (sets `stanza_id` to `legacy_msg_id` on
  incoming messages) — `slidge/core/mixins/message_maker.py:96-104`
- riverctl `type:"reaction"` event emission —
  `~/.local/gits/river/cli/src/api.rs:4075-4134`
- riverctl `output_message()` (carries `reactions` field on
  `type:"message"`/`type:"edit"`) —
  `~/.local/gits/river/cli/src/api.rs:4195-4310`
- riverctl reaction fingerprint seeding (suppresses replay) —
  `~/.local/gits/river/cli/src/api.rs:4910-4913`
- riverctl `message react` / `message unreact` subcommands —
  `~/.local/gits/river/cli/src/commands/message.rs:461-500`
- XEP-0444: Message Reactions — https://xmpp.org/extensions/xep-0444.html
- Expands [ADR-007](007-no-attachments-avatars-or-typing-indicators-for-now.md)
  (which deferred reactions as future work)
