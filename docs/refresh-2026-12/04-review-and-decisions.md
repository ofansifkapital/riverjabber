# Review and decisions (22 December 2026)

What the user and Claude Code decided while reviewing documents 01 to 03, and
what we learned from testing that day. **Where this document disagrees with
01 to 03, this one is right.**

Labels: **[live]** real Freenet 0.2.179 and riverctl 0.2.36, with test
identities on one node; **[run]** a test without a live River; **[source]** read
in the code, not run.

## Goals and ground rules

- riverjabber should do for River what slidgnal and matridge do for Signal and
  Matrix, and be dependable for daily use from jabber.el.
- Keep it spartan, minimal and manageable. If a small feature starts to need
  real complexity, stop and discuss it.
- A clean local chat history matters a great deal. Nothing we do may duplicate,
  misdate or lose messages in the user's jabber.el database.
- Use official Slidge and riverctl releases. We maintain no copies of them.
- The ADRs and other docs written before December 2026 are history, not rules.
- A new AI agent must be able to pick the project up from the repository alone.

## Decisions

1. **Clean break.** Move to Slidge 0.6.0 and the latest riverctl together, then
   fix bugs there. Slidge 0.4.1 is retired. This replaces the "middle path" in
   document 02.
2. **Order.** Echo handling comes before DMs.
3. **People.** Each River member becomes an XMPP contact but is never added to
   the roster (`is_friend` stays off, as in matridge).
4. **Identity.** A person is their full verifying key, never their nickname. The
   same person in two rooms normally has two keys and appears as two people. We
   never link them.
5. **Displayed names** are always `nickname.XXXXXXXX`, using River's member id,
   even when no names clash. Nicknames can be reused by someone else later, and
   the history must show the difference.
6. **DMs.** Short exchanges use in-room DMs, checked by the gateway itself; the
   manual `check-dms` goes. Longer talks use a private room for two, which is an
   ordinary room. Details wait for a separate session.
7. **Command names follow riverctl, with dashes for spaces:** `room-list`,
   `room-create`, `invite-accept`, `dm-invite`. Slidge reads only the first word
   as the command, and its own commands use dashes too. [source] Today's `join`
   becomes `invite-accept`, because riverctl's `room join` is a different
   command. Today's `rooms` becomes `room-list`.
8. **Private rooms** are created from riverjabber with the matching commands
   (`room-create`, then `dm-invite`). If a step fails, show the exact riverctl
   command to run by hand.
9. **Replay** delivers only what the client is missing.
10. **Reactions made before the gateway started** get their names from one
    `message list` request per stream start.
11. **Deputies and bans** come later. They are wanted, not rejected.

## Facts behind the decisions

**The suffix is not proof of identity.** It is 40 bits of a non-cryptographic
hash. An accidental match among 1,000 members is about 1 in 2.2 million, but
someone with a strong GPU could probably make a matching key in hours. (That
speed is an assumption, not a measurement.) So compare full keys in code.

**ADR-011 no longer applies.** Stored members on Slidge 0.6.0 survived repeated
and simultaneous sightings, a simulated restart, and two people with the same
nickname. [run]

**Room addresses must not become contacts.** Clients query room addresses before
joining, and the old gateway once created stray contacts that way. The new
roster must accept only known River members.

**`slidge.sqlite` and `jabber.db` are separate.** The first is the gateway's; the
second holds all of the user's chats. A fresh Slidge database deletes nothing
from jabber.el.

**jabber.el 0.16.0 already replays correctly.** It asks for no history on
joining, then for what came after the last message it has. [source] Rejoining
with nothing new added nothing, even after a gateway restart. [live]

Two limits remain:

- River keeps the newest 100 messages per room by default, so a long outage can
  lose messages. Accepted.
- Slidge finds newer messages by timestamp. One that arrives late with an older
  timestamp could be skipped while the client is offline. [source] To be tested.

## Protecting the user's chat history

Turning members into contacts changes the sender id that jabber.el compares, so
replayed old messages could be stored again. [source] Before the real switch:

1. Try the switch in the test setup and count stored messages.
2. With Emacs closed, back up `jabber.db`, and work on a copy.
3. List the exact River chats to delete, and get the user's approval.
4. Delete them with `jabber-db-delete-peer-messages`, then check that every other
   message is unchanged.
5. Swap the copy in only if that check passes. Keep the backup.

On an invented database this removed only the River chats, left lookalike
addresses alone, and kept every other message identical. [run]

## The old gateway on the real chain

Unchanged July code on Slidge 0.4.1, with Freenet, riverctl, Prosody 13.0.8 and
jabber.el 0.16.0. [live]

| Behaviour | Result |
|---|---|
| Own messages | Shown twice after rejoining: `alice` and `alice.C4YTENOK` |
| One 👍 on Bob's message | Shown as `2👍`, credited to both Bob and Alice |
| Removing one of two emojis | River keeps both |
| Message from another client, same identity | Not shown until rejoining |
| Message dates | Time the gateway first saw it, not River's time |
| Edit mapping, 25 messages sent one at a time | 25 right |
| Edit mapping, 25 sent in a burst | 2 right, 22 wrong, 1 missing |
| Edit mapping, about 0.02 s extra delay per send | 3 of 3 wrong |
| Six messages sent quickly | Stored in River as 1, 3, 5, 0, 2, 4 |
| A rejected edit | Twice River kept the original; once jabber.el still showed it as edited |

The last two rows are new bugs. So the echo lock must also keep messages in the
order they were sent. We did not see an edit change the wrong message in River;
the two we tried were rejected.

Reactors, message ids and `dm list` also work as document 02 describes. [live]

## Test setup

Everything is under `~/.local/share/riverjabber-dev/`, outside the repository
and only on the machine where it was made:

- `river-alice`, `river-bob`: throwaway identities in a throwaway room
- `slidge-0.4.1`, `slidge-0.6.0`: Python environments
- `live/`: riverctl timing check, and the member test for Slidge 0.6.0
- `lab/`: private Prosody (ports 15222 and 15347), a separate jabber.el driven by
  script, the old gateway's start script, and the check for order and edit
  mapping

The useful checks should move into the repository as tests for the new version.
Freenet runs as the user service `freenet-dev`, with telemetry and auto-update
off. It does not restart after a reboot.

## Still open

- Late messages with older timestamps
- Private rooms, and everything about DMs
- How contact addresses are built from River keys
- Behaviour in busy rooms and between machines
- Whether the user's old River memberships still exist (probably pruned)
- Project memory: ADRs, `AGENTS.md`, and handover to another agent
