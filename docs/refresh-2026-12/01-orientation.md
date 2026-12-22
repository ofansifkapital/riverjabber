# Orientation: where riverjabber stands (December 2026)

> Later decisions and live results are in
> [04-review-and-decisions.md](04-review-and-decisions.md), which takes precedence.

Written 2026-12-22, after about five months without work on the project.
Read this first. The options and trade-offs are in
[02-strategy.md](02-strategy.md); the evidence for the message bugs is in
[03-message-flow-findings.md](03-message-flow-findings.md).

How far to trust each statement:

- **[run]** I ran something and saw it.
- **[source]** I read it in source code or upstream documentation.
- **[unverified]** Below the project's 95% bar. Check before relying on it.

Nothing here was tested against a live Freenet node or a real XMPP client.

## The short version

1. The gateway worked in July with riverctl 0.2.7 and Slidge 0.4.1. Current
   versions are riverctl 0.2.36 and Slidge 0.6.0.
2. **The riverctl upgrade is not optional.** River has moved its rooms to new
   contract addresses since July, and 0.2.7 cannot follow. [source]
3. **The Slidge upgrade is a port, not a version bump.** riverjabber does not
   import on 0.6.0. [run]
4. The repeated messages and the `2👍` are both bugs in our gateway. I
   reproduced both, and I know the causes. [run]
5. Reactions can now be done properly: riverctl reports who reacted. [source]
6. DMs have not improved in the way we need. There is still no live DM stream;
   your request for one, river #579, is still open. [source]

## How the project got here

| When (2026) | What happened |
|---|---|
| 25 May | Project starts, first with raw slixmpp |
| 28-29 May | Detour through IRC (Ergo and Biboumi), then a complete restart |
| 31 May | Move to Slidge, the base ever since |
| June | Package layout, join and rooms commands, quoted replies, tests |
| 9 July | v0.2.0 |
| mid July | Slidge 0.4; ADRs 021-024: message ids, de-duplication, edits, reactions |
| 31 July | DM branch written; ADR-027 and ADR-028 written; work stops |

**What it is:** a gateway for one person on one machine. Prosody talks to our
Slidge component, which runs `riverctl` as a subprocess to read and write River
rooms.

**Where it was going:** River as a normal part of your XMPP client. Rooms, edits
and reactions came first, then DMs, then better echo handling (ADR-027) and
correct reaction names (ADR-028).

**Where it stopped:** `master` has rooms, edits and reactions. The branch
`origin/hermes/implement-dm-bridging` adds DMs in 17 commits, is not behind
master, and is not merged. ADR-027 and ADR-028 are plans with no code.

Tests on Slidge 0.4.1: 32 pass on master and 45 on the DM branch. [run] They
cover only output parsing. None of them covers sending, echoes, reactions or DM
delivery, so they could not have caught the bugs below.

## Your four annoyances, explained

### 1. Your own messages repeating

There are two separate faults, and both are ours. [run]

- **Every message you send is archived twice.** Slidge archives the copy it
  reflects to you, as `you`. When River's echo arrives, our code archives it
  again as `you.HASH8`, under a different id.
- **jabber.el 0.16.0 keeps both copies**, because the id and the sender both
  differ. [run, against its database code only] When it catches up from the
  room archive, your message can appear a second time.

This fits what you described, but I have not watched it happen in a jabber.el
buffer, and you ran an older version in July. Treat it as the leading
explanation, not a proven one.

Related faults in the same code:

- **Edits and reactions can hit the wrong message.** If River's echo arrives
  before `riverctl message send` returns, our queue of pending ids shifts by one
  and stays shifted. ADR-023 calls that order impossible, but nothing in
  riverctl's source rules it out. [run with a fake riverctl; how often it
  happens on a real node is unverified]
- **Some of your messages never appear.** Anything you send from the River web
  UI with the same identity is archived but never shown live. [run]
- **Replayed history gets today's date.** River's timestamps are ignored. [run]

### 2. Reactions

`2👍` is the gateway sending your one reaction twice: once from you, and once
under the name of **the person who wrote the message**. [run] jabber.el counts
senders, so it shows 2. Gajim receives the same two stanzas; how it displays
them is unverified.

It also explains why you could not see who reacted: the name was always the
message's author. River's `reaction` event names the author, not the reactor.
The list of reactors reached riverctl 0.2.9 just as work stopped; you ran 0.2.7.

