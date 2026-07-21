# ADR-020: Slidge 0.4.1 bump and on_leave fix

Date: 2026-07-21

## Status
Accepted

## Context
Slidge 0.4.1 was released as a bugfix update to 0.4.0. A review of
the 30 commits between v0.4.0 and v0.4.1 found no API breaking
changes affecting riverjabber. Key improvements in 0.4.1 relevant to
us:

- DB session hardening in `LegacyMUC.participants_filled` (ADR-011:
  in-memory participant cache should be less prone to corruption).
- Early ORM session closure in `LegacyBookmarks.__iter__` and
  `LegacyRoster.__iter__`.
- Robust exception handling in registration validation.

The transitive dependency `slixmpp` was bumped from `~=1.16.0` to
`~=1.17` by slidge's own `pyproject.toml`. No riverjabber code
changes were required for this bump.

During live testing of 0.4.1 on a disposable Qubes qube, the
`leave-group` command was found to be broken. It returned "Error:"
with no message, and `on_leave_space()` on `RiverSession` was never
called. No log entries appeared for the leave attempt.

### Root cause

In slidge 0.3.x, the `LeaveGroup` command called
`session.on_leave_group(legacy_id)` — a session method.

In slidge 0.4.0, two things changed simultaneously:

1. The session method was renamed: `on_leave_group` →
   `on_leave_space` (for XEP-0503 spaces).
2. The `LeaveGroup` **command** was changed to call
   `LegacyMUC.on_leave()` — a MUC method taking no arguments.

ADR-019 correctly renamed our method to `on_leave_space` on
`RiverSession`, but did not notice that the `LeaveGroup` command no
longer calls the session — it calls the MUC. Our `on_leave_space` was
dead code. The `LeaveGroup` command called the default
`LegacyMUC.on_leave()`, which raises `NotImplementedError`.

## Decision

1. **Bump `slidge==0.4.0` to `slidge==0.4.1`** in `pyproject.toml`.

2. **Move the leave logic from `RiverSession.on_leave_space()` to
   `RiverMUC.on_leave()`.** This is the method slidge's `LeaveGroup`
   command actually calls. The method body is unchanged — it still:
   - Calls `riverctl room leave <real_key>`
   - Cancels the `stream_from_river()` asyncio task
   - Kills the `riverctl message stream` subprocess
   - Removes the room from `rooms.json`
   
   The only difference is that `self.legacy_id` is used directly
   (available on the MUC) instead of receiving `space_legacy_id` as
   a parameter, and `self.session._stream_tasks` /
   `self.session._stream_procs` are accessed via `self.session`.

3. **Remove the dead `on_leave_space()`** from `RiverSession`.

4. **Add `scripts/dispvm-setup.sh`** — a POSIX shell script that
   automates the disposable Qubes qube test environment setup:
   Freenet daemon, riverctl, Prosody, Python venv, riverjabber
   service. Designed for user-sysmaint split qubes (no `sudo` in the
   regular user shell; system packages must be pre-installed in the
   templateVM).

## Consequences

- The gateway now requires slidge 0.4.1+. The `pyproject.toml` pin
  is exact (`slidge==0.4.1`).
- `slixmpp` 1.17.0 is pulled as a transitive dependency (managed by
  slidge's `~=1.17` constraint). We do not pin slixmpp directly
  (ADR: trust slidge to manage its transitive deps).
- `RiverSession` no longer has `on_leave_space()`. If a future slidge
  version adds XEP-0503 space support that calls `on_leave_space`,
  it would need to be re-added — but that is a different feature from
  the `LeaveGroup` command.
- The `on_leave` method on `RiverMUC` accesses `self.session._stream_tasks`
  and `self.session._stream_procs`, which are custom attributes on
  `RiverSession` not present on slidge's base `AnySession` type. This
  produces Pyright type-checker warnings but is correct at runtime.
- Live-tested on 2026-07-21 in a disposable Qubes qube. All six
  smoke-test items pass: send, receive, participant nicknames, echo
  suppression, leave-group, and rooms command.
