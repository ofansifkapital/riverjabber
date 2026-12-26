# Handoff

Written on commit: eb99990
Date: 2026-12-26
Branch: `claude/pi-instructions`, for the user to merge before Hermes starts

## What we are doing

Hermes Agent takes over ("Upkeep" in DESIGN.md). It has explained the project and run
all tests. The user uses riverjabber daily, with jabber.el. Never skip tests or reviews.

## Questions for the user

What feels wrong in daily use?

## Next steps, in order, one session each

1. Hermes repairs a test that is too quick:
   `test_a_deletion_also_names_the_edits` in `tests/test_deleting.py`. It waits for the
   first of two deletions, then checks for both. The gateway is right (tested): change
   only the test. In a copy outside the repository, show that it now passes when the
   second deletion comes half a second late, and still fails if it never comes.
2. Claude reviews that branch, and the user merges it.
3. Hermes fixes what the user reports from daily use.
4. Choose with the user from "Wanted later" in DESIGN.md.

Never tried: the `apt` and `flatpak` commands, and Slidge's `create-group`.

## Small things seen

"Tested" means that someone tried it here. Most have no automatic test.

- Correcting a message to only blanks deletes it, then sends a blank correction
  (tested).
- Profanity: a correction that failed, then a gateway restart: `/correct` fails until
  the user writes a new message (tested). It keeps showing refused text (tested).
- DMs: Gajim shows a refused deletion as done (tested).
- jabber.el can drop the first of two quick reactions (source).
- Reactions vanish while only their own key is missing (source).
- jabber.el asks for the nickname again at the link of a room you are in.
- Registering twice stops the gateway, a Slidge bug (tested).
- One key in two rooms: the name flips at every look (tested).
- "Member: joined the room" stays if the name was unreadable then (tested).
- Editing a reply that went out as text removes its quote (tested).
- A new version of River's room contract that lacks a message, but has newer ones,
  could hide it (source).
- DMs from someone without a River nickname stay hidden (source).
  Prosody gives them only to the client with the highest priority (tested).
- Once, in a private room, a deletion did not reach one of two accounts.
- Late keys, DM invitations and forged ids were tested only with the fake.
