# ADR-005: No hardcoded nicknames

## Status
Accepted

## Context
During prototyping, the nickname "riverjabber-tester" was hardcoded in multiple places. This was a placeholder that leaks into production behavior and prevents the gateway from being used by any other identity.

## Decision
The River nickname used for joining rooms and for echo suppression must be configurable per-user, per-room. Currently the nickname is stored as a field on the session, populated when the user issues the "join" command.

All occurrences of the string "riverjabber-tester" in the codebase are technical debt from the prototyping phase and must be eliminated.

## Consequences

- No nickname may be assumed at code-writing time; it must always be read from session state.
- The prototyping-era string is a known debt marker: finding it in the codebase indicates incomplete migration.
- Per-room nickname configuration is not yet implemented; the session currently holds a single nickname (see ADR-002).
