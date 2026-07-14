# ADR-002: Nickname derived from XMPP username

## Status
Accepted

## Context
The user registers with the gateway without providing any credential or nickname (`REGISTRATION_FIELDS = []`). Registration is a one-click operation. A nickname is still required when joining River rooms, so a source for it must be chosen that requires no user input.

## Decision
The user's River nickname for all rooms is their XMPP account name (`session.user_jid.node`). This is automatically passed as `--nickname` to `riverctl invite accept`.

The join flow:

1. User sends "join `<invite_code>`" to the gateway.
2. Gateway accepts the invite via `riverctl` with `--nickname` set to the XMPP username.
3. Gateway replies with a clickable `xmpp:` link to join the MUC.
4. User clicks the link in Gajim to open the room as a group chat.

If the user wants different nicknames in different rooms, they create additional XMPP accounts on their local Prosody. There is no per-room nickname configuration.

Prior to v0.2.0, the gateway used an interactive form to prompt for a nickname per room, with auto-generated defaults like `Anonymous_X7k9`.

Note: echo suppression is now handled by content-hash (see ADR-016), not nickname matching.

## Consequences

- Nickname is stable across all rooms for a given XMPP identity, which is predictable but inflexible.
- Per-room nicknames require a second XMPP account — a heavyweight workaround.
- The v0.2.0 change removed the interactive form, simplifying the join flow to a single command.
- This decision is superseded for echo-suppression purposes by ADR-016; the nickname-derivation itself remains in effect.
