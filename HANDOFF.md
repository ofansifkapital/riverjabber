# Handoff

Written on commit: 5de32dd
Date: 2026-12-23
Branch: `claude/direct-messages`, ready for the user to merge

## What we are doing

The remaining work after the port to Slidge 0.6.0. Never skip tests or reviews for
speed.

## Questions for the user

None.

## Next steps, in order

1. Have a fresh agent review the last corrections, commit 5de32dd.
2. Profanity (installed) in the lab.

Keep README.org's status current.

## Small things seen

- Two reactions within a second: jabber.el can drop the first (tested).
- Reactions vanish while only their own key is missing (source).
- Typing notices in rooms get an error reply (tested).
- Registering twice stops the gateway, a Slidge bug (tested).
- Someone with one key in two rooms: their name flips at every look (tested).
- "Member: joined the room" stays if the name was unreadable then (tested).
- A late key was tested only with the fake.
- Editing a reply that went out as text, because River had lost the original,
  removes its quote (tested).
- A new version of River's room contract that lacks a message, but has newer ones,
  could hide it (source).
- Slidge's `help` also lists `create-group`, which nobody has tried.
- Direct messages: someone without a nickname in River is not listed, so theirs
  stay hidden (source). A reply from a client that adds no quote has none (tested).
  Prosody gives them only to the client with the highest priority (tested).
- Once, in a private lab room, a deletion did not reach one of two accounts, with
  no error in the log. Four more runs passed. Perhaps River's stream missed it; the
  regular look finds it only after someone writes again (source).
- DM invitations and forged ids were tested only with the fake.

## On this machine only

```
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python -m pytest tests/
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python lab/lab.py [--private]
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python lab/busy.py
```

Deal the single tests over 15 groups and run five at once (`xargs -P5`): 5 minutes.
There are two cores, so not with a lab. Both kinds of `lab.py` can run together, 3
minutes. `busy.py` starts its own Freenet node. `lab.py` needs the real one, which
does not survive a reboot: start it with the command it prints.
