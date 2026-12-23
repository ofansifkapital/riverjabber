# Handoff

Written on commit: 92bcc49
Date: 2026-12-23
Branches, for the user to merge in this order: `claude/account-folders`, then
`claude/times-and-edits`, which is built on it

## What we are doing

The remaining bugs and features after the port to Slidge 0.6.0; `pytest -rx`
lists them. Accounts, times, late messages and edits are finished and reviewed.
Only the last small fix to edits was not reviewed again. The user accepts that
DMs take longer if they must. Never skip tests or reviews for speed. If time is
short, step 5 goes first.

## Questions for the user

- An invitation holds the new member's key, so two accounts that use the same one
  become the same River person (tested). The README now warns about it. Should the
  gateway also refuse a used invitation? It would have to remember them, about ten
  lines. A test marked as a known bug waits for this. Suggested: yes.

## Next steps, in order

1. **Decide with the user, before any code:** how DMs work, and how to build an
   address from a River key. They belong together. Write it into DESIGN.md. Now
   every address is a room (`localpart_to_legacy_id`).
2. Members as contacts, with real roles. Check that jabber.el copes when the room
   changes the user's name; `lab/lab.py` expects `alice` until then. Renames are
   low priority.
3. Reactions, standard replies and deletions. jabber.el deletes through
   moderation (`on_moderate`). With standard replies, `is_shown` in `stream.py` no
   longer has to recognise our own quotes.
4. DMs. The tag `archive/dm-bridging` holds untested July work; its `dm send` and
   `dm list` wrappers are reusable.
5. Profanity (installed) as a second client in the lab: join, send, receive, no
   doubles.

Update the list of missing features in README.org.

## Small things seen

- Typing notices get an error reply (tested).
- Registering an account twice stops the gateway, a Slidge bug (tested).
- Renaming a member changes mentions of them in edited messages (read in the
  source).

## Not tested yet

Private rooms, busy rooms, and whether the user's old River memberships exist.

## On this machine only

```
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python -m pytest tests/
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python lab/lab.py
```

The tests are faster as five or six groups at once; do not run the lab at the same
time. Freenet does not survive a reboot: start it yourself, with the command
`lab.py` prints. Old study: `git show ddfcb8a:docs/refresh-2026-12/`
