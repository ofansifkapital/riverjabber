# Handoff

Written on commit: 0062c80
Date: 2026-12-22
Branch: `claude/feature-tests`, to be merged by the user; then start a new one

## What we are doing

Porting riverjabber to Slidge 0.6.0 and the current `riverctl` in one step, then
fixing its message bugs. **No gateway code has changed yet.** The user approved
the feature list, and it is now tests; `pytest -rx` shows what is still missing.

## Next steps, in order

1. **Act on the fresh agent's review of the tests**, if this line is still here.
2. **Port to Slidge 0.6.0.** It does not import there yet. Done when
   `pyproject.toml` asks for Slidge 0.6.0 and Python 3.13, and the tests and the
   lab pass. Trap: 0.6.0 fills participants only once per room, so the stream
   must not start in `fill_participants()`. Fix the room links, and rename the
   commands here, in `lab/lab.py` and in `tests/stand_in.py`. Cut long comments
   and `ADR-0xx` mentions. Then write new, short install instructions and service
   files; the old ones are at `7f15edf`.
3. One `riverctl` folder per XMPP account.
4. Echoes, order, losses and timestamps, with the stuck first message and the
   7-day archive. Using River's time makes late messages disappear, because
   Slidge catches up by time: solve both together. Ask the user to install
   `faketime` in the template, to see if real River delivers late messages.
   After a refused edit, send the old text again: jabber.el does not undo it.
5. Members as contacts, with real roles. First decide how to build an address
   from a River key. Check that jabber.el copes when the room changes the user's
   name; `lab/lab.py` expects `alice` until then. Renames are low priority.
6. Reactions, standard replies and deletions
7. DMs, after a design session. The tag `archive/dm-bridging` holds untested July
   work; its `dm send` and `dm list` wrappers are reusable.
8. Profanity as a second client in the lab: join, send, receive, no doubles.

While fixing the main bugs, add checks for them to the lab.

## Waiting for the user

Nothing right now.

## Not tested yet

Private rooms, busy rooms, and whether the user's old River memberships still
exist.

## On this machine only

`~/.local/share/riverjabber-dev/` holds the Python environments. Use
`slidge-0.6.0` after the port:

```
~/.local/share/riverjabber-dev/slidge-0.4.1/bin/python -m pytest tests/
~/.local/share/riverjabber-dev/slidge-0.4.1/bin/python lab/lab.py
```

Freenet does not survive a reboot; `lab.py` then says how to start it. Old study:
`git show ddfcb8a:docs/refresh-2026-12/`
