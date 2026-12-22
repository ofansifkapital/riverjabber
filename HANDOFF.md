# Handoff

Written on commit: 3918dbe
Date: 2026-12-22
Branch: `claude/project-refresh`

## What we are doing

Bringing riverjabber back after five months: porting it to Slidge 0.6.0 and the
current `riverctl` in one step, then fixing its message bugs. The study is
finished. **No gateway code has changed yet.**

## Next step

Port to Slidge 0.6.0. It does not import there yet (`slidge.group` is gone).
Then, each working before the next:

1. Echoes, order, losses and timestamps
2. Members as contacts
3. Reactions
4. DMs, after a design session with the user

One trap: Slidge 0.6.0 fills participants only once per room, so the message
stream must no longer start in `fill_participants()`.

## Waiting for the user

- Review of `AGENTS.md`, `docs/DESIGN.md` and this file, before the port starts
- A trial of these files: a fresh agent reads them and explains the project. If
  it does well, delete `docs/decisions/` after checking nothing true is lost.

## Useful now, deleted after the port

- [Review and decisions](docs/refresh-2026-12/04-review-and-decisions.md): live
  results, open questions, and how to protect the user's chat history during the
  switch
- [Strategy](docs/refresh-2026-12/02-strategy.md): upstream changes
- [Message flow](docs/refresh-2026-12/03-message-flow-findings.md): the bugs, and
  a fake `riverctl` to turn into tests

## On this machine only

`~/.local/share/riverjabber-dev/` holds the test identities, Python environments
and a private Prosody and jabber.el lab. Existing tests need the old version:

```
~/.local/share/riverjabber-dev/slidge-0.4.1/bin/python -m pytest tests/
```

Freenet: `systemctl --user status freenet-dev`. It does not survive a reboot.
