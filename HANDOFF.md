# Handoff

Written on commit: 3ca6d77
Date: 2026-12-23
Branch: `claude/profanity`, ready for the user to merge

## What we are doing

The features work. Guides and real use come next. Never skip tests or reviews.

## Questions for the user

None.

## Next steps, in order, one session each

1. Have a fresh agent review the last corrections, commit 3ca6d77. Then write a guide
   for each client, with lab screenshots: log in, register, accept an invitation,
   enter; write, correct, reply, react, delete; direct messages; what differs. First
   try the README's installation, whose systemd services have never run, and log in by
   hand: the lab scripts it. ImageMagick can mark pictures.
2. Try the README's steps for July users on copies.
3. The user installs riverjabber on another qube, by the guide. The July version is
   there. The user owns no rooms with that identity.

Keep README.org current.

## Small things seen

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
- Profanity: once, `/msg NAME` opened a chat inside the room, which the gateway
  refuses. After a refused correction, the next probably fails (assumed).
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
