# Handoff

Written on commit: 33f9d5c
Date: 2026-12-23
Branch: `claude/feature-tests`, for the user to merge; then start a new one

## What we are doing

Porting riverjabber to Slidge 0.6.0 and the current `riverctl` in one step, then
fixing its message bugs. **No gateway code has changed yet.** The approved feature
list is now tests, reviewed and corrected; `pytest -rx` shows what is missing.

## Next steps, in order

1. **Port to Slidge 0.6.0.** It does not import there yet. Done when
   `pyproject.toml` asks for Slidge 0.6.0 and Python 3.13, and the tests and the
   lab pass. Trap: 0.6.0 fills participants only once per room, so the stream
   must not start in `fill_participants()`. Fix the room links, and rename the
   commands here, in `lab/lab.py` and in `tests/stand_in.py`.
   Make the code smaller: one helper to run `riverctl`, small functions instead
   of `handle_stream`, short comments, no `ADR-0xx`, no needless new files.
   Then write short install instructions and service files; old ones: `7f15edf`.
2. One `riverctl` folder per XMPP account.
3. Echoes, order, losses and timestamps, the stuck first message and the 7-day
   archive. With River's time, a late message is lost if the client has already
   caught up past a newer one: solve both together. Ask the user to install
   `faketime` in the template, to see if real River delivers late messages.
   After a refused edit, send the old text again: jabber.el does not undo it.
4. Members as contacts, with real roles. First decide how to build an address
   from a River key. Check that jabber.el copes when the room changes the user's
   name; `lab/lab.py` expects `alice` until then. Renames are low priority.
5. Reactions, standard replies and deletions. jabber.el deletes through
   moderation (`on_moderate`).
6. DMs, after a design session. The tag `archive/dm-bridging` holds untested July
   work; its `dm send` and `dm list` wrappers are reusable.
7. Profanity as a second client in the lab: join, send, receive, no doubles.

While fixing the main bugs, add checks for them to the lab.

## Not tested yet

Private rooms, busy rooms, and whether the user's old River memberships exist.

## On this machine only

`~/.local/share/riverjabber-dev/` holds the Python environments. Use
`slidge-0.6.0` after the port:

```
~/.local/share/riverjabber-dev/slidge-0.4.1/bin/python -m pytest tests/
~/.local/share/riverjabber-dev/slidge-0.4.1/bin/python lab/lab.py
```

Freenet does not survive a reboot; `lab.py` then says how to start it. Old study:
`git show ddfcb8a:docs/refresh-2026-12/`
