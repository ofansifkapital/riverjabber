# ADR-011: In-memory participant cache (bypass sludge's participant DB)

## Status
Accepted

## Context
River chat rooms have no stable participant roster. Member IDs are per-room 8-char identifiers. Slidge's `get_participant_by_legacy_id()` caused:

1. `UNIQUE` constraint crashes on re-encounter of the same `legacy_id` from a previous session.
2. SQLAlchemy session corruption after `IntegrityError` (error: "Instance not bound to a Session").

## Decision
Replace `get_participant_by_legacy_id()` with an in-memory dict cache (`_participant_cache`) on `RiverMUC`. On first encounter, create a transient `Participant` model object (not persisted to DB).

System messages ("joined the room" / "left the room") are relayed via the system participant to avoid DB entirely.

## Consequences

- Participants are ephemeral (forgotten on restart), matching River's own model.
- The participant DB table is not populated for non-user participants.
- slidge's participant-based features (persistent nick tracking, contact integration) are not used.
- The `UNIQUE` constraint crash and SQLAlchemy session corruption are eliminated.
- On gateway restart, participants reappear as they send messages or join, which is the expected River behavior.
