# ADR-024: Emoji reactions bridging via XEP-0444 (both directions)

Date: 2026-07-21

## Status

Accepted

## Context

River supports emoji reactions on messages. The `riverctl message stream
--format json` JSONL output carries a `reactions` field on every
`type:"message"` event:

```json
{"type":"message","message_id":"-4229506686002845667",
 "reactions":{"👋":1},...}
```

`reactions` is a map of `{emoji: count}` — the emoji is a Unicode
character, and the count is the number of distinct River users who
reacted with that emoji. An empty `{}` means no reactions.

Until now, riverjabber discards this field. The XMPP user never sees
River-side reactions. Conversely, the XMPP user cannot react to messages
from their XMPP client and have the reaction propagate to River, because
the gateway does not override slidge's `on_react()` handler.

XMPP has a native protocol for reactions: XEP-0444 (Message Reactions).
Gajim, Conversations, and jabber.el all support it. slidge 0.4.1 exposes
both directions:

- **River → XMPP:** `LegacyParticipant.react(legacy_msg_id, emojis)`
  (`slidge/core/mixins/message_text.py:171`). Sends a XEP-0444 reactions
  stanza with the given emoji set, looking up the XMPP stanza-id via
  `id_map`.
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

River's `reactions` field is `{emoji: count}` — a per-emoji aggregate
across all River users. XEP-0444 reactions are a *set of emojis from one
XMPP entity*, with no count concept. There is no way to represent "3
people reacted with 👍" in a single XEP-0444 stanza.

Per user decision (2026-07-21 discussion), we adopt the **aggregate**
display model: the gateway shows the union of all active emojis on a
message, regardless of how many River users reacted with each. So
`reactions: {"👍": 3, "❤️": 1}` is displayed as the emoji set `{"👍",
"❤️"}` in XMPP. The XMPP user can see *which* emojis are active but not
*how many* of each. This is the simplest correct mapping and does not
require per-author puppeting (which ADR-011 explicitly chose against).

## Decision

### 1. Incoming reactions (River → XMPP)

On every `type:"message"` event that passes the de-dup checks
(ADR-022), after delivering the message text via `send_text()` in
`stream.handle_stream()`, check
the `reactions` field. If non-empty, call:

```python
reactions = data.get("reactions", {})
if reactions:
    emojis = list(reactions.keys())
    part.react(str(data["message_id"]), emojis)
```

`part.react()` sends a XEP-0444 stanza with the full current emoji set.
Calling it on every message event (not just when reactions change) is
correct — slidge handles the diffing, and River's `reactions` field
always carries the *current* state, not a delta.

**Subtlety — reaction updates on our own messages.** When someone reacts
to a message we sent, River re-emits it with `reactions` populated and
`author == our_author`. ADR-022's author-lookup fallback only applies to
`type:"message"` events where the message is being **delivered as new**
(passing the de-dup checks). But a reaction update is not a new message
— it's a re-emission of an already-delivered message. If the message_id
is already in `id_map` (which it is, because we delivered it earlier),
the de-dup check in ADR-022 skips the `send_text()` call — but we must
**not** skip the `react()` call. The de-dup logic must be structured so
that:

- `send_text()` is skipped if `message_id` is already in `id_map` /
  `_seen_ids` (the message text is already delivered).
- `react()` is called if the `reactions` field is non-empty, regardless
  of whether the message text was just delivered or already known.

This means the reaction check happens *after* the de-dup check, and
applies to both new and already-known messages:

```python
message_id = str(data["message_id"])
if message_id not in seen and message_id not in id_map:
    # new message — deliver text
    part.send_text(content, legacy_msg_id=message_id, ...)
    seen.add(message_id)

# reactions: apply regardless of whether text was just delivered
reactions = data.get("reactions", {})
if reactions:
    part.react(message_id, list(reactions.keys()))
```

### 2. Outgoing reactions (XMPP → River)

Override `on_react()` on `RiverMUC` (in `__init__.py`):

```python
async def on_react(self, legacy_msg_id, emojis, thread=None):
    real_key = await get_real_owner_key(self.legacy_id)
    for emoji in emojis:
        proc = await asyncio.create_subprocess_exec(
            RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
            "message", "react", real_key, legacy_msg_id, emoji,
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
  resolve the stanza-id) and **ADR-022** (de-dup logic must be
  structured to allow `react()` calls on already-delivered messages).
  Implementing ADR-024 before ADR-021/022 would result in reactions
  that fail to render because `id_map` is empty.

- **Aggregate display loses count information.** The XMPP user cannot
  see how many River users reacted with a given emoji. This is a
  deliberate trade-off to avoid per-author puppeting (ADR-011).

- **In-memory `_our_reactions` tracking is session-scoped.** If the
  gateway restarts, we lose track of which emojis we reacted with. On
  restart, the first `on_react()` with empty `emojis` (removal) will not
  know which emoji to unreact. This is a minor edge case: the River
  reaction persists (we just can't remove it via the gateway after a
  restart until we react and unreact again). A future improvement could
  persist `_our_reactions` to `rooms.json` or slidge's DB.

- **REACTIONS_SINGLE_EMOJI is False by default** in slidge
  (`ChatterDiscoMixin`), so the XMPP user can react with multiple emojis
  on a single message. River supports multiple distinct emoji reactions
  per user, so this maps cleanly.

## References

- Depends on [ADR-021](021-message-identity-via-river-message-id.md)
  (`id_map` population)
- Depends on [ADR-022](022-replay-dedup-and-echo-suppression-via-id-map-and-author-lookup.md)
  (de-dup logic structured to allow `react()` on known messages)
- slidge `LegacyParticipant.react()` —
  `slidge/core/mixins/message_text.py:171`
- slidge `LegacyMUC.on_react()` (override target) —
  `slidge/core/mixins/recipient.py:90`
- slidge `REACTIONS_SINGLE_EMOJI = False` default —
  `slidge/core/mixins/disco.py:86`
- riverctl `message react` / `message unreact` subcommands —
  `~/.local/gits/river/cli/src/commands/message.rs:461-500`
- XEP-0444: Message Reactions — https://xmpp.org/extensions/xep-0444.html
- Expands [ADR-007](007-no-attachments-avatars-or-typing-indicators-for-now.md)
  (which deferred reactions as future work)
