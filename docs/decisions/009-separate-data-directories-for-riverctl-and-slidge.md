# ADR-009: Separate data directories for riverctl and slidge

## Status
Accepted

## Context
Both `riverctl` and slidge persist state under the user's home directory. Mixing their files in a single directory risks accidental interference and makes backup/migration harder to reason about.

## Decision
Two sibling directories under `~/.local/share/riverjabber/`:

- `rooms.json` — `riverctl`'s room database, used via `--config-dir`.
- `slidge/` — slidge's state via `--home-dir`, containing `slidge.sqlite`, `bob_store/`, `slidge_avatars_v3/`.

Separation avoids mixing slidge's files with `riverctl`'s `rooms.json`.

The `slidge.sqlite` database is the most critical file: it contains user registrations, room mappings, participant state, and MAM archive.

## Consequences

- Each tool's data is isolated, simplifying backup and migration.
- The `slidge.sqlite` database is the single most important artifact to back up.
- The two directories must both be present and writable for the gateway to function.
- Future tools or state must not be placed in the wrong sibling directory.