One more bug: removing one of several emojis never reaches River. [run]

### 3. People were never properly "puppeted"

Your memory is right. A River user exists in XMPP only after they speak, only in
memory, and only as a room nickname. There is no member list, no join or leave,
and no contact behind the name. ADR-011 chose this to avoid Slidge database
crashes.

Slidge can do what you wanted. matridge, its Matrix gateway, makes every Matrix
user a contact and every room member a participant backed by that contact.
[source] In July riverctl gave us no membership events. Now it does.

### 4. The DM swamp

The confusion came from the ground, not from you. River DMs live inside a room's
state, riverctl cannot stream them, and XMPP expects one contact per person
while River gives a person a different key in each room. The branch does the
sending side, plus a manual `check-dms`. I treat it as untested.

## The distance: riverctl 0.2.7 to 0.2.36

| Change | Since | What it means for us |
|---|---|---|
| Rooms re-keyed; clients follow a pointer record | 0.2.11 | 0.2.7 is cut off |
| `message send` returns `message_id` | 0.2.9 | The base for a real echo fix |
| `reactors`: emoji to member ids | 0.2.9 | Correct reaction names |
| Full verifying keys in members, messages and stream | 0.2.13-0.2.15 | Safe identity; short ids can be forged |
| Stream exits with status 75 on a re-key | 0.2.18 | We must restart it (we do, by luck) |
| `mentions` | 0.2.32 | XMPP mentions become possible |
| `--events members,nicknames,...` | 0.2.34 | Joins, leaves and renames |
| Post-quantum DMs and room secrets | 0.2.35 | Some people cannot receive DMs until their client updates |

Sources: [changelog][rcl], [README][rcr].

The commands and JSON fields our code depends on still exist. [source] I have not
run riverctl 0.2.36 itself.

### Is there a better DM mechanism now?

**Not directly.** `dm send`, `list`, `invite`, `purge` and `accept` are what we
had. There is no `dm stream`, and `--events` has no DM kind.

**There is a promising direction.** River [#610][i610] proposes making a private
room for two the place where DMs happen. It is open, not built. But riverctl can
already create a private room and invite someone to it by DM, and riverjabber
already bridges rooms.

### Can reactions be done better now?

**Yes.** `reactors` gives the complete list of who reacted with what. One gap:
stream `message` events still lack it ([#684][i684]), so reactions that existed
before we connected need `message list --format json`.

## The distance: Slidge 0.4.1 to 0.6.0

The import fails at once with `No module named 'slidge.group'`. [run] Beyond
renames, these matter most: [source]

- `archive_only`, `get_participant()`, `by_legacy_id()`, `update_info()` and
  public occupant ids are gone. We use all of them.
- Participants are now stored permanently, and `fill_participants()` runs once
  per room, not once per start. **We start the River stream inside it, so after
  the first restart no messages would arrive.**
- `echo()` now archives your message under its River id if `on_message()` returns
  it. That removes the double archiving at its root.
- It needs Python 3.13. This machine has 3.13.5.

## Where the docs disagree with the code

The code is right in each case.

| Document | Says | Code |
|---|---|---|
| ADR index | Stops at 026 | 027 and 028 exist |
| ADR-013 / ADR-022, 023 | 100 / 500 initial messages | 2000 |
| ADR-021 | Passes River's time as `when=` | Does not |
| ADR-023 | Echo cannot arrive before send returns | Not guaranteed |
| ADR-025 on master | No DM code exists | The branch has it |
| ADR-007 | Reactions deferred | Implemented |
| ADR-004 | `room leave` is a stub | It now removes local credentials |
| `architecture.md` | Slidge 0.3.11, `riverjabber.py` | 0.4.1, a package |
| `testing.md` | 14 tests | 32 |
| `dispvm-testing.md` | Content-hash echo suppression | Removed by ADR-022 |

[rcl]: https://github.com/freenet/river/blob/420208108def11eb290fe5d854f62d69ecbee2db/cli/CHANGELOG.md
[rcr]: https://github.com/freenet/river/blob/420208108def11eb290fe5d854f62d69ecbee2db/cli/README.md
[i610]: https://github.com/freenet/river/issues/610
[i684]: https://github.com/freenet/river/issues/684
