# ADR-028: Per-reactor attribution and reaction echo suppression

Date: 2026-07-30

## Status

Tentative — **requires detailed discussion before implementation.**
This ADR identifies two known bugs in the current reaction bridging
(ADR-024) and proposes directions for fixing them, but the design is
not finalized. Several open questions need to be worked through.

## Context

ADR-024 implemented reaction bridging between River and XMPP via
XEP-0444. The current implementation has two known bugs, both
observable in jabber.el:

### Bug 1: Reaction double-display (emoji shown 2x)

When the XMPP user reacts to a message from jabber.el, the emoji
appears twice in the chat buffer instead of once.

**Root cause:** No reaction echo suppression. The flow is:

1. User reacts in jabber.el → jabber.el sends a XEP-0444 reaction
   stanza → slidge dispatcher calls `RiverMUC.on_react()`.
2. `on_react()` calls `riverctl message react` → reaction is sent to
   River. jabber.el shows the reaction locally (its own echo).
3. River emits a `type:"reaction"` event via the stream (the reaction
   state changed).
4. `stream.py` (lines 190–218) receives the event and calls
   `part.react(message_id, emojis)` → slidge sends a XEP-0444 reaction
   stanza back to jabber.el.
5. jabber.el shows the reaction a second time (from the incoming
   stanza).

This is the same class of problem as message echo suppression
(ADR-022), but ADR-022 only handles `type:"message"` events. The
`type:"reaction"` branch has no echo suppression — it always calls
`part.react()`.

### Bug 2: Wrong reactor name (message author shown instead of reactor)

When Mark Brown reacts to Jack Smith's message, jabber.el shows the
reaction as coming from Jack Smith, not Mark Brown.

**Root cause:** The `type:"reaction"` stream event's `author` field is
the author of the message *that was reacted to*, not the person who
reacted. The upstream riverctl code documents this explicitly
(`api.rs:4468-4473`):

> `author` is the author of the message that was REACTED TO, not
> the person who reacted. A reaction event is emitted against the
> target message, so anything attributing the reaction itself must
> read `reactors`; `author` will name an innocent party.

Our current code in `stream.py` (lines 201–211) uses `author_key`
(the message author) to look up the participant and calls
`part.react()` on that participant. So the reaction is attributed to
the message author, not the reactor.

### Upstream change: `reactors` field (#574, 2026-07-30)

As of riverctl 0.2.9 (#574), the stream's `type:"reaction"` events
and `message list --format json` output now include an additive
`reactors` field:

```json
{
  "type": "reaction",
  "author": "<message_author_member_id>",
  "reactors": {"👍": ["<reactor1_member_id>", "<reactor2_member_id>"]},
  "reactions": {"👍": 2},
  "message_id": "..."
}
```

The existing `reactions` field (`{emoji: count}`) is unchanged. The
new `reactors` field (`{emoji: [member_id, ...]}`) is the only way to
attribute reactions to their actual reactors.

**Prerequisite:** Requires riverctl ≥ 0.2.9. The current dev-qube
install is 0.2.7. The git repo is at 0.2.10. **The `reactors` field
is not available in the currently installed riverctl.**

### How slidge's MUC reaction model works

In slidge's MUC model, `part.react(legacy_msg_id, emojis)` sends a
XEP-0444 reaction stanza *from that participant*. So the participant
lookup determines who the reaction is attributed to in the XMPP
client.

The `type:"reaction"` event carries the *total* reaction state for
the message — all reactors for all emojis — not per-reactor deltas.
If Mark reacted with 👍 and Jack reacted with ❤️, the event shows:
```json
{"reactors": {"👍": ["mark_id"], "❤️": ["jack_id"]}}
```

To attribute correctly, we'd need to call `part.react()` separately
from each reactor's participant, with only that reactor's emojis. But
the current code calls `part.react()` once with all emojis from the
message author's participant.

## Decision

**Tentative — not finalized.** Two directions are proposed for
discussion:

### Direction 1: Per-reactor attribution (fixes Bug 2)

Restructure the `type:"reaction"` handling in `stream.py` to use the
`reactors` field instead of `author`:

1. `_parse_stream_event()` in `riverctl.py` would extract the
   `reactors` field (currently only `reactions` is extracted).
2. For each `(emoji, member_ids)` in `reactors`:
   - For each `member_id` in `member_ids`, look up the participant by
     the reactor's MemberId (not the message author's).
   - Call `part.react(message_id, [emoji])` from that reactor's
     participant.
3. For emojis that no longer have any reactors (removed from
   `reactors`), send a reaction-clear from the appropriate participant.

**Complication:** The `type:"reaction"` event is a full-state snapshot,
not a delta. If we call `part.react()` for every reactor on every
reaction event, we'd be re-sending reactions that haven't changed.
Slidge/jabber.el may or may not handle this gracefully (duplicate
reaction stanzas). We may need to track the previous reaction state
and only emit deltas — which adds complexity.

