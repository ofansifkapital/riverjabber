# Handoff

Written on commit: 3ca6d77
Date: 2026-12-23
Branch: `claude/profanity`, ready for the user to merge

## What we are doing

The planned features work. Real use comes next.
Never skip tests or reviews for speed.

## Questions for the user

None.

## Next steps, in order, one session each

1. Have a fresh agent review the last corrections, commit 3ca6d77. Then install
   riverjabber on this machine by the README, with a new account. The systemd
   services have never run.
2. A guide for each client, with screenshots by the lab: log in, register, accept an
   invitation, enter; write, correct, reply, react, delete; direct messages; what
   differs. Log in by hand first: the lab scripts it. ImageMagick (installed) draws
   boxes and underlines (tested).
3. The user's July history, by the untried steps in DESIGN.md.

Keep README.org's status current.

## Small things seen

- Two reactions within a second: jabber.el can drop the first (source).
- Reactions vanish while only their own key is missing (source).
- Nobody has tried Slidge's `create-group`.
- Registering twice stops the gateway, a Slidge bug (tested).
- One key in two rooms: the name flips at every look (tested).
- "Member: joined the room" stays if the name was unreadable then (tested).
- Editing a reply that went out as text removes its quote (tested).
- A new version of River's room contract that lacks a message, but has newer ones,
  could hide it (source).
- Direct messages: someone without a nickname in River is not listed, so theirs
  stay hidden (source). Prosody gives them only to the client with the highest
  priority (tested).
- Once, in a private lab room, a deletion did not reach one of two accounts.
- Profanity: once, `/msg NAME` opened a chat inside the room, which the gateway
  refuses. If River refuses a correction, the next one probably fails too (assumed).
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
