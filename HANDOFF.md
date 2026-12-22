# Handoff

Written on commit: ec7823c
Date: 2026-12-22
Branch: `claude/feature-list`, to be merged by the user; then start a new one

## What we are doing

Porting riverjabber to Slidge 0.6.0 and the current `riverctl` in one step, then
fixing its message bugs. **No gateway code has changed yet.**

## Next steps, in order

1. **Lab script**: one script that sets up the lab and checks join, send and
   receive. The pieces are in `lab/` (see below).
2. **The feature list, as tests**: one per behaviour in DESIGN.md, named in plain
   words and expected to fail until it works. Include the known bugs, starting
   from the fake `riverctl` in the old message-flow findings. Leave out DMs until
   they are designed. Show the user the list of names before writing the tests.
3. **Port to Slidge 0.6.0.** It does not import there yet. Done when
   `pyproject.toml` asks for Slidge 0.6.0 and Python 3.13, the tests pass, and
   the lab check passes. Trap: 0.6.0 fills participants only once per room, so the
   stream must no longer start in `fill_participants()`. Cut the long
   comments and their `ADR-0xx` mentions along the way. Then write new, short
   install instructions and service files; the old ones are at `7f15edf`.
4. One `riverctl` folder per XMPP account. Today all accounts share one, so a second
   account cannot join a room the first is in.
5. Echoes, order, losses and timestamps
6. Members as contacts, with their real roles. First decide how to build an address from a River key.
   Check that jabber.el copes when the room changes the user's name.
7. Reactions, and standard replies
8. DMs, after a design session. The tag `archive/dm-bridging`
   holds untested July work; its `dm send` and `dm list` wrappers are reusable.

## Waiting for the user

Nothing right now.

## Not tested yet

Private rooms, busy rooms, messages that arrive late with an older timestamp, and
whether the user's old River memberships still exist.

## Old study, in git

`git show ddfcb8a:docs/refresh-2026-12/<file>`

- `01-orientation.md`: what changed in Slidge and riverctl
- `02-strategy.md`: echo design, sources
- `03-message-flow-findings.md`: the bugs, where they are, the fake `riverctl`
- `04-review-and-decisions.md`: live results

## On this machine only

`~/.local/share/riverjabber-dev/` holds the test identities, Python environments
and `lab/`. Tests (use `slidge-0.6.0` after the port):

```
~/.local/share/riverjabber-dev/slidge-0.4.1/bin/python -m pytest tests/
```

Freenet: `systemctl --user status freenet-dev`. It does not survive a reboot.
