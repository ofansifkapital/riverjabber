# Handoff

Written on commit: fe4a1fe
Date: 2026-12-23
Branch: `claude/replies-and-deletions`, not ready to merge

## What we are doing

The remaining work after the port to Slidge 0.6.0; `pytest -rx` lists it, except
DMs. Never skip tests or reviews for speed. If time is short, step 4 goes first.

## Questions for the user

None. The user is installing `xvfb` in the template and will say when done.

## Next steps, in order

1. Standard replies and deletions. First put Gajim (Flatpak) in the lab, from the
   working trial in `~/.local/share/riverjabber-dev/gajim-trial/`; then add
   replies. From both clients, they reach River without quote or link (tested).
   jabber.el deletes through `on_moderate`, Gajim with a retraction. Simplify
   `is_shown`. The looks for missed changes skip deletions.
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
4. Profanity (installed) in the lab.

Keep README.org's missing features current.

## Small things seen

- Two reactions within a second: jabber.el can drop the first (tested).
- Reactions vanish while only their own key is missing (source).
- Typing notices get an error reply (tested).
- Registering twice stops the gateway, a Slidge bug (tested).
- Someone with one key in two rooms: their name flips at every look (tested).
- "Member: joined the room" stays if the name was unreadable then (tested).
- A late key was tested only with the fake.

## On this machine only

```
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python -m pytest tests/
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python lab/lab.py [--private]
~/.local/share/riverjabber-dev/slidge-0.6.0/bin/python lab/busy.py
```

Run the tests as five groups at once; seven are slower. Not with a lab. Both kinds
of `lab.py` can run together. `busy.py` starts its own Freenet node. `lab.py` needs
the real one, which does not survive a reboot: start it with the command it prints.
