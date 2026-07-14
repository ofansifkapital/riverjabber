# ADR-010: Proper Python package

## Status
Accepted

## Context
During prototyping, the gateway was run with `PYTHONPATH` hacks and `-I` flags. This is fragile and undocumented. A proper package structure makes installation, dependency management, and startup reliable.

## Decision
riverjabber is structured as a Python package (`riverjabber/__init__.py`) with `pyproject.toml` declaring metadata and dependencies.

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
