# Handoff

Written on commit: 1e82e8f
Date: 2026-12-23
Branch for the user to merge: `claude/members`

## What we are doing

The remaining bugs and features after the port to Slidge 0.6.0; `pytest -rx`
lists them. Never skip tests or reviews for speed. If time is short, step 5 goes
first.

## Questions for the user

None.

## Next steps, in order

1. Private and busy rooms, through the gateway and jabber.el. With riverctl alone,
   three people could read a small private room (tested). Try joining, writing,
   editing, names, and a ban, which changes the room's secret. Then 100 throwaway
   members: nothing lost, doubled or shuffled, and how long entering takes. First
   see whether `freenet local` works for this (not tried).
2. Reactions, standard replies and deletions. A room reply from jabber.el reaches
   River without its quote or a link (tested); add replies to the lab. jabber.el
   deletes through `on_moderate`. Simplify `is_shown`.
3. The commands `room-create` and `room-create-private`, and failed commands.
4. DMs. The tag `archive/dm-bridging` has untested wrappers. From the source:
   - `dm list` gives short ids. If two match, use `--with` and each full key.
     Pass `--limit 200`; the default is 50.
   - Contacts hold keys in lowercase. Store the real key and the room on them.
   - List and send under the room's lock. Save tokens on disk, after delivery.
   - Contacts need `_STRIP_SHORT_DELAY = False`, or old DMs can lose their date.
   - `REPLIES = False` should keep jabber.el's quote.
   - Refuse edits in `on_message`; Slidge can turn them into new DMs.
   - Skip `<sent: ciphertext only>`. DM times are whole seconds.
5. Profanity (installed) as a second client in the lab.

Update the missing features in README.org.

## Small things seen

- Typing notices get an error reply (tested).
- Registering twice stops the gateway, a Slidge bug (tested).
- Someone with one key in two rooms gets one nickname in both (tested).
- `member list` may give an old answer; nothing corrects it soon (source).

## On this machine only

```
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python -m pytest tests/
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python lab/lab.py
```

Run the tests as six or seven groups at once, but not with the lab. Freenet does
not survive a reboot: start it with the command `lab.py` prints.
