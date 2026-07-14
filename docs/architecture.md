# Architecture

## Overview

riverjabber bridges Freenet River 2.0 chat rooms to XMPP so that a
local user can participate in River rooms using any standard XMPP
client (e.g., Gajim, jabber.el).

The bridge is a local-only, single-user gateway. It runs on the same
machine as the XMPP client, bound to the loopback interface. There is
no multi-tenancy, no server-to-server federation, and no public
service. The gateway operator is the sole user of the bridge.

## Architecture

```
        ┌───────────────────────────────────────────────────┐
        │                  Local Machine                    │
        │                                                   │
  ┌─────▼──────┐    ┌──────────────────┐    ┌───────────┐   │
  │  Freenet   │◄──►│  riverjabber.py  │◄──►│  Prosody  │   │
  │  River     │    │  (slidge-based)  │    │  (XMPP)   │   │
  │  (daemon)  │    │  XEP-0114 comp.  │    │  server   │   │
  └────────────┘    └──────────────────┘    └─────┬─────┘   │
                                                  │         │
                                           ┌──────▼──────┐  │
                                           │ XMPP Client │  │
                                           │ (Gajim, etc)│  │
                                           └─────────────┘  │
        └──────────────────────────────────────────────────┘
```

Data flow:

```
River → riverctl message stream → riverjabber.py → slidge → Prosody → XMPP client
XMPP client → Prosody → slidge → riverjabber.py → riverctl message send → River
```

## History (why not IRC, why not slixmpp raw)

The project originally used a raw slixmpp.ComponentXMPP subclass.
That approach worked but required manual implementation of:

- MUC join/leave protocol (presence stanzas)
- Participant tracking and nicknames
- Bookmarks and room discovery
- Echo suppression

Before the XMPP component approach, the project used an IRC-based
pipeline (River → bridge.py → Ergo IRCd → Biboumi → Prosody). This
was abandoned because:

- Biboumi's MUC-to-IRC mapping was lossy (no nick changes, limited
  participant metadata)
- Maintaining four daemons (riverctl + bridge.py + Ergo + Biboumi +
  Prosody) for a single-user bridge was unnecessary complexity
- Biboumi does not support standalone c2s and requires a parent XMPP
  server

The current approach uses the slidge library (v0.3.11), which is a
Python framework purpose-built for XMPP gateways. Slidge provides:

- XEP-0114 component protocol (via slixmpp under the hood)
- MUC presence/occupant management
- LegacyMUC → XMPP MUC mapping
- Bookmarks (room auto-discovery on login)
- Command system (adhoc + chat commands)
- Participant caching with database persistence
- Nickname change propagation

Switching to slidge eliminated ~150 lines of hand-written XMPP
protocol logic and replaced it with ~230 lines of River-specific
logic.

## Data directories

River state and gateway state live in two sibling directories under
`~/.local/share/riverjabber`:

```
~/.local/share/riverjabber/
    ├── rooms.json          ← riverctl's room database
    └── slidge/             ← slidge's gateway database and caches
        ├── slidge.sqlite   ← registrations, rooms, participants, MAM
        ├── bob_store/      ← cached file attachments
        └── slidge_avatars_v3/  ← cached avatar images
```

`riverctl --config-dir` points to `~/.local/share/riverjabber` directly.
The slidge `--home-dir` points to `~/.local/share/riverjabber/slidge`.

The `slidge.sqlite` database is the most critical file: it contains
user registrations, room mappings, participant state, and MAM archive.
It should be backed up alongside `rooms.json`.

## Case-sensitivity of Freenet keys

Freenet owner keys are case-sensitive (Base64Url characters). XMPP
lowercases everything. Therefore, when riverjabber receives a room
reference from XMPP (lowercased), it must recover the original
case-sensitive key. This is done by calling `riverctl room list` and
matching keys case-insensitively.

This is the only reason `riverctl room list` is needed after the
initial bookmark setup. A future optimization would be to store the
case-sensitive key alongside the lowercased version in the slidge DB
at join time, avoiding the subprocess call.

## Key design decisions

Individual design decisions are documented as ADRs (Architecture
Decision Records) in [decisions/](decisions/). See
[decisions/README.md](decisions/README.md) for an index.

## Client compatibility

See [client-compatibility.md](client-compatibility.md) for the
XMPP client compatibility table.

## Testing

See [testing.md](testing.md) for test suite information and
instructions for AI agents.
