# ADR-019: Slidge 0.4.0 compatibility

Date: 2026-07-14

## Status
Accepted

## Context
Slidge 0.4.0 introduced breaking API changes that prevented
riverjabber from sending messages. The gateway was pinned to
`slidge>=0.3.11,<0.4.0` as a workaround.

The core change in slidge 0.4.0 is a shift from **session-centric**
to **recipient-centric** message handling:

- `BaseSession.on_text(chat, text, ...)` was removed. The message
  dispatcher now calls `recipient.on_message(message: XMPPMessage)`
  on the MUC/contact instead. Since `RiverMUC` did not override
  `on_message`, the default `MessageMixin.on_message` raised
  `NotImplementedError` — this was the "on_legacy_message is not
  implemented" error.

- `BaseSession.on_leave_group(legacy_id)` was renamed to
  `BaseSession.on_leave_space(space_legacy_id)`.

- `LegacyMUC.update_participant(part)` was removed. Nickname changes
  are now done by setting `part.nickname` directly.

- The `Participant` DB model import path and participant creation
  API changed. The recommended way to create participants is now
  `muc.get_participant(nickname, occupant_id=..., store=False)`.

## Decision
Adapt the gateway code to the slidge 0.4.0 API:

1. **Move `on_text` from `RiverSession` to `on_message` on
   `RiverMUC`.** The new method receives an `XMPPTextMessage` object
   with a `.body` attribute instead of `(chat, text)` parameters.
   The echo-suppression hash stashing and riverctl subprocess call
   logic is unchanged.

2. **Rename `on_leave_group` to `on_leave_space`** on `RiverSession`.
   The method body is unchanged.

   > **Correction (2026-07-21):** This was wrong. In slidge 0.4.0, the
   > `LeaveGroup` command was changed to call `LegacyMUC.on_leave()`
   > (a MUC method, no arguments) instead of
   > `BaseSession.on_leave_group()` (a session method, takes
   > `legacy_id`). The session-level method was renamed to
   > `on_leave_space` for XEP-0503 spaces, but the `LeaveGroup` command
   > does not call it. Our `on_leave_space` was never invoked —
   > `LeaveGroup` raised `NotImplementedError` from the default
   > `LegacyMUC.on_leave()`. This was discovered and fixed in ADR-020.

3. **Replace manual participant creation** (`RiverParticipant(self,
   ParticipantModel(...))`) with `self.get_participant(display_name,
   occupant_id=author_key, store=False)`. This uses slidge's built-in
   participant lookup and creation, which handles DB re-encounter
   gracefully (ADR-011). The `store=False` flag prevents DB
   persistence, preserving the ephemeral-participant behavior.

4. **Remove `update_participant` call.** Set `part.nickname` directly
   when the display name changes.

5. **Use `CONFIG_DIR` constant** instead of re-defining
   `config_dir = os.path.expanduser(...)` in each method (DRY fix
   applied during the refactor).

6. **Remove the version pin** in `pyproject.toml`: change
   `slidge>=0.3.11,<0.4.0` to `slidge>=0.4.0`.

## Consequences

- The gateway now requires slidge 0.4.0+. Downgrading to 0.3.x
  would require reverting these changes.
- The in-memory `_participant_cache` dict and `_announced_users` set
  are no longer needed — `get_participant` handles participant
  lookup internally.
- The `from slidge.db.models import Participant as ParticipantModel`
  import is removed — no longer needed.
- The Alembic migration warning from the old roadmap still applies:
  if a user previously upgraded to 0.4.0 and downgrades to 0.3.x,
  the slidge.sqlite database may need to be deleted and the user
  re-registered.
- Live-tested on 2026-07-15 in a disposable Qubes qube with a running
  Freenet node and XMPP client (jabber.el). Verified: sending messages
  (XMPP → River via `on_message`), receiving messages (River → XMPP
  via `get_participant` with correct nicknames), and echo suppression
  (content-hash stashing in `on_message`). The `on_leave_space` rename
  was not exercised — leave-group functionality was broken (see
  correction above and ADR-020 for the fix).
