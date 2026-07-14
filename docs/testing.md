# Testing

## Test suite

The gateway logic was tangled with subprocess I/O (riverctl calls),
making it impossible to test without a running River node and XMPP
infrastructure.

Pure functions (input → output, no side effects) are extracted so
they can be tested instantly and deterministically. The async wrapper
functions (which spawn subprocesses) delegate to these pure functions.

See [ADR-018](decisions/018-test-suite-pure-function-extraction.md)
for the design rationale.

## How to run tests

```shell
~/.local/share/riverjabber/venv/bin/pip install -e ".[test]"
~/.local/share/riverjabber/venv/bin/pytest tests/ -v
```

## Functions tested

- `_parse_room_list_output()`: parses `riverctl room list` output into
  `(owner_key, room_name)` pairs.
- `_apply_reply_to()`: prepends `> ` quote prefix when a River message
  contains a `reply_to` field (ADR-014).
- `_parse_owner_key_from_invite_output()`: parses the owner key from
  `riverctl invite accept` output (handles both "Owner key:" and
  "Room owner key:" formats).

14 tests pass as of v0.2.0.

## Instructions for AI agents

- When adding new message transformation logic (reactions, attachments,
  formatting), extract it as a pure function and add tests in
  `tests/test_parsing.py`.
- When modifying existing parsing functions, run the test suite before
  committing: `pytest tests/ -v`.
- Tests MUST pass before merging to master.
- Do NOT write tests that require a running River node, XMPP server, or
  network access. Mock or extract pure functions instead.
- The test dependency (pytest) is declared in `pyproject.toml`
  `[project.optional-dependencies] test`.
