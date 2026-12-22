# Handoff

Written on commit: 026bb6f
Date: 2026-12-22
Branch: `claude/lab-script`, to be merged by the user; then start a new one

## What we are doing

Porting riverjabber to Slidge 0.6.0 and the current `riverctl` in one step, then
fixing its message bugs. **No gateway code has changed yet.** The lab script is
done and reviewed.

## Next steps, in order

1. **The feature list, as tests**: one per behaviour in DESIGN.md, named in plain
   words and expected to fail until it works. Include the known bugs, starting
   from the fake `riverctl` in the old message-flow findings. Leave out DMs until
   they are designed. Show the user the list of names before writing the tests.
2. **Port to Slidge 0.6.0.** It does not import there yet. Done when
   `pyproject.toml` asks for Slidge 0.6.0 and Python 3.13, and the tests and the
   lab pass. Trap: 0.6.0 fills participants only once per room, so the stream
   must not start in `fill_participants()`. Room links wrongly assume the
   gateway is `riverjabber.localhost`. Cut long comments and `ADR-0xx` mentions.
   When `join` becomes `invite-accept`, change `lab/lab.py` too. Then write new,
   short install instructions and service files; the old ones are at `7f15edf`.
3. One `riverctl` folder per XMPP account. Today all accounts share one, so a second
   account cannot join a room the first is in.
4. Echoes, order, losses and timestamps
5. Members as contacts, with real roles. First decide how to build an address
   from a River key. Check that jabber.el copes when the room changes the user's
   name; `lab/lab.py` expects `alice` until then.
6. Reactions, and standard replies
7. DMs, after a design session. The tag `archive/dm-bridging` holds untested July
   work; its `dm send` and `dm list` wrappers are reusable.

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

`~/.local/share/riverjabber-dev/` holds the Python environments, and the first
lab's order and reaction checks in `lab/`. Use `slidge-0.6.0` after the port:

```
~/.local/share/riverjabber-dev/slidge-0.4.1/bin/python -m pytest tests/
~/.local/share/riverjabber-dev/slidge-0.4.1/bin/python lab/lab.py
```

Freenet does not survive a reboot; `lab.py` then says how to start it.
