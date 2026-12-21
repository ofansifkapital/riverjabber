# Strategy: options to decide together (December 2026)

Read [01-orientation.md](01-orientation.md) first. This document proposes; it
decides nothing. The labels **[run]**, **[source]** and **[unverified]** mean the
same as there.

## Decisions I need from you

1. **Slidge:** port to 0.6.0 before fixing bugs, or fix on 0.4.1 first?
   I suggest porting first.
2. **Order:** may echo handling move ahead of DMs? We had agreed on River, then
   DMs, then reactions. DMs need the same send-and-match logic, so building them
   first means building them on the broken part.
3. **DMs:** in-room DMs, private rooms, or both? I suggest in-room first.
4. **People:** should each River member become an XMPP contact? I suggest yes.

## What changed upstream, sorted

**Breaking: we must act**

| Change | Action |
|---|---|
| River re-keyed its rooms | Upgrade riverctl to 0.2.36 |
| Stream exits with status 75 | Restart on purpose; log the exit code and stderr |
| Slidge 0.6 API | Port the gateway |
| Slidge 0.6 fills participants once | Start the stream elsewhere, not in `fill_participants()` |

**Useful: worth adopting**

| Change | Gives us |
|---|---|
| `message_id` from `message send` | Exact echo matching |
| `reactors` | Correct reactions |
| `--events members,nicknames` and `member list` | A real member list |
| Full verifying keys | Identity that cannot be forged |
| Slidge `backfill()` | History with real dates, archived without a live flood |
| `message reply`, `mentions` | Native replies and mentions, later |

**Ignorable for now:** proof-of-work admission, deputies and bans, short room
handles, Slidge spaces, alternative registration flows, avatars over HTTP.

## Decision 1: Slidge

| | Port to 0.6.0 first | Fix on 0.4.1 first |
|---|---|---|
| For | Echo ids, contacts and stored participants come built in; matridge is a current example to follow | Sooner a working gateway |
| Against | Longer before anything visible improves | The fixes use APIs that 0.6 removed, so we write them twice |

**Suggestion: a middle path.** Upgrade riverctl alone on 0.4.1 and confirm the
gateway still talks to River. Then port. Then fix bugs on 0.6.0 only.

Start with a fresh Slidge database. Slidge ships migrations, but 0.4.1 archives
hold the double entries. I have not tested a migration.

## Decision 2: a proper echo fix

ADR-027 is right to use the id that `message send` returns, but it is not enough
as written:

- The echo can still arrive before the id does.
- On Slidge 0.4.1, `echo()` archives your message without its River id. After a
  restart the replay is not recognised, and your messages come back as
  duplicates. I built this variant and saw it happen. [run]

**Proposed design**, the one matridge uses for the same problem
([source][mlock]):

1. Hold a lock while a send is in progress. The stream reader waits for that
   lock before handling an event.
2. When the send returns, record its `message_id` before releasing the lock.
3. An event whose id is known is our echo: skip it.
4. Any other message from our own key came from another client: show it, as you.
5. Return the id from `on_message()`, so Slidge stores the mapping itself.

The pending-id queue, the author-based silent archiving and the custom `echo()`
all go away.

A scratch prototype on 0.4.1 gave one archive entry per message, correct ids in
both arrival orders, and web UI messages shown live. [run, fake riverctl] It
still had the restart duplicate described above. Slidge 0.6.0 should close that,
because it archives the id; [source] we must test it.

Limits to accept:

- While a send is slow, incoming messages in that room wait. Use one lock per
  room and a timeout.
- If riverctl reports failure but the message did land, it later appears as
  yours. Nothing is hidden, but if you had already retried, the room has it
  twice. We cannot prevent that from our side.

**Message loss** needs three more changes: replay on every restart with
de-duplication by id, kill the old riverctl process before starting a new one,
and skip a line that fails instead of restarting forever on it.

## Decision 3: DMs

| | A. In-room DMs | B. Private room for two | C. Wait for upstream |
|---|---|---|---|
| Works with what others use today | Yes | Only if they accept an invite | n/a |
| Live delivery | Polling `dm list` | Yes, through the room stream | Only with `dm stream` |
| Edits and reactions | No | Yes | n/a |
| Our work | Port the branch, add polling and stored ids | Small: a command to create and invite | None |
| Risk | Polling cost on the node is unverified | #610 may settle on a different design | #579 has no date |

