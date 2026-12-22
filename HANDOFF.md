# Handoff

Written on commit: 2348237
Date: 2026-12-23
Branch: `claude/slidge-port`, for the user to merge; then start a new one

## What we are doing

The port to Slidge 0.6.0 is finished and reviewed. Now come the remaining bugs
and features; `pytest -rx` lists them. The user wants every step below done in
one day, is there to answer, and accepts that DMs take longer if they must.
Never skip tests or reviews for speed. If time is short, step 7 goes first.

## Next steps, in order

1. **Decide with the user, before any code:** how DMs work, and how to build an
   address from a River key. They belong together. Write it into DESIGN.md. Now
   every address is a room (`localpart_to_legacy_id`).
2. One `riverctl` folder per XMPP account.
3. Timestamps, the stuck first message and refused edits. With River's time, a
   late message is lost if the client has already caught up past a newer one:
   solve both together. `faketime` should be installed, to see if real River delivers
   late messages. After a refused edit, send the old text again: jabber.el does
   not undo it. Real riverctl reports success for an edit of an unknown message
   (tested). Edits made while a stream is down never arrive (read in the source),
   and your own edit arrives twice, with the same text (tested).
4. Members as contacts, with real roles. Check that jabber.el copes when the room
   changes the user's name; `lab/lab.py` expects `alice` until then. Renames are
   low priority.
5. Reactions, standard replies and deletions. jabber.el deletes through
   moderation (`on_moderate`).
6. DMs. The tag `archive/dm-bridging` holds untested July work; its `dm send` and
   `dm list` wrappers are reusable.
7. Profanity (installed) as a second client in the lab: join, send, receive, no
   doubles.

While fixing the main bugs, add checks for them to the lab. Update the list of
missing features in README.org.

## Small things seen

- Typing notices get an error reply (tested).
- Registering an account twice stops the gateway, a Slidge bug (from the review).

## Not tested yet

Private rooms, busy rooms, and whether the user's old River memberships exist.

## On this machine only

```
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python -m pytest tests/
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python lab/lab.py
```

The tests are faster as four or five groups at once. Freenet does not survive a
reboot: start it yourself, with the command `lab.py` prints. Old study:
`git show ddfcb8a:docs/refresh-2026-12/`
