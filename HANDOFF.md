# Handoff

Written on commit: 58beea3
Date: 2026-12-23
Branch: `claude/guides`, ready for the user to merge

## What we are doing

The features work, and each client has a guide. Real use comes next. Never skip tests
or reviews.

## Questions for the user

None.

## Next steps, in order, one session each

1. Try the README's steps for July users on copies.
2. The user installs riverjabber on another qube, by the README and a guide. The July
   version is there. The user owns no rooms with that identity. Never tried: the `apt`
   and `flatpak` commands.

Keep README.org and the guides current.

## Small things seen

- Correcting a message to only blanks deletes it, then sends a blank correction
  (tested).
- Profanity: a correction that failed, then a gateway restart: `/correct` fails until
  the user writes a new message (tested). It keeps showing refused text (tested).
- Direct messages: Gajim shows a refused deletion as done (tested).
- Two reactions within a second: jabber.el can drop the first (source).
- Reactions vanish while only their own key is missing (source).
- Slidge's `create-group` is untried.
- Registering twice stops the gateway, a Slidge bug (tested).
- One key in two rooms: the name flips at every look (tested).
- "Member: joined the room" stays if the name was unreadable then (tested).
- Editing a reply that went out as text removes its quote (tested).
- A new version of River's room contract that lacks a message, but has newer ones,
  could hide it (source).
- Direct messages from someone without a River nickname stay hidden (source).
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
Not together with a lab. One test has the time in its name: leave out its brackets.
Both kinds of `lab.py` can run together, 4 minutes. `busy.py` starts its own Freenet
node. `lab.py` needs the real one: start it with the command it prints.
