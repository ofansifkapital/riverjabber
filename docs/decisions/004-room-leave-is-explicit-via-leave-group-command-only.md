# ADR-004: Room leave is explicit via leave-group command only

## Status
Accepted

## Context
A user may close a MUC tab in their XMPP client accidentally. If that triggered a River-side leave, rejoining would require a new invite. Room leave should be a deliberate, confirmed action, not a side effect of client UI behavior.

## Decision
Leaving a River room is an explicit action. The user sends "leave-group" to the gateway chat, triggering slidge's built-in `LeaveGroup` command. This shows a form listing joined rooms, asks for confirmation, then calls `muc.on_leave()` (a MUC method, no arguments).

> **Note:** In slidge 0.3.x, the `LeaveGroup` command called
> `session.on_leave_group(legacy_id)`. In slidge 0.4.0+, it calls
> `muc.on_leave()` instead. See ADR-019 and ADR-020.

The hook does the following:

1. Calls `riverctl room leave` (currently a stub but called anyway).
2. Cancels the `stream_from_river()` asyncio task (tracked in `session._stream_tasks` keyed by lowercased `legacy_id`).
3. Kills the `riverctl message stream` subprocess (tracked in `session._stream_procs`).
4. Manually removes the room from `rooms.json` (workaround for stub).
5. slidge removes the bookmark automatically.

Closing the MUC tab does **not** trigger leave — the tab may be closed accidentally.

When `riverctl room leave` is implemented, the manual `rooms.json` removal can be removed and "left the room" system messages will broadcast automatically.

## Consequences

- Accidental tab closes are safe; the user remains a River room member.
- Leaving requires a multi-step interactive form, which is more deliberate but less convenient.
- The manual `rooms.json` edit is technical debt that must be removed once `riverctl room leave` lands.
- Stream subprocesses and asyncio tasks are explicitly tracked so they can be cleaned up on leave.
