# Handoff

Written on commit: c88427b
Date: 2026-12-24
Branch: `claude/lab-gaps`, ready for the user to merge

## What we are doing

The user has used riverjabber daily with jabber.el since 2026-12-24, and works on
another project until January. Never skip tests or reviews.

## Questions for the user

What feels wrong in daily use?

## Next steps, in order, one session each

1. Fix what the user reports from daily use.
2. For agents on a new machine: explain the Python environment, list the lab's
   programs, and script the guides' pictures (the scripts are lost).
3. Choose with the user from "Wanted later" in DESIGN.md.

Never tried: the `apt` and `flatpak` commands, and Slidge's `create-group`.

## Small things seen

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

## On this machine only

```
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python -m pytest tests/
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python lab/lab.py [--private]
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python lab/busy.py
```

Deal the tests over 15 groups, five at once (`xargs -P5`): 6 minutes.
Not during a lab. One test has the time in its name: leave out its brackets.
Both `lab.py` kinds can run together, 4 minutes. `busy.py` starts its own Freenet
node. `lab.py` needs the real one: start it with the command it prints.
