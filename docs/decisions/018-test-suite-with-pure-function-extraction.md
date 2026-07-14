# ADR-018: Test suite with pure-function extraction

## Status
Accepted

## Context
Gateway logic was tangled with subprocess I/O, making it impossible to test without River and XMPP infrastructure. This blocked deterministic testing and made regressions hard to catch before deployment.

## Decision
Extract parsing and transformation logic into pure functions (strings/dicts in, strings/dicts out). Async wrapper functions delegate to these. Tests live in `tests/` and use pytest.

Functions extracted:

- `_parse_room_list_output()`
- `_apply_reply_to()`
- `_parse_owner_key_from_invite_output()`

14 tests as of v0.2.0. Test dependency (`pytest`) in `pyproject.toml` `[project.optional-dependencies]` `test`.

Rules for agents:

- Extract new transformation logic as pure functions and test it.
- Run `pytest` before committing.
- Tests **must** pass before merging.
- No tests requiring River, XMPP, or network access.

## Consequences

- Gateway logic is testable instantly and deterministically without external dependencies.
- New transformation logic must be extracted as pure functions, enforcing a clean separation between I/O and logic.
- The test suite is a merge gate; CI or pre-commit hooks can enforce it.
- Tests that require River, XMPP, or network access are explicitly prohibited, keeping the suite fast and hermetic.
- The 14-test baseline grows as new pure functions are extracted.
