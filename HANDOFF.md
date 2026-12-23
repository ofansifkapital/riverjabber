# Handoff

Written on commit: f05ab48
Date: 2026-12-23
Branch for the user to merge: `claude/dm-design`

## What we are doing

The remaining bugs and features after the port to Slidge 0.6.0; `pytest -rx`
lists them. Never skip tests or reviews for speed. If time is short, step 4 goes
first.

## Questions for the user

With step 3: without Prosody's `carbons` and `mam`, a DM reaches only some of the
user's clients, even if all are online. Try both in the lab, then ask.

## Next steps, in order

1. Members as contacts, with real roles. The contact's id is its address; a dot
   marks a person. Override `create`, which accepts anything. The user's key
   differs per room, but Slidge's `user_legacy_id` holds one. Check that jabber.el
   copes when the room changes the user's name; `lab/lab.py` expects `alice` until
   then.
2. Reactions, standard replies and deletions. A room reply from jabber.el reaches
   River without its quote or a link (tested); add replies to the lab. jabber.el
   deletes through `on_moderate`. Simplify `is_shown`.
3. DMs. The tag `archive/dm-bridging` has untested wrappers. From the source:
   - `dm list` gives short ids: get full keys from `member list`. If two match, use
     `--with` and each key. Pass `--limit 200`; the default is 50.
   - List and send under the room's lock. Save tokens on disk, after delivery.
   - Contacts need `_STRIP_SHORT_DELAY = False`, or old DMs can lose their date.
   - `REPLIES = False` should keep jabber.el's quote.
   - Refuse edits in `on_message`; Slidge can turn them into new DMs.
   - Skip `<sent: ciphertext only>`. Store the room on the contact.
   - DM times are whole seconds, so two in one second can swap.
4. Profanity (installed) as a second client in the lab: join, send, receive, reply
   (it seems to lack the standard), no doubles.

Update the missing features in README.org.

## Small things seen

- Typing notices get an error reply (tested).
- Registering an account twice stops the gateway, a Slidge bug (tested).
- Renaming a member changes mentions in edited messages (source).

## Not tested yet

Private rooms, busy rooms, and whether the user's old River memberships exist.

## On this machine only

```
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python -m pytest tests/
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python lab/lab.py
```

Run the tests as five or six groups at once, but not with the lab. Freenet does not
survive a reboot: start it with the command `lab.py` prints.
