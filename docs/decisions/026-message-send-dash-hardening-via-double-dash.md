# ADR-026: Extract outgoing riverctl wrappers into `riverctl.py` (with `--` hardening for `message send`)

Date: 2026-07-27

## Status

Accepted — verified on dispVM 2026-07-30.  All 7 verification-plan
points passed: dash-prefixed messages (`- pass-tomb :: ...`), double-dash
messages (`--foo bar`), normal send, emoji reactions (add + remove),
message edit, and room leave.  See commit history for implementation.

## Context

### The bug

When a user sends an XMPP message whose body begins with a dash
(`-`), riverjabber fails to deliver it to River. The user observed:

```
19:48 Error: Internal server error: River failed to send: error:
  unexpected argument '- ' found

  tip: to pass '- ' as a value, use '-- - '

Usage: riverctl message send [OPTIONS] <ROOM_ID> <MESSAGE>

For more information, try '--help'.
```

The user had tried to send:

```
- pass-tomb :: https://github.com/roddhjav/pass-tomb
- git-remote-gcrypt :: https://spwhitton.name/tech/code/git-remote-gcrypt/
```

### Root cause

`riverctl` is a Rust CLI built with [clap](https://docs.rs/clap/).
Like most argument parsers, clap treats any token starting with `-`
as an option flag rather than a positional value, unless the special
`--` separator has already been encountered. After `--`, every
remaining token is treated as a positional value regardless of its
leading character (the standard POSIX `--` convention).

The outgoing new-message path in `RiverMUC.on_message`
(`__init__.py`, the "Normal new-message path" block around line 337)
builds the `riverctl message send` argv as:

```python
proc = await asyncio.create_subprocess_exec(
    RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
    "message", "send", real_key, text, "--format", "json",
    stdout=asyncio.subprocess.PIPE,
    stderr=asyncio.subprocess.PIPE
)
```

`text` is interpolated as a bare positional argument. When `text`
starts with `-` (e.g. `- pass-tomb :: https://...`), clap parses the
first token of `text` as an option flag and aborts with the error
above. The message is never sent.

### Why only the send path is affected

The codebase already learned this lesson once. The **edit** path
(`RiverMUC.on_message`, ADR-023, around line 320) and the
**react**/**unreact** paths (`RiverMUC.on_react`, ADR-024) all insert
`--` before any user-supplied or River-message-id argument that could
start with `-`. The relevant comments in those paths:

> Use `--` so clap treats negative message_ids (e.g.
> `-8205672813333549473`) as positional values, not flags.
> `--format json` must come before `--` or clap treats it as a
> positional too.

The edit and react paths were hardened against this class of bug
because River `message_id`s are signed 64-bit integers that are
frequently negative (e.g. `-8205672813333549473`), so the dash-leading
case was obvious there. The **send** path was missed because message
*content* was assumed to be free-form text that "obviously" wouldn't
be mistaken for a flag — but Markdown bullet lists (`- item`),
option-like strings (`--foo`), or any text beginning with `-` all
trigger the same clap behaviour.

### The modularization gap

During the July 21 refactoring session (branch
`hermes/refactor-split-modules`), the codebase was split into
modules: `settings.py`, `riverctl.py`, `stream.py`, `commands.py`, and
`__init__.py` (slidge class hierarchy). The stated intent (from the
session discussion) was:

> `riverctl.py` — riverctl subprocess wrappers + parsing functions

In practice, only the **read-only** wrappers made it into
`riverctl.py`: `_riverctl_room_list()`, `get_real_owner_key()`,
`get_room_name()`, `get_own_member_id()`. The **write** wrappers —
`message send`, `message edit`, `message react`, `message unreact`,
`room leave` — stayed as inline `asyncio.create_subprocess_exec`
calls inside `RiverMUC` methods (`on_message`, `on_react`,
`on_leave`).

The slidge class constraint is real: `on_message`, `on_react`,
`on_leave` **must** be methods on `RiverMUC` because slidge's
dispatcher calls them via `recipient.on_message(message)`,
`muc.on_react(...)`, `muc.on_leave()`. But the *subprocess call
itself* does not need to be inline — the method can be a thin delegate
that calls a wrapper in `riverctl.py`. That distinction was muddled
during the original split, so the write paths were never extracted.

This ADR closes that gap: extract all five outgoing write wrappers
into `riverctl.py`, with the `--` hardening baked into `send_message`
as part of the extraction.

## Decision

### 1. New wrappers in `riverctl.py`

Add five async wrapper functions to `riverctl.py`, one per outgoing
write subcommand. Each wrapper owns the argv construction (including
`--`), spawns the subprocess, checks the return code, and raises on
failure. The `RiverMUC` methods become thin delegates that resolve
the owner key and call the wrapper.

#### `send_message(owner_key, text)` — the bug fix

```python
async def send_message(owner_key, text):
    """Send a new message to a River room via ``riverctl message send``.

    Uses ``--`` so clap treats *text* as a positional value even when
    it begins with ``-`` (e.g. Markdown bullet lists, option-like
    strings).  ``--format json`` is placed before ``--`` so clap
    recognises it as an option, not a post-``--`` positional.
    """
    proc = await asyncio.create_subprocess_exec(
        RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
        "--format", "json",
        "message", "send", "--", owner_key, text,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise Exception(
            f"River failed to send: {stderr.decode().strip()}"
        )
```

#### `edit_message(owner_key, message_id, text)`

Extracted from the ADR-023 edit path (`on_message` lines 320-326).
Already has `--`; the wrapper preserves the existing argv shape.

```python
async def edit_message(owner_key, message_id, text):
    """Edit an existing River message via ``riverctl message edit``.

    Uses ``--`` so clap treats negative *message_id* values (e.g.
    ``-8205672813333549473``) as positionals, not flags.
    """
    proc = await asyncio.create_subprocess_exec(
        RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
        "--format", "json",
        "message", "edit", "--", owner_key, str(message_id), text,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise Exception(
            f"River failed to edit: {stderr.decode().strip()}"
        )
```

#### `react_message(owner_key, message_id, emoji)`

Extracted from the ADR-024 react path (`on_react` lines 379-385).
Already has `--`. Returns `True` on success, `False` on failure (the
caller tracks the emoji in `_our_reactions` only on success).

```python
async def react_message(owner_key, message_id, emoji):
    """React to a River message via ``riverctl message react``.

    Returns True on success, False on failure (caller only records
    the reaction in _our_reactions on success).
    """
    proc = await asyncio.create_subprocess_exec(
        RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
        "message", "react", "--",
        owner_key, str(message_id), emoji,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        log.error("Failed to react %s on msg %s: %s",
                  emoji, message_id, stderr.decode())
        return False
    return True
```

#### `unreact_message(owner_key, message_id, emoji)`

Extracted from the ADR-024 unreact path (`on_react` lines 413-419).
Same shape as `react_message`, returns bool.

```python
async def unreact_message(owner_key, message_id, emoji):
    """Remove a reaction from a River message via ``riverctl message unreact``.

    Returns True on success, False on failure.
    """
    proc = await asyncio.create_subprocess_exec(
        RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
        "message", "unreact", "--",
        owner_key, str(message_id), emoji,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        log.error("Failed to unreact %s on msg %s: %s",
                  emoji, message_id, stderr.decode())
        return False
    return True
```

#### `leave_room(owner_key)`

Extracted from `RiverMUC.on_leave` (lines 173-178). Owner keys are
base58 strings that never start with `-`, so no `--` is needed, but
the wrapper is extracted for consistency — all riverctl subprocess
calls should live in `riverctl.py`, not inline in `RiverMUC`.

```python
async def leave_room(owner_key):
    """Leave a River room via ``riverctl room leave``.

    Returns True on success, False on failure.
    """
    proc = await asyncio.create_subprocess_exec(
        RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
        "room", "leave", owner_key,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        log.error("Failed to leave room %s: %s",
                  owner_key, stderr.decode())
        return False
    return True
```

### 2. `RiverMUC` methods become thin delegates

After extraction, `on_message`, `on_react`, and `on_leave` keep
their slidge-dispatcher signatures but delegate the subprocess work
to the new wrappers. Example for `on_message` (normal send path):

```python
# Before (inline, buggy — no --):
proc = await asyncio.create_subprocess_exec(
    RIVERCTL_PATH, "--config-dir", CONFIG_DIR,
    "message", "send", real_key, text, "--format", "json",
    ...
)
stdout, stderr = await proc.communicate()
if proc.returncode != 0:
    raise Exception(f"River failed to send: {stderr.decode().strip()}")

# After (delegates to riverctl.py wrapper, -- baked in):
from .riverctl import send_message
await send_message(real_key, text)
```

The edit branch of `on_message` delegates to `edit_message()`, the
react/unreact loops in `on_react` call `react_message()` /
`unreact_message()`, and `on_leave` calls `leave_room()`. The
`_our_reactions` bookkeeping in `on_react` stays in `RiverMUC` —
it's session state, not a subprocess concern.

### 3. `commands.py` already follows the pattern

`CmdJoin._do_join` (commands.py line 46) has an inline
`riverctl invite accept` call. This ADR does **not** extract it —
`invite accept` returns output that `_parse_owner_key_from_invite_output`
needs, and `commands.py` is already a thin module. If extracted
later, it would become `accept_invite()` in `riverctl.py`, but that's
out of scope for this ADR. Mentioned here only to note the boundary.

## Why `--` moves before the subcommand in `send_message`

In the current send path, `--format json` is placed *after* `text`,
which works today only because `text` happens not to start with `-`
in the common case. Once we insert `--` before `text`, anything after
`--` is positional, so `--format json` would be interpreted as the
`<MESSAGE>` argument. Moving `--format json` to before the subcommand
(it is a global `riverctl` option, not a `message send` option) keeps
it on the option side of `--` and is consistent with how the edit
path already orders its argv.

`leave_room` does not use `--format json` — `room leave` doesn't
produce JSON output we parse, so the flag is omitted entirely.

## Alternatives considered

1. **Shell-quote / escape `text`.** Not applicable: we use
   `asyncio.create_subprocess_exec`, which passes argv elements
   directly to `execvp` without going through a shell. There is no
   shell injection surface and no shell-quoting layer that could
   help. The issue is purely clap's argument parsing, for which `--`
   is the documented, idiomatic fix.

2. **Prefix `text` with a space or zero-width character.** Hacky,
   visible to recipients, and fragile against future clap changes.
   Rejected.

3. **Leave as-is and document the limitation.** Rejecting arbitrary
   message content is unacceptable for a chat gateway — users will
   naturally send Markdown lists, URLs with `--` flags, shell
   snippets, etc.

4. **Fix only `send_message`, leave the other write paths inline.**
   Rejected — the modularization gap applies equally to all five
   write paths. Extracting only one would leave the codebase in an
   inconsistent state and require a second ADR for the rest. Better
   to do the full extraction in one atomic, reviewable unit.

## Consequences

- **Bug fix:** messages whose body begins with `-` (or any
  option-like prefix) will send correctly.
- **Consistency:** all riverctl subprocess calls now live in
  `riverctl.py`. `__init__.py` contains only the slidge class
  hierarchy with thin delegate methods — matching the original
  modularization intent from the July 21 refactoring.
- **Testability:** the new wrappers can be tested in isolation
  (mock `asyncio.create_subprocess_exec`) without instantiating
  slidge classes or a `RiverMUC`. This matches how `riverctl.py`'s
  existing parsing functions are already tested without slidge.
- **No behaviour change** for messages that do not begin with `-`,
  for edits, for reactions, or for room leaves. The argv shapes are
  preserved (including existing `--` usage) — only `send_message`
  gains `--` and has `--format json` reordered.
- `--format json` is already accepted as a global `riverctl` option
  (the edit path relies on this), so moving it earlier in the argv
  is safe.
- `riverctl.py` grows by ~5 async functions. It remains a flat
  module of wrappers + parsing functions — no classes needed.

## Verification plan (for the implementation commit)

1. **Bug fix:** send a message beginning with `- ` (e.g.
   `- pass-tomb :: https://...`) from the XMPP client and confirm it
   appears in River.
2. **Edge case:** send a message beginning with `--` (e.g.
   `--foo bar`) and confirm.
3. **Regression — send:** send a normal message (no leading dash)
   and confirm it still works.
4. **Regression — edit:** edit a previously-sent message from the
   XMPP client and confirm the edit appears in River.
5. **Regression — react:** react to a message with an emoji and
   confirm; remove the reaction and confirm.
6. **Regression — leave:** join a test room, then leave it via the
   LeaveGroup command and confirm the room is removed.
7. **Unit tests:** existing `tests/test_parsing.py` should pass
   unchanged. If wrapper unit tests are added (mocking
   `create_subprocess_exec`), they should pass.

## References

- ADR-023: established the `--` pattern for the edit path (negative
  `message_id` hardening).
- ADR-024: uses `--` for the react/unreact paths for the same reason.
- July 21 refactoring session (branch `hermes/refactor-split-modules`):
  the original modularization that intended `riverctl.py` to hold all
  "riverctl subprocess wrappers + parsing functions" — this ADR
  completes that intent for the write paths.
- [`clap` documentation on `trailing_var_arg` and `--`][clap-docs]
- [POSIX `Utility Syntax Guidelines`, Guideline 10][posix]: the `--`
  separator convention.

[clap-docs]: https://docs.rs/clap/latest/clap/struct.Arg.html#method.trailing_var_arg
[posix]: https://pubs.opengroup.org/onlinepubs/9699919799/basedefs/V1_chap12.html#tag_12_02
