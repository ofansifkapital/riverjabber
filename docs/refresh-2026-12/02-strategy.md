# Strategy: options to decide together (December 2026)

> Later decisions and live results are in
> [04-review-and-decisions.md](04-review-and-decisions.md), which takes precedence.

Read [01-orientation.md](01-orientation.md) first. This document proposes; it
decides nothing. The labels **[run]**, **[source]** and **[unverified]** mean the
same as there. **[live]** means tested with a real Freenet node and riverctl
0.2.36, using two test identities on that one node in a tiny room.

## Decisions I need from you

1. **Slidge:** port to 0.6.0 before fixing bugs, or fix on 0.4.1 first?
   I suggest porting first.
2. **Order:** may echo handling move ahead of DMs? We had agreed on River, then
   DMs, then reactions. DMs need the same send-and-match logic, so building them
   first means building them on the broken part.
3. **DMs:** in-room DMs, private rooms, or both? I suggest in-room first, then
   private rooms. We will settle this in its own session.
4. **People:** agreed. Each River member becomes an XMPP contact, and nobody is
   added to your roster.

Our rule for every choice: keep riverjabber spartan, minimal and manageable.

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

"Port" means updating riverjabber's own code to match Slidge's new API. We keep
using the official Slidge release and maintain no copy of it.

### Protecting your chat history during the switch

I suggest starting with a fresh Slidge database. Slidge ships migrations, but
0.4.1 archives hold the double entries, and I have not tested a migration.

A fresh database brings a risk. River would replay old messages, and jabber.el
could store them all a second time. It normally recognises a message by River's
id, but it also compares the sender's internal room id, and turning members into
contacts changes that id. [source; not seen happening]

So, in this order:

1. Try the switch in the test qube, with Prosody and jabber.el, and count the
   stored messages before and after.
2. Back up your real jabber.el database and `~/.local/share/riverjabber`.
3. Do not replay old history on the first start after the switch.

This prevents new duplicates. It does not remove those already in your jabber.el
history; cleaning those up would be a separate job.

## Decision 2: a proper echo fix

ADR-027 is right to use the id that `message send` returns, but it is not enough
as written:

- The echo can still arrive before the id does. In five test sends, both came
  within about 10 ms of each other, once at practically the same instant, so we
  cannot rely on the order. [live]
- On Slidge 0.4.1, `echo()` archives your message without its River id. After a
  restart the replay is not recognised, and your messages come back as
  duplicates. I built this variant and saw it happen. [run]

**Proposed design**, the one matridge uses for the same problem
([source][mlock]):

1. Hold a lock while a send is in progress. The stream reader waits for that
   lock before handling an event.
2. When the send returns, record its `message_id` before releasing the lock.
3. An event whose id is known is our echo: skip it. The id from the send matched
   the id in the stream every time. [live]
4. Any other message from our own key came from another client: show it, as you.
5. Return the id from `on_message()`, so Slidge stores the mapping itself.

The pending-id queue, the author-based silent archiving and the custom `echo()`
all go away.

A scratch prototype on 0.4.1 gave one archive entry per message, correct ids in
both arrival orders, and web UI messages shown live. [run, fake riverctl] It
still had the restart duplicate described above. Slidge 0.6.0 should close that,
because it archives the id; [source] we must test it.

Limits to accept:

- While a send is slow, incoming messages in that room wait. Test sends took 0.02
  to 0.05 seconds [live]; a busy room or a distant node may be slower. Use one
  lock per room and a timeout.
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
| Risk | `dm list` took 0.02 to 0.06 s [live]; a big room may be slower | #610 may settle on a different design | #579 has no date |

**Suggestion: A first, then B.** People will message you with in-room DMs, so
receiving them is what matters most. B is a cheap addition for people you talk to
often, and it follows the direction of #610. A further option is to contribute
`dm stream` to River ourselves.

From the branch I would keep the contact id format `<member>--<room>`, the
`dm send` and `dm list` wrappers, and their parsing tests. I would replace the
manual `check-dms` with polling, so the gateway checks by itself. I would also
replace the in-memory list of seen DMs, which is lost on restart. Sending and
listing a DM report the same `purge_token` [live], so it can serve as the DM's
stored id.

Limits: 100 DMs per pair, and people whose client has not published a
post-quantum key cannot receive yours. [source]

## Decision 4: people

| | Contacts | Nicknames only |
|---|---|---|
| Real member list, joins and leaves | Yes | Yes |
| Stable identity through a rename | Yes | We must track it ourselves |
| Click a person to send a DM | Yes | No |
| Cost | Contact ids to design; a busy room creates many | Less code |

**Agreed: contacts, never added to your roster automatically.** They solve
puppeting and give DMs their address. Slidge's `is_friend` switch controls the
roster. matridge leaves it off and so will we; in a test on 0.6.0 nothing was
sent to the roster. [run]

A user is identified by their key, never by their nickname. River normally gives
a person a different key in each room, so the same person in two rooms will be
two contacts. We do not link them, because anyone can take a nickname.

ADR-011 avoided Slidge's member storage because of database crashes. On 0.6.0,
repeated sightings, simultaneous ones, a simulated restart and two people with
one nickname caused no crash or duplicate. [run] We can drop that workaround.

Load `member list` each time the stream starts, then apply `members` and
`nicknames` events. Store the full verifying key and trust that, not the short
id. List event kinds explicitly; River warns programs against `all`.

## Reactions

No real decision here; the design follows from the data:

- For each person in `reactors`, send one reaction update holding all of their
  emojis. Send an empty one for anyone who disappeared.
- Each live update lists everyone who reacted, including after a removal. [live]
- Reactions made before the gateway started arrive without names. One
  `message list` request when the stream starts supplies them, through the same
  code. If it needs more than that, we discuss it first.
- Map our own member id to your own participant, never to a second one.
- When you change reactions, compare the new set with River's current one and
  send only the difference. This fixes removing one of several emojis, and it
  survives a restart.
- Match emojis without the invisible variation selector. Slidge strips it from
  ❤️ while River's picker includes it, and River compares exact strings, so your
  heart would not join theirs. [source; not seen live]

## Suggested order

Each step should work on its own before the next begins.

1. **Contact with River.** Done in the test qube with new identities: create,
   invite, stream, send, react and DM all work. [live] Your real setup is
   untouched. Back up `~/.local/share/riverjabber` before upgrading riverctl
   there.
2. **Same gateway, new riverctl**, still on Slidge 0.4.1. Log riverctl's stderr
   and exit codes.
3. **Tests that cover behaviour**, using the fake riverctl from
   [03-message-flow-findings.md](03-message-flow-findings.md), plus Prosody and
   jabber.el in the test qube.
4. **Port to Slidge 0.6.0**, with the stream started outside
   `fill_participants()`.
5. **Echo, loss and timestamps.**
6. **Members as contacts.**
7. **Reactions.** Small once 6 exists.
8. **DMs**, option A, then B.
9. **Documentation**: new ADRs, stale pages, `AGENTS.md`.

If you want DMs sooner, 7 and 8 can swap.

## Still to check, live

- Does riverctl 0.2.36 read the `rooms.json` that 0.2.7 wrote?
- Are you still a member of your rooms? River prunes inactive members.
- Which node version does riverctl 0.2.36 need? Freenet 0.2.179 works. [live]
- Do repeats in jabber.el appear when it catches up from the archive?
- Does the switch to a fresh Slidge database duplicate old messages there?
- How do sends, echoes and `dm list` behave in a busy room, or between machines?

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
