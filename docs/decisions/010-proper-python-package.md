# ADR-010: Proper Python package

## Status
Accepted

## Context
During prototyping, the gateway was run with `PYTHONPATH` hacks and `-I` flags. This is fragile and undocumented. A proper package structure makes installation, dependency management, and startup reliable.

## Decision
riverjabber is structured as a Python package (`riverjabber/__init__.py`) with `pyproject.toml` declaring metadata and dependencies.

The package was initially a single `__init__.py` file. It was later
split into focused modules (ADR-010 was written before the split; the
split was a pure refactoring with no ADR of its own):

- `__init__.py`   — slidge class hierarchy (RiverGateway, RiverSession,
  RiverMUC, RiverParticipant, RiverRoster, RiverBookmarks) and re-exports
  of pure functions for test compatibility.
- `settings.py`   — shared constants (CONFIG_DIR, RIVERCTL_PATH). Named
  `settings` not `config` because slidge's `main()` looks for a `config`
  attribute on the legacy module and introspects uppercase names as
  slidge config options (`slidge/main.py:154-155`, `slidge/util/conf.py`).
- `riverctl.py`   — riverctl subprocess wrappers + all pure parsing
  functions (`_parse_room_list_output`, `_apply_reply_to`,
  `_parse_stream_event`, `_parse_owner_key_from_invite_output`).
- `stream.py`     — `handle_stream(muc)`: the incoming JSONL event loop.
  ADR-022–024 modify this file. `RiverMUC.stream_from_river()` is a
  thin wrapper delegating to `handle_stream(self)`.
- `commands.py`   — `CmdJoin`, `CmdRooms` chat commands.

This allows:

- `pip install -e .` (editable; slidge finds the module without `PYTHONPATH`).
- Clean dependency management (`slidge` declared in `pyproject.toml`).
- venv at `~/.local/share/riverjabber/venv/` (outside the repo).

The gateway is started via slidge's entry point:

```
~/.local/share/riverjabber/venv/bin/slidge \
  --legacy-module riverjabber \
  --jid riverjabber.localhost \
  --secret component_secret \
  --server 127.0.0.1 \
  --port 5347 \
  --home-dir ~/.local/share/riverjabber/slidge
```

No `PYTHONPATH` or `-I` flags needed.

## Consequences

- Installation is reproducible and standard.
- The venv lives outside the repo, so the repo stays clean of environment artifacts.
- The entry point is explicit and documented, avoiding implicit environment setup.
- Upgrading slidge is a `pip install` operation, not a path-management operation.
