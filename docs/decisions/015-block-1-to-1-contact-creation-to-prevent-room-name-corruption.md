# ADR-015: Block 1:1 contact creation to prevent room name corruption

Date: 2026-06-06

## Status
Accepted

## Context
After a Profanity reconnect, room names showed "River/Freenet Bridge" (the gateway `COMPONENT_NAME`) instead of the correct room name. Sending `/info` in Profanity also corrupted the name.

Root cause: XMPP clients send exploratory IQs (vCard, disco#info) to bare room JIDs before sending MUC join presence. Slidge's dispatcher routes these to the Contact handler (because the JID lacks a `/nickname` resource). The Contact handler lazily creates and commits a Contact record. Once that stray Contact exists, `contacts.by_jid_only_if_exists()` returns it before `bookmarks.by_jid_only_if_exists()` is checked. Disco#info then serves the Contact's identities instead of the MUC identities.

Credit to Google Gemini AI for the fix approach.

## Decision
Created `RiverRoster` (subclass of `LegacyRoster`) that blocks 1:1 contact resolution by raising `XMPPError("item-not-found")` in `jid_username_to_legacy_id()` and `by_legacy_id()`. Linked via `ROSTER_CLASS` on `RiverGateway`.

This is safe because riverjabber is MUC-only.

One-time cleanup:

```sql
DELETE FROM contact WHERE jid LIKE '%riverjabber.localhost%' AND jid != 'admin@riverjabber.localhost';
```

## Consequences

- Room names are no longer corrupted by stray Contact records.
- 1:1 messaging is structurally impossible through the gateway, which is intentional for a MUC-only bridge.
- Existing corrupted Contact records must be cleaned up once via the SQL statement above.
- Future slidge upgrades must preserve the `RiverRoster` override or the bug will recur.
