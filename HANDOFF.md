# Handoff

Written on commit: 5e87ed6
Date: 2026-12-23
Branch for the user to merge: `claude/late-messages`

## What we are doing

The remaining bugs and features after the port to Slidge 0.6.0; `pytest -rx`
lists them. Never skip tests or reviews for speed. If time is short, step 4 goes
first.

## Questions for the user

Is a look every 10 seconds in a silent room fine? The agent chose that.

## Next steps, in order

1. Reactions, standard replies and deletions. A room reply from jabber.el reaches
   River without its quote or a link (tested); add replies to the lab. jabber.el
   deletes through `on_moderate`. Simplify `is_shown`. The looks for missed changes
   skip reactions and deletions; `message list` has the `reactors`.
2. The commands `room-create`, `room-create-private` (it only explains, see
   DESIGN.md) and failed commands.
3. DMs. The tag `archive/dm-bridging` has untested wrappers. From the source:
   - `dm list` gives short ids. If two match, use `--with` and each full key.
     Pass `--limit 200`; the default is 50.
   - Contacts hold keys in lowercase. Store the real key and the room on them.
   - List and send under the room's lock. Save tokens on disk, after delivery.
   - Contacts need `_STRIP_SHORT_DELAY = False`, or old DMs can lose their date.
   - `REPLIES = False` should keep jabber.el's quote.
   - Refuse edits in `on_message`; Slidge can turn them into new DMs.
   - Skip `<sent: ciphertext only>`. DM times are whole seconds.
4. Profanity (installed) as a second client in the lab.

Keep README.org's missing features current.

## Small things seen

- Two quick edits during a look can show new, old, new (tried by the reviewer).
- Typing notices get an error reply (tested).
- Registering twice stops the gateway, a Slidge bug (tested).
- Someone with one key in two rooms gets one nickname in both (tested).
- "Member: joined the room" stays if the name was unreadable then (tested).
- A late key was tested only with the fake.

## On this machine only

```
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python -m pytest tests/
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python lab/lab.py [--private]
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python lab/busy.py
```

Run the tests as five groups at once; seven are slower. Not with a lab. `busy.py`
starts its own Freenet node. The other lab needs the real one, which does not
survive a reboot: start it with the command `lab.py` prints.