**Suggestion: A first, then B.** People will message you with in-room DMs, so
receiving them is what matters most. B is a cheap addition for people you talk to
often, and it follows the direction of #610. A further option is to contribute
`dm stream` to River ourselves.

From the branch I would keep the contact id format `<member>--<room>`, the
`dm send` and `dm list` wrappers, and their parsing tests. I would replace the
manual `check-dms` with polling, and the in-memory list of seen DMs, which is
lost on restart.

Limits: 100 DMs per pair, and people whose client has not published a
post-quantum key cannot receive yours. [source]

## Decision 4: people

| | Contacts | Nicknames only |
|---|---|---|
| Real member list, joins and leaves | Yes | Yes |
| Stable identity through a rename | Yes | We must track it ourselves |
| Click a person to send a DM | Yes | No |
| Cost | Contact ids to design; a busy room creates many | Less code |

**Suggestion: contacts**, not added to your roster automatically. They solve
puppeting and give DMs their address. River gives each person a different key in
each room, so the same person in two rooms will be two contacts.

Load `member list` each time the stream starts, then apply `members` and
`nicknames` events. Store the full verifying key and trust that, not the short
id. List event kinds explicitly; River warns programs against `all`.

## Reactions

No real decision here; the design follows from the data:

- For each person in `reactors`, send one reaction update holding all of their
  emojis. Send an empty one for anyone who disappeared.
- Map our own member id to your own participant, never to a second one.
- When you change reactions, compare the new set with River's current one and
  send only the difference. This fixes removing one of several emojis, and it
  survives a restart.
- Match emojis without the invisible variation selector. Slidge strips it from
  ❤️ while River's picker includes it, and River compares exact strings, so your
  heart would not join theirs. [source; not seen live]

## Suggested order

Each step should work on its own before the next begins.

1. **Contact with River.** Back up `~/.local/share/riverjabber`, upgrade the
   node and riverctl, then list, stream and send by hand.
2. **Same gateway, new riverctl**, still on Slidge 0.4.1. Log riverctl's stderr
   and exit codes.
3. **Tests that cover behaviour**, using the fake riverctl from
   [03-message-flow-findings.md](03-message-flow-findings.md).
4. **Port to Slidge 0.6.0**, with the stream started outside
   `fill_participants()`.
5. **Echo, loss and timestamps.**
6. **Members as contacts.**
7. **Reactions.** Small once 6 exists.
8. **DMs**, option A, then B.
9. **Documentation**: new ADRs, stale pages, `AGENTS.md`.

If you want DMs sooner, 7 and 8 can swap.

## What to check first, live

None of this could be settled from source:

- Does riverctl 0.2.36 read the `rooms.json` that 0.2.7 wrote?
- Are you still a member of your rooms? River prunes inactive members.
- Which node version does riverctl 0.2.36 need?
- In what order do the echo and the send result really arrive?
- Do repeats in jabber.el appear when it catches up from the archive?
- What does polling `dm list` cost the node?

## For another day

How to handle AI agent memory in long projects, and rewriting `AGENTS.md`.

## Sources

- River at [`42020810`][river]: [changelog][rcl], [README][rcr]
- River issues [#461][i461], [#579][i579], [#610][i610], [#682][i682],
  [#684][i684], all open on 2026-12-22
- Slidge [0.6.0][slidge], compared with 0.4.1
- matridge at [`2ca8d2b`][mlock]
- jabber.el 0.16.0, from Debian's `elpa-jabber`

[river]: https://github.com/freenet/river/tree/420208108def11eb290fe5d854f62d69ecbee2db
[rcl]: https://github.com/freenet/river/blob/420208108def11eb290fe5d854f62d69ecbee2db/cli/CHANGELOG.md
[rcr]: https://github.com/freenet/river/blob/420208108def11eb290fe5d854f62d69ecbee2db/cli/README.md
[slidge]: https://codeberg.org/slidge/slidge/src/tag/v0.6.0
[mlock]: https://codeberg.org/slidge/matridge/src/commit/2ca8d2bd3d925f13fcf1e996eee0f2d41f6b4683/matridge/matrix.py#L41
[i461]: https://github.com/freenet/river/issues/461
[i579]: https://github.com/freenet/river/issues/579
[i610]: https://github.com/freenet/river/issues/610
[i682]: https://github.com/freenet/river/issues/682
[i684]: https://github.com/freenet/river/issues/684