**Alternative:** Only emit reactions from the *user's own* participant
(others' reactions are informational and may not need per-reactor
attribution in the MUC). This is simpler but doesn't fully fix Bug 2
for other people's reactions.

### Direction 2: Reaction echo suppression (fixes Bug 1)

Suppress the `type:"reaction"` stream event for reactions the user
just sent, so `part.react()` is not called for our own echoes:

1. `on_react()` already tracks outgoing reactions in
   `session._our_reactions` (ADR-024).
2. When a `type:"reaction"` event arrives, check if the `reactors`
   field includes our own MemberId for the emojis we just reacted with.
3. If so, skip the `part.react()` call for those emojis — we already
   know about them from our local echo.

**Without the `reactors` field (riverctl < 0.2.9):** We can't tell who
reacted, so we can't distinguish our own echo from someone else's
reaction. A workaround: suppress *all* reaction events for a short
window (e.g. 2 seconds) after `on_react()` fires. This is fragile
(race window) but would work for the common case.

**With the `reactors` field (riverctl ≥ 0.2.9):** Clean suppression —
check if our MemberId is in `reactors[emoji]` for each emoji we just
reacted with. If so, skip. No race window.

### Relationship between the two fixes

Both fixes benefit from the `reactors` field:
- Bug 2 (wrong name) *requires* `reactors` — there's no other way to
  know who reacted.
- Bug 1 (double display) *can be partially fixed* without `reactors`
  (time-window suppression), but `reactors` enables clean suppression.

Both fixes also interact: if we restructure the reaction handling to
iterate over `reactors` per-emoji per-reactor, the echo suppression
becomes a natural part of that loop (skip our own MemberId).

## Open questions for discussion

1. **Full per-reactor attribution vs. simplified model?** Should we
   attribute each reaction to its actual reactor (Mark Brown's
   participant shows 👍), or is it enough to show all reactions under
   the message without per-reactor attribution? The full model is more
   correct but adds complexity (delta tracking, multiple
   `part.react()` calls per event).

2. **How does slidge handle duplicate `part.react()` calls?** If we
   call `part.react(msg_id, ["👍"])` from Mark's participant twice
   (because the reaction event is a full-state snapshot and Mark's
   reaction hasn't changed), does slidge send two XEP-0444 stanzas?
   Does jabber.el show it twice? Or is slidge smart enough to dedup?
   Need to test.

3. **Delta tracking for reaction events.** If we need to avoid
   re-sending unchanged reactions, we need to track the previous
   reaction state per message and compute deltas. Where should this
   state live? `session._reaction_state: dict[legacy_id, dict[msg_id,
   dict[emoji, set[member_id]]]]`? This is more state to manage and
   clean up.

4. **Echo suppression without `reactors` (riverctl < 0.2.9).** Should
   we implement a time-window fallback for the current riverctl 0.2.7,
   or make riverctl ≥ 0.2.9 a hard requirement for the fix?

5. **How does XEP-0444 work in MUCs with multiple reactors?** If Mark
   and Jack both react with 👍 to the same message, does the XEP-0444
   stanza from Mark's participant show "👍×1 from Mark" or "👍×2"?
   The answer determines whether per-reactor attribution is even
   meaningful in the XMPP UI.

6. **Should we defer this until after ADR-025 (DM bridging) and
   ADR-027 (echo suppression simplification)?** Both of those are
   higher-impact. This ADR fixes two bugs but the reactions are
   already *functional* — just displayed incorrectly. The bugs are
   annoying but not blocking.

## References

- Upstream commit: `2a37974e` (#574, 2026-07-30) — `reactors` field
  added to stream events and `message list`
- [ADR-024](024-emoji-reactions-bridging-via-xep-0444.md) — current
  reaction bridging design (would be revised)
- [ADR-022](022-replay-dedup-and-echo-suppression-via-id-map-and-author-lookup.md)
  — message echo suppression (same class of problem, but for messages)
- [ADR-027](027-simplify-echo-suppression-via-message-send-return.md)
  — message echo suppression simplification (related; both benefit
  from upstream riverctl improvements)
- `riverjabber/stream.py:190-218` — current `type:"reaction"` handling
  (uses `author` for participant lookup, no echo suppression)
- `riverjabber/__init__.py:319-375` — `RiverMUC.on_react()` (outgoing
  reaction, tracks `_our_reactions`)
- `riverjabber/riverctl.py:75-104` — `_parse_stream_event()` (extracts
  `reactions` but not `reactors`)
- River stream event `author` vs `reactors` warning —
  `~/.local/gits/river/cli/src/api.rs:4468-4473`
