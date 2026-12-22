# Handoff

Written on commit: 9e86951
Date: 2026-12-22
Branch: `claude/project-refresh`

## What we are doing

Bringing riverjabber back after five months: porting it to Slidge 0.6.0 and the
current `riverctl` in one step, then fixing its message bugs. The study is
finished. **No gateway code has changed yet.**

## Next step

Port to Slidge 0.6.0. The [orientation](docs/refresh-2026-12/01-orientation.md)
lists the removed functions. The port is done when, on 0.6.0:

- `pyproject.toml` asks for Slidge 0.6.0 and Python 3.13
- all tests pass, including new ones that use the fake `riverctl`
- jabber.el in the lab can join a room, send and receive

Until the import works, only the parsing tests on 0.4.1 can pass. That is
expected. Then, each working before the next:

1. Echoes, order, losses and timestamps
2. Members as contacts. The user's own name gets the suffix too, so check that
   jabber.el copes when the room changes the name it joined with. First decide how an XMPP address is built from a River
   key; keys are case-sensitive and addresses are not.
3. Reactions
4. DMs, after a design session with the user. `origin/hermes/implement-dm-bridging`
   holds untested July work; its `dm send` and `dm list` wrappers are reusable.

One trap: Slidge 0.6.0 fills participants only once per room, so the message
stream must no longer start in `fill_participants()`.

## Waiting for the user

- Review of `AGENTS.md`, `docs/DESIGN.md` and this file, before the port starts
- A trial of these files: a fresh agent reads them and explains the project. If
  it does well, delete `docs/decisions/` after checking nothing true is lost, and
  fix the links to it in the README, docs, code and tests.

## Useful now, deleted after the port

- [Review and decisions](docs/refresh-2026-12/04-review-and-decisions.md): live
  results, open questions, and how to protect the user's chat history during the
  switch
- [Strategy](docs/refresh-2026-12/02-strategy.md): upstream changes
- [Message flow](docs/refresh-2026-12/03-message-flow-findings.md): the bugs, and
  a fake `riverctl` to turn into tests

## On this machine only

`~/.local/share/riverjabber-dev/` holds the test identities, Python environments
and a private Prosody and jabber.el lab. Run the tests with:

```
~/.local/share/riverjabber-dev/slidge-0.4.1/bin/python -m pytest tests/
```

After the port, use `slidge-0.6.0` in that path instead.

Freenet: `systemctl --user status freenet-dev`. It does not survive a reboot.
