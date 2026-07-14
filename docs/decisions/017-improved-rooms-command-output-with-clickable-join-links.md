# ADR-017: Improved rooms command output with clickable join links

## Status
Accepted

## Context
`CmdRooms` previously dumped raw `riverctl room list` output with mixed-case owner keys. Profanity's `/join` requires lowercased keys. Gajim users needed to manually construct `xmpp:` links. The raw output was not directly usable by either client.

## Decision
`CmdRooms` uses `_riverctl_room_list()` (the existing parser). Output format per room:

- RoomName
- `Join: xmpp:<lowercased_key>@riverjabber.localhost?join`
- `Owner key: <original_mixed_case_key>`

Gajim users click the link; Profanity users copy-paste the lowercased key.

## Consequences

- Both Gajim and Profanity users get directly usable output from the rooms command.
- The original mixed-case key is preserved for reference, while the join link uses the lowercased form clients require.
- The rooms command is no longer a raw passthrough; it is a parsed, formatted view.
- Any future client with different key-case requirements would need its own handling.
