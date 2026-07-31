# ADR-025: Direct Message (DM) bridging via River in-room DMs

Date: 2026-07-23 (initial draft), 2026-07-30 (revised after design review)

## Status

Proposed — design revised after review discussion. No code has been written.

## Context

River supports **in-room direct messages**: end-to-end-encrypted (ECIES)
1:1 messages between two co-members of a room, carried inside the room
contract's state. This is not a separate 1:1 chat system — DMs live in
the same `ChatRoomStateV1` as public messages, in a separate
`direct_messages` sub-state. The River UI calls these "direct messages";
the `riverctl` subcommand group is `dm`.

### What riverctl exposes today

`riverctl dm --help` (riverctl at `~/.cargo/bin/riverctl`) shows five
subcommands:

```
dm send    <ROOM_ID> <RECIPIENT> <MESSAGE>
           Send a DM to a co-member. Recipient accepts a short MemberId
           prefix (first 8 chars) or full MemberId. Plaintext is
           ECIES-encrypted on send.

dm invite  <CARRIER_ROOM> <RECIPIENT> --room <TARGET_ROOM> [-m <MSG>]
           Send a room invitation AS a structured DM, so the recipient's
           River UI renders a clickable "Invitation" card with an Accept
           button — not inert text. The CLI counterpart of the UI's
           "Share invite via DM" button (#252) and the send-side
           counterpart of `dm accept`. Carrier room (where the DM
           travels) and target room (the room being invited to) must
           be different. Added in #457 (2026-07-23).

dm list    <ROOM_ID> [--with <PREFIX>] [--limit N] [--since-minutes N]
           List DMs to/from us in a room, decrypted on display.
           --format json returns an array of threads, each with:
             counterparty (MemberId string), counterparty_nickname,
             messages: [{ direction, timestamp, timestamp_unix,
                          body, purge_token, is_invitation }]

dm purge   <ROOM_ID> <TOKEN>
           Purge (tombstone) a DM addressed to us. Token is a
           32-char hex PurgeToken (BLAKE3 of the sender's signature,
           16 bytes). Once the contract accepts the purge envelope,
           peers drop the message on merge.

dm accept  <ROOM_ID> [--from <SENDER>] [--room <TARGET>] [--nickname N]
           Accept a room invitation embedded as a DM. The River UI can
           "share an invite via DM" (#252): the invitation is ECIES-
           encrypted inside a DirectMessageBody::Invite. This command
           decrypts it and joins the target room.
```

Additionally, `riverctl identity whoami [ROOM]` (added in #439,
2026-07-21) reports our own MemberId for a room — offline, no node
required. With no room argument, it reports MemberIds for all rooms in
local storage. The JSON output is:

```json
{
  "room": "<base58 room key>",
  "member_id": "XZH7MX7W",
  "verifying_key": "<base58>",
  "nickname": "alice",
  "is_owner": false,
  "signing_key_source": "stored"
}
```

This was added specifically for bridge authors (freenet/river#438) so a
gateway can determine its own per-room MemberId without waiting for a
message to arrive. riverjabber already uses `self_member_id` from
`room list --format json` for echo suppression (ADR-022); `identity
whoami` is the dedicated single-room equivalent.

Source: `~/.local/gits/river/cli/src/commands/dm.rs`,
`~/.local/gits/river/cli/src/commands/identity.rs`

### Key architectural properties of River DMs

1. **DMs are in-room, not separate channels.** A DM is sent *within a
   room* to a specific co-member. Both sender and recipient must be
   current members of the room (`direct_messages.rs:45-48`). There is no
   "DM room" or "1:1 room" — the room contract holds both public messages
   and DMs. A DM between Alice and Bob in room R is invisible to other
   members of R (ECIES-encrypted to Bob's `member_vk`), but it lives in
   R's contract state.

2. **No streaming / push mechanism for DMs.** `riverctl message stream`
   (the JSONL stream we use for public messages) outputs **only** public
   messages (`recent_messages`) — confirmed by reading
   `api.rs:subscribe_and_stream()` (line 4819) and `output_message()`
   (line 4195). DMs are in `direct_messages`, a separate sub-state that
   the stream never inspects. The only way to read DMs via riverctl is
   `dm list` (a blocking fetch, not a stream).

3. **No `message_id` for DMs.** Unlike public messages (which have a
   stable `message_id` = BLAKE3 of signature, an i64), DMs are
   identified by a **`PurgeToken`**: a 16-byte BLAKE3 digest of the
   sender's Ed25519 signature (`direct_messages.rs:160-165`), rendered
   as a 32-char hex string. This is stable and unique per DM (128-bit
   birthday bound, adequate against signature grinding). The `dm list`
   JSON output carries `purge_token` on every message — this is the
   closest thing to a stable message identifier for DMs.

4. **Per-pair cap of 100 DMs + global cap of 300.**
   `MAX_DM_MESSAGES_PER_PAIR = 100` (`direct_messages.rs:131`). Per
   ordered `(sender, recipient)` pair. Overflow is silently dropped by
   the contract. `dm send` checks this client-side and surfaces a hard
   error before sending.

   Additionally, as of #524 (2026-07-27), a global
   `max_direct_messages` cap (default 300) bounds the total number of
   DMs across all pairs in a room. The trim keeps the newest DMs by
   `(timestamp, signature)`. This means a room with many active DM
   threads can have older DMs evicted across all pairs, not just within
   a single pair. This cap is **interim** — the intended long-term fix
   is moving DMs out of the room contract into per-member contracts.
   The cap already deleted history on rollout (rooms with >300 DMs lost
   the oldest ones when deployed).

5. **`dm send` / `dm invite` return a `purge_token`, not a message_id.**
   Both commands share a single delivery core (`deliver_dm`,
   `dm.rs:241-423`) that handles membership pre-flight, per-pair-cap
   checks, rejoin bundling, local pre-flight `apply_delta` verification,
   outbound-cache persistence, and JSON output. The JSON output is
   `{"status":"success","recipient":"...","purge_token":"..."}`
   `dm.rs:411-419`). This is the only identifier riverctl gives us at
   send time. Unlike `riverctl message send` (which historically returned
   only `{"status":"success","message":"sent"}` — nothing useful), `dm
   send` has always returned the purge token — which means **echo
   suppression for outgoing DMs is simpler than for public messages**:
   we know the identifier at send time.

   Note: as of riverctl 0.2.9 (#574, 2026-07-30), `message send` now
   also returns `message_id` in its JSON output. The public-message
   echo suppression in ADR-022 was designed before this was available;
   simplifying it is a future task.

   Note: `riverctl message send` historically could not return the
   `message_id` because it was dropped in the CLI output, even though
   `ApiClient::send_message` already computed it internally. This was
   fixed in #574 (2026-07-30). The `purge_token` for DMs, by contrast,
   is derived from the sender's Ed25519 signature (BLAKE3 hash), which
   the client computes locally before sending — so it was always
   available from `dm send`.

6. **Outbound DMs are cached locally.** riverctl persists plaintext of
   sent DMs in a local `outbound_dms` store (`dm.rs:1044-1071`) so
   `dm list` can render the sender's own bubbles as plaintext instead of
   `<sent: ciphertext only>`. This is a riverctl-side cache, not
   something we need to replicate.

7. **Invitation DMs are bidirectional.** DMs can carry structured
   payloads, not just text. Currently the only non-text variant is
   `DirectMessageBody::Invite` — a room invitation embedded in a DM
   (`dm_body.rs:77-90`). The `dm list` JSON output includes
   `is_invitation: true` for these, and the `body` renders as
   `[Invitation to room <prefix>…]` with an optional personal message.
   Both directions are now supported in riverctl:
   - **Receiving:** `dm accept` decrypts an invite DM and joins the
     target room (CLI counterpart of the UI's "Accept" button).
   - **Sending:** `dm invite` (added #457, 2026-07-23) composes a
     structured `DirectMessageBody::Invite` DM, byte-identical to what
     the UI produces. The carrier room (where the DM travels) and the
     target room (what we're inviting them to) must be different. The
     invitation is signed with the target room's own stored key (not
     the carrier sender identity), and the inviter's current membership
     in the target room is verified against fresh network state before
     delivery.

### Current riverjabber state: DMs are structurally blocked

ADR-015 (`015-block-1-to-1-contact-creation-to-prevent-room-name-corruption.md`)
introduced `RiverRoster` which raises `XMPPError("item-not-found")` in
both `jid_username_to_legacy_id()` and `by_legacy_id()`, preventing
slidge from creating `LegacyContact` records. This was necessary because
stray Contact records (created by exploratory IQs to bare room JIDs)
were corrupting room names — slidge's `contacts.by_jid_only_if_exists()`
was returning the stray Contact before checking bookmarks.

ADR-015 explicitly states: "1:1 messaging is structurally impossible
through the gateway, which is intentional for a MUC-only bridge."

To support DMs, we need to carefully re-enable 1:1 contacts without
reintroducing the room-name corruption bug from ADR-015.

### Slidge MAM is MUC-only (discovered during design review)

Slidge's MAM (Message Archive Management, XEP-0313) archive is
MUC-specific. The `MAMStore` (`db/store.py:294`) keys every archived
message by `room_id`. The MAM query handler
(`core/dispatcher/muc/mam.py:55-57`) routes all MAM queries through
`get_muc_from_stanza()` → `muc.send_mam(iq)`. There is no contact-level
MAM handler. The `archive_only=True` parameter in `send_text()` is
documented as "only in groups" and is implemented in `group/archive.py`.

**Impact on DMs:** DM messages delivered to a 1:1 contact chat via
`contact.send_text()` are sent to the XMPP client but are NOT archived
in slidge's server-side MAM store. There is no server-side history
retrieval for 1:1 chats.

**Mitigation:** The user's XMPP client (jabber.el) keeps its own local
message history (`jabber.db`, SQLite). DM messages received by jabber.el
are stored locally and persist across client restarts. The `check-dms`
command (§3) fetches missed DMs from River on demand, covering the "DMs
received while the client was offline" gap. Together, local client
history + on-demand `check-dms` cover the single-client use case without
needing server-side MAM. Cross-device/cross-client history sync is a
known limitation relevant only for multi-client users.

### XEP-0356 (Privileged Entity) is not configured

The Prosody deployment (`deploy/prosody.cfg.lua`) does not load
`mod_privilege`. This means slidge cannot:
- Push contacts to the user's roster (`add_to_roster()` hits
  `PermissionError` at `contact.py:414`)
- Push MUC bookmarks to the user's client (`add_to_bookmarks()` hits
  `PermissionError` at `room.py:1457`)

This is why the user manually joins rooms via the `rooms` command output
rather than seeing bookmarks appear automatically. The same pattern
applies to DM contacts: the user manually adds them to their roster via
`jabber-roster-change` (or equivalent in other clients).

Enabling `mod_privilege` in Prosody is a deployment change (not a code
change) that could be done later to enable automatic roster/bookmark
push. It is not required for the initial DM implementation.

## Decision

This ADR proposes a design for bridging River in-room DMs to XMPP 1:1
chats via slidge's `LegacyContact` / `LegacyRoster` framework. The
design is tailored to riverjabber's subprocess-based architecture (we
shell out to `riverctl`, we don't sign locally) and the user's
single-client (jabber.el) workflow.

### 1. XMPP mapping: DMs → 1:1 chats (LegacyContact)

River in-room DMs map to XMPP 1:1 (chat) messages, **not** MUC private
messages. This is the standard slidge pattern:

- Each River co-member we've exchanged DMs with becomes a
  `LegacyContact` in slidge's roster.
- The contact's `legacy_id` is a composite:
  `"<member_id>--<full_room_key>"` (e.g.
  `"xzh7mx7w--jcah8uepof7xwtetdg2q4kpx4g8n1qdzao6qdsxbexhl"`).
  The MemberId comes first (who we're talking to), the full room key
  second (which room the DM thread lives in). See §2 for the separator
  choice and §6 for the ADR-015 guard.
- The contact's JID username is derived from the `legacy_id` via
  slidge's `legacy_id_to_jid_username()`. The resulting JID is
  `xzh7mx7w--jcah8uepof7xwtetdg2q4kpx4g8n1qdzao6qdsxbexhl@riverjabber.localhost`.
- Incoming DMs from that MemberId are delivered via
  `contact.send_text(body, legacy_msg_id=purge_token)`.
- Outgoing 1:1 messages from the XMPP client trigger
  `LegacyContact.on_message()`, which calls `riverctl dm send`.
- The contact's display name is set to `"<nickname> (<room_name>)"`
  (e.g. `"alice (Freenet)"`), using the room name from `riverctl room
  list --format json` and the `counterparty_nickname` from `dm list`
  output.

Using the **full room key** (not an 8-char prefix) in the `legacy_id`
eliminates the need for a prefix-to-full-key resolution step on
outgoing DMs. The gateway has the full room key directly in the
`legacy_id` and can pass it straight to `riverctl dm send`. This trades
longer JIDs (~60 characters) for implementation simplicity — no lookup
table, no stale-cache risk after joining new rooms.

This is the model used by matridge (Matrix), signalbridge, and other
slidge plugins. It gives us: read markers (XEP-0333), and
carbon-copying (XEP-0363) for free, via slidge's existing
`RecipientMixin` infrastructure. MAM archiving, edits (XEP-0308), and
reactions (XEP-0444) are not available for 1:1 chats in slidge 0.4.1
(MAM is MUC-only; River DMs don't support edits or reactions anyway —
see §9).

### 2. Separator character: double dash (`--`)

The composite `legacy_id` uses `--` (double dash, U+002D U+002D) as the
separator between MemberId and room key:

```
xzh7mx7w--jcah8uepof7xwtetdg2q4kpx4g8n1qdzao6qdsxbexhl
```

**Why not colon (`:`)?** RFC 7622 (which obsoletes RFC 6122) explicitly
disallows colon in XMPP localparts. The prohibited characters are:
`"` `&` `'` `/` `:` `>` `@` and space (U+0022, U+0026, U+0027, U+002F,
U+003A, U+003E, U+0040, U+0020). The hyphen (`-`, U+002D) is allowed.

**Why not dot (`.`) or single dash (`-`)?** Both are valid in XMPP
localparts, but single dash risks ambiguity (a single `-` could appear
within a base58 key in some encodings, though the standard base58
alphabet does not include `-`). Double dash is visually distinct and
unambiguous — it cannot appear in either a MemberId (8 chars of base58)
or a base58 room key.

The base58 alphabet (`123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqr
stuvwxyz`) contains neither `-` nor `.` nor `:`, so all three separators
are technically safe from collisions. Double dash was chosen for visual
clarity and RFC 7622 compliance.

### 3. Incoming DMs: on-demand `check-dms` command (no polling)

Since `riverctl message stream` does not emit DM events, the only way to
discover incoming DMs is `dm list` (a blocking fetch). Rather than
running a background polling task, the gateway exposes a **`check-dms`
chat command** that the user triggers manually when they want to check
for new DMs.

This mirrors the existing MUC workflow: the user runs `rooms` to
discover joined rooms, then manually joins them. For DMs, the user runs
`check-dms` to discover new DMs, then manually opens the contact chat.

**DMs from new (not-yet-added) contacts wait indefinitely.** The DMs
live in the room contract's `direct_messages` sub-state, which is part
of the room state every member syncs. They do not expire and are not
affected by whether the user has "read" them or added the contact to
their roster. A new contact's DMs can sit unchecked for weeks or months
with no loss — when the user eventually runs `check-dms`, they will
still appear as new (their `purge_token` won't be in
`_seen_dm_tokens`). When the user adds the contact and opens the chat,
the DMs are delivered.

The caveats are the **per-pair cap of 100 DMs** and the **global cap of
300 DMs** across all pairs in a room (see Context §4). If a counterparty
sends more than 100 DMs before the user checks, the oldest messages in
that `(sender, recipient)` pair are silently dropped by the contract.
If the room has many active DM threads and the global total exceeds 300,
the oldest DMs across all pairs are evicted. So if someone sends 150 DMs
over two months, only the most recent 100 would be visible when the user
finally checks. These are River protocol limitations, not riverjabber
ones — the same would happen on the River web UI.

**`check-dms` flow:**

1. User sends `check-dms` to the gateway (`riverjabber.localhost`).
2. For each joined room, the gateway calls
   `riverctl dm list <ROOM_ID> --format json --limit 100`.
3. The gateway maintains an in-memory
   `session._seen_dm_tokens: dict[str, set[str]]` (keyed by room key,
   containing seen `purge_token` values). DMs whose `purge_token` is
   already in the seen set are skipped. New tokens = new DMs.
4. The gateway replies with a text summary in the gateway chat:

   ```
   3 new DM(s):
     alice (Freenet): 2 new
       xmpp:xzh7mx7w--jcah8uepof7xwtetdg2q4kpx4g8n1qdzao6qdsxbexhl@riverjabber.localhost
     bob (Off Topic): 1 new
       xmpp:bn2k9ajz--dbn1juvwasjwxjmnngdwsts5sjkhw5jwaxgtnj1wxj5@riverjabber.localhost
   ```

5. For **known contacts** (already in slidge's DB / user's roster): new
   DMs are delivered immediately to the existing 1:1 contact chat via
   `contact.send_text(body, legacy_msg_id=purge_token)`. The user sees
   them when they open the chat buffer (jabber.el stores them in
   `jabber.db` even if the buffer isn't open at that moment).
6. For **new contacts** (counterparty not yet in slidge's DB): DMs are
   NOT delivered yet. The gateway only reports the JID. The user adds
   the contact to their roster manually (e.g. `jabber-roster-change` in
   jabber.el), opens a chat, and the DMs are delivered at that point
   (see §4 below for the delivery trigger on contact creation).
7. Outgoing DMs in the `dm list` output (`direction: "outgoing"`) are
   our own sent messages — their `purge_token` is added to
   `_seen_dm_tokens` so they don't show up as "new." See §5 on echo
   suppression.
8. `is_invitation: true` DMs are rendered as a human-readable
   notification (see §7).

**No background polling task.** There is no `_dm_poll_task`, no poll
interval, no env var for interval configuration. The user triggers the
fetch manually. This eliminates the complexity of background task
lifecycle management (start on join, cancel on leave, restart on crash)
and fits the "DMs are ephemeral notes" model — the user checks when
someone tells them "I sent you a DM."

**Subprocess cost:** Each `check-dms` call spawns N `riverctl dm list`
subprocesses (one per joined room). For <10 rooms this is a
short-lived burst (fetch + decrypt + exit per room). Acceptable for a
single-user gateway.

### 4. DM delivery on contact creation

When a user opens a chat with a DM contact JID for the first time (new
contact), slidge creates the `LegacyContact` via `by_jid()` or
`by_legacy_id()`. The gateway uses this as the trigger to fetch and
deliver any pending DMs for that contact:

1. Slidge calls `RiverRoster.by_legacy_id(legacy_id)` (which now allows
   composite IDs — see §6).
2. The gateway creates the `RiverContact`, parses the `legacy_id` to
   extract the MemberId and room key.
3. The gateway calls `riverctl dm list <ROOM_KEY> --format json --limit
   100 --with <MEMBER_ID>` to fetch the full DM thread with that
   counterparty.
4. DMs not yet in `_seen_dm_tokens` are delivered to the 1:1 chat via
   `contact.send_text(body, legacy_msg_id=purge_token)`, with the
   `when` parameter set from the DM's `timestamp_unix` so they appear
   with their original send time.
5. All delivered DM `purge_token` values are added to
   `_seen_dm_tokens`.

This is the equivalent of `fill_participants()` starting the stream for
MUCs — the user's action of opening the chat triggers the fetch.

For subsequent `check-dms` runs, new DMs for already-known contacts are
delivered immediately (step 5 in §3). The contact-creation trigger only
fires once, for the first encounter.

### 5. Echo suppression for DMs

`dm send` returns the `purge_token` at send time. This is strictly
better than the public-message case (where `riverctl message send`
returns `{"status":"success","message":"":"sent"}` — nothing useful).
Echo suppression is simple:

- On `dm send` success, add the returned `purge_token` to
  `_seen_dm_tokens[room_key]`.
- When `check-dms` next runs `dm list`, our outgoing DM appears with
  `direction: "outgoing"` and the same `purge_token` — already in the
  seen set, so it's skipped.

No author-lookup, no race window, no `archive_only` workaround, no
`_pending_xmpp_ids` deque needed. The `purge_token` is the stable
identifier we wished `message send` gave us for public messages.

For slidge's `id_map`: we pass `legacy_msg_id=purge_token` to
`contact.send_text()` so that slidge populates `id_map` for the contact
(enabling read markers via XEP-0333). On the outgoing side,
`on_message()` should return the `purge_token` (extracted from `dm send`
output) so the dispatcher populates `id_map` from the XMPP side too.

Note: as of riverctl 0.2.9 (#574, 2026-07-30), `riverctl message send
--format json` now also returns the `message_id` at send time. This
narrowed the gap between the DM and public-message paths, but the DM
approach remains cleaner because the `purge_token` was always available
from `dm send` (even before #574), while the public-message echo
suppression in ADR-022 was designed when `message send` returned nothing.
Simplifying ADR-022 to use the new `message_id` return is a future
refactoring task.

### 6. Re-enabling LegacyContact without reintroducing ADR-015's bug

ADR-015 blocked `LegacyRoster.by_legacy_id()` and
`jid_username_to_legacy_id()` to prevent stray Contact records from
corrupting room names. The bug was: XMPP clients send exploratory IQs
to bare room JIDs (e.g. `<room_key>@riverjabber.localhost`), slidge
routes them to the Contact handler, which lazily creates a Contact
with the room JID, and that Contact then intercepts disco#info
responses meant for the MUC.

The fix distinguishes room JIDs from contact JIDs by the presence of
the `--` separator. Contact JIDs always contain `--` (separating
MemberId from room key), while room JIDs are bare base58 keys with no
`--`. We re-enable `by_legacy_id()` with a guard:

```python
async def by_legacy_id(self, legacy_id):
    # Only allow composite (member--room) IDs, not bare room keys
    if "--" not in legacy_id:
        raise XMPPError(
            condition="item-not-found",
            text="Not a valid DM contact ID.",
        )
    return await super().by_legacy_id(legacy_id)

async def jid_username_to_legacy_id(self, username):
    # Reject usernames that look like bare room keys (no separator)
    if "--" not in username:
        raise XMPPError(
            condition="item-not-found",
            text="This looks like a room JID, not a DM contact.",
        )
    return await super().jid_username_to_legacy_id(username)
```

This preserves ADR-015's protection (room JIDs never create Contacts)
while allowing DM contacts with composite IDs. The `--` separator is
safe because base58 does not include `-`, so a bare room key can never
contain `--`.

### 7. Invitation DMs (`dm invite` / `dm accept`)

Invitation DMs are deferred — both the accept flow and the send flow —
to follow-up ADRs. For the initial implementation, incoming invitation
DMs (`is_invitation: true` in `dm list` output) are rendered as a
human-readable text notification in the `check-dms` output:

```
  alice (Freenet): 1 new [invitation]
    xmpp:xzh7mx7w--jcah8uepof7xwtetdg2q4kpx4g8n1qdzao6qdsxbexhl@riverjabber.localhost
    [Invitation to room <prefix> — use 'riverctl dm accept' to join]
```

The user can run `riverctl dm accept` directly from a terminal if they
want to accept the invitation. A future ADR could bridge this to a
gateway command or a reply-based "accept" flow in the 1:1 chat.

Sending invitation DMs from the XMPP side (`dm invite`) is also
deferred. The initial implementation focuses on text DMs only.

### 8. Gateway command: `check-dms` (only)

The initial implementation uses a single gateway command:

- **`check-dms`**: Fetches `dm list` from all joined rooms, reports new
  DMs with contact JIDs, and delivers new DMs for known contacts.

No separate `dm-threads` command is needed. The user's XMPP roster is
the DM thread list — all known DM contacts appear in the roster after
the user manually adds them. `check-dms` tells the user who has new
messages; the roster shows who the known DM contacts are. This mirrors
the MUC pattern where `rooms` lists joined rooms and the user manually
joins them.

Initiating DMs from the XMPP side without a prior incoming DM (OQ7) is
deferred to a separate ADR. See Future Work.

### 9. DM edits and reactions

River's DM system does not currently support edits or reactions — the
`direct_messages` sub-state has `messages` and `purges` only, no edit
or reaction mechanisms. `dm send` / `dm invite` / `dm list` / `dm purge`
/ `dm accept` are the only operations. So we do not need to bridge
XEP-0308 or XEP-0444 for DMs.

If River adds DM edits/reactions in the future, the `purge_token`-based
`legacy_msg_id` mapping (§5) provides the foundation — slidge's
`contact.correct()` and `contact.react()` would work the same way they
do for MUC messages.

### 10. DM purge (deletion)

`riverctl dm purge` tombstones a DM addressed to us. The XMPP equivalent
is XEP-0424 (Message Retraction). However:

- Purge is recipient-initiated (the recipient tombstones the sender's
  message), not sender-initiated. This is different from public message
  deletion (sender deletes their own message). XEP-0424 retraction is
  sender-initiated.
- Purge is more like "delete this message from my view" than "retract
  this message from everyone's view." The contract drops the message on
  merge for all peers, but the intent is recipient-side cleanup.

Given this semantic mismatch, DM purge bridging is deferred. The user
can run `riverctl dm purge` directly if needed. A future ADR could
bridge it to XEP-0424 if the semantics are clarified.

### 11. Contact lifecycle and roster management

**Contacts persist indefinitely.** Once a DM contact is created in
slidge's DB and added to the user's XMPP roster, it is never
automatically removed. Leaving a River room does not remove the DM
contact — the DM history in the user's local `jabber.db` should not
disappear from the roster.

**No automatic roster push.** Since `mod_privilege` is not enabled in
Prosody, slidge cannot push contacts to the user's roster. The user
manually adds DM contacts via their XMPP client's roster management
(e.g. `jabber-roster-change` in jabber.el). This is the same pattern
used for the gateway itself and for MUC joins.

**Subscription handling.** When the user adds a DM contact to their
roster first (the normal flow), the XMPP client sends a `subscribe`
presence to the contact JID. Slidge's presence dispatcher
(`core/dispatcher/presence.py:46-56`) receives it, creates the contact,
and auto-accepts the subscription (`on_friend_request()` →
`is_friend = True` → sends `subscribed`). No manual subscription
acceptance is needed because the user initiated it.

The reverse direction (slidge creating the contact first and sending a
subscription request to the user) does not happen in this design because
`check-dms` does not auto-create contacts for new counterparties — it
only reports their JIDs. The user always adds the contact manually
first.

**Re-discovery after jabber.el restart.** Contacts persist in the
Prosody roster on the server side. After a fresh jabber.el start, DM
contacts are already in the roster — no re-add needed. The user runs
`check-dms` to see who has new messages, then opens the existing
contact's chat to view them. This is identical to how the gateway itself
(`riverjabber.localhost`) persists in the roster across restarts.

### 12. Multi-room DM contacts

If the same person is in multiple rooms with us and sends DMs in
multiple rooms, we get multiple contacts — one per (room, MemberId)
pair. Each has a distinct `legacy_id` (`<member_id>--<room_key>`) and
a distinct display name (`"alice (Freenet)"` vs `"alice (Off Topic)"`).

This is the correct model. River has no cross-room identity — MemberIds
are per-room, derived from per-room signing keys. Merging contacts
across rooms would require a heuristic (nickname matching) that is
fragile and architecturally dishonest. The display name with room name
context makes it clear which room each contact corresponds to.

## Consequences

- **DMs become functional in both directions.** Incoming River DMs are
  delivered to XMPP 1:1 chats; outgoing 1:1 messages are sent as River
  DMs via `riverctl dm send`.

- **ADR-015 is partially superseded.** The blanket block on
  `LegacyContact` creation is replaced with a targeted `--` guard that
  allows composite (member--room) IDs while still blocking bare room
  keys. Room name corruption is prevented by the separator-based guard.

- **On-demand, not real-time.** Incoming DMs are only fetched when the
  user runs `check-dms`. There is no background polling, no push, no
  automatic delivery. This is the fundamental trade-off of not having a
  DM stream in riverctl. The user must manually trigger DM checks.

- **No server-side MAM for 1:1 DMs.** Slidge's MAM archive is
  MUC-only. DM messages are stored in the user's local XMPP client
  history (jabber.el's `jabber.db`), not in a server-side archive.
  Cross-device/cross-client history sync is not available. This is
  acceptable for the single-client (jabber.el) use case.

- **Contact JIDs are long and composite.** Users see contacts like
  `xzh7mx7w--jcah8uepof7xwtetdg2q4kpx4g8n1qdzao6qdsxbexhl@riverjabber.localhost`
  with display name `"alice (Freenet)"`. The full room key is used
  (not an 8-char prefix) to eliminate prefix-resolution complexity.
  This is functional but visually long. The display name makes it
  human-readable in the roster.

- **Manual roster management.** The user manually adds DM contacts to
  their XMPP roster (no automatic roster push). This is consistent with
  the existing MUC join workflow (manual join via `rooms` command
  output).

- **`purge_token` is the DM message identifier.** It plays the same
  role as `message_id` for public messages: stable, unique, usable for
  de-dup and `id_map` population. The 32-char hex form is passed as
  `legacy_msg_id` (a string) to slidge.

- **`dm send` returning `purge_token` simplifies echo suppression.**
  Unlike `riverctl message send` (which returns nothing useful), `dm
  send` returns the identifier at send time. No race window, no
  author-lookup fallback, no `archive_only` workaround needed for DMs.

- **Invitation DMs are not bridged initially.** They are rendered as
  text notifications in `check-dms` output. The accept and send flows
  are deferred to follow-up ADRs.

- **One subprocess per room per `check-dms` call.** Each call spawns N
  `riverctl dm list` subprocesses (one per joined room). For N < 10
  rooms this is acceptable. The subprocesses are short-lived (fetch +
  decrypt + exit).

## Resolved open questions

1. **Separator character:** Double dash (`--`). RFC 7622 disallows
   colon (`:`) in XMPP localparts. Hyphen is allowed. Double dash is
   visually distinct and cannot appear in base58 MemberIds or room keys.

2. **Polling vs. on-demand:** On-demand. No background polling. The user
   runs `check-dms` manually when they want to check for new DMs. This
   eliminates poll interval configuration and background task lifecycle
   management.

3. **Contact lifecycle:** Persist indefinitely. No automatic removal.
   The user's XMPP roster is the DM contact list. Leaving a room does
   not remove DM contacts.

4. **Room key in `legacy_id`:** Full room key, not 8-char prefix. This
   eliminates the need for prefix-to-full-key resolution on outgoing
   DMs. The trade-off is longer JIDs (~60 characters).

5. **MAM archiving for 1:1 chats:** Not available (slidge MAM is
   MUC-only). The user's local XMPP client history (`jabber.db`) is the
   DM archive. `check-dms` covers the "missed while offline" gap. No
   server-side backfill needed for the single-client use case.

6. **Multi-room DM contacts:** Accept duplication. One contact per
   (room, MemberId) pair. No merging. Display name includes room name
   for disambiguation.

7. **Initiating DMs without prior incoming:** Deferred to a separate
   ADR. The initial implementation only supports replying to existing
   DM contacts (discovered via `check-dms`).

## Future work

- **Initiating DMs from the XMPP side (OQ7).** A gateway command (`dm
  new <room> <member_id>`) could create a contact and open a chat
  without a prior incoming DM. This requires the user to know the
  recipient's MemberId (from `riverctl member list`). Deferred to a
  separate ADR. Note: when this is implemented, the edge case of
  sending a DM to a contact that doesn't exist in slidge's DB yet must
  be handled — `on_message()` would need to create the contact on the
  fly and validate that the MemberId is a current member of the room.

- **Upstream: DM stream in riverctl.** If riverctl adds a `dm stream`
  subcommand (or extends `message stream` to emit DM events), we could
  switch from on-demand `check-dms` to real-time subscription,
  eliminating the manual check requirement. The River UI gets real-time
  DMs via the subscription mechanism; riverctl just doesn't expose it
  for DMs yet. This would be the highest-impact upstream contribution
  for DM bridging.

- **Upstream: `message send` returning `message_id` — IMPLEMENTED.** As
  of riverctl 0.2.9 (#574, 2026-07-30), `riverctl message send --format
  json` now returns `{"status":"success","message":"sent","message_id":
  "..."}`. This was the upstream improvement noted in earlier drafts of
  this ADR. It means the public-message echo suppression in ADR-022
  could potentially be simplified to stash the `message_id` at send time
  (like the DM approach with `purge_token`), eliminating the
  author-lookup race window and `_pending_xmpp_ids` deque. That
  refactoring is a separate task from this ADR.

- **Invitation DM accept flow.** §7 outlines the design; implementation
  deferred until core DM bridging is stable.

- **Invitation DM send flow.** `dm invite` (#457) makes it possible to
  send structured invitation DMs from riverctl. Bridging this to XMPP
  is a natural follow-up. Deferred until the core DM flow and the
  invitation-DM accept flow are both stable.

- **DM purge bridging.** §10 outlines the semantic mismatch; deferred.

- **Enable `mod_privilege` in Prosody.** A deployment change (not a
  code change) that would enable automatic roster push and bookmark
  push. Would eliminate the manual roster-add step for DM contacts and
  the manual MUC join step. Not required for the initial implementation.

- **`identity whoami` for self-identification.** The new `identity
  whoami` command (#439) could replace or supplement the
  `self_member_id` field from `room list --format json` that
  riverjabber currently uses for echo suppression (ADR-022). Since
  `whoami` is offline and fast (~8ms, no WebSocket), it could be used
  for per-room MemberId refresh without a full `room list` round-trip.
  However, `room list --format json` already provides this value
  alongside room names, so the practical benefit is marginal unless we
  add a per-room refresh path that doesn't go through `room list`.

## References

- riverctl `dm` subcommands (send, invite, list, purge, accept) —
  `~/.local/gits/river/cli/src/commands/dm.rs`
- `dm invite` commit: `c9e44e5f` (#457, 2026-07-23) — send-side
  counterpart of `dm accept`; shares `deliver_dm` core with `dm send`
- `dm send` documentation commit: `344ef68e` (#455, 2026-07-23) —
  docs-only, README + cli/README examples
- riverctl `identity whoami` —
  `~/.local/gits/river/cli/src/commands/identity.rs`
- `identity whoami` commit: `6c65bf2f` (#439, 2026-07-21) — reports
  own MemberId per room (offline), added for bridge authors (#438)
- River DM state model (ECIES, PurgeToken, per-pair cap) —
  `~/.local/gits/river/common/src/room_state/direct_messages.rs`
- River DM body encoding (Text, Invite variants, magic-byte + CBOR) —
  `~/.local/gits/river/common/src/room_state/dm_body.rs`
- `riverctl message stream` (does NOT emit DMs) —
  `~/.local/gits/river/cli/src/api.rs:subscribe_and_stream()` (line 4819),
  `output_message()` (line 4195)
- `riverctl message send` JSON output (now returns `message_id` as of
  riverctl 0.2.9) —
  `~/.local/gits/river/cli/src/commands/message.rs:170-177`,
  commit `2a37974e` (#574, 2026-07-30)
- `riverctl message reply` JSON output (now returns `message_id` as of
  riverctl 0.2.8) — commit `9e663e3a` (#568, 2026-07-30)
- Reaction `reactors` field (who reacted, not just count) —
  commit `2a37974e` (#574, 2026-07-30), additive to `message list` and
  stream `type:"reaction"` events
- Global DM cap (`max_direct_messages`, default 300) —
  commit `c1006ce6` (#524, 2026-07-27),
  `~/.local/gits/river/common/src/room_state/configuration.rs`,
  `~/.local/gits/river/common/src/room_state/direct_messages.rs`
- DM archive fix (stop sync churn from destroying DM archives) —
  commit `865c044f` (#529, 2026-07-28)
- `dm list --format json` output shape —
  `~/.local/gits/river/cli/src/commands/dm.rs:759-787` (JSON branch)
- `dm send` / `dm invite` JSON output (returns `purge_token`) —
  `~/.local/gits/river/cli/src/commands/dm.rs:411-419`
- `deliver_dm` shared delivery core (text + invite DMs) —
  `~/.local/gits/river/cli/src/commands/dm.rs:241-423`
- `format_dm_body_for_cli` (invite DM body rendering) —
  `~/.local/gits/river/cli/src/commands/dm.rs:1392-1408`
- River reaction size limit (reactions are messages, subject to
  `max_message_size`) —
  `~/.local/gits/river/common/src/room_state/message.rs:310-312`,
  `common/src/room_state/configuration.rs:182` (default 1000 bytes)
- RFC 7622 (XMPP address format, localpart prohibited characters) —
  https://www.rfc-editor.org/info/rfc7622
- slidge `LegacyContact` (1:1 chat model, friend request lifecycle) —
  `slidge/contact/contact.py`
- slidge `LegacyRoster` (contact lookup, `by_legacy_id`, `fill`) —
  `slidge/contact/roster.py`
- slidge `RecipientMixin` (`on_message`, `on_react`, `on_displayed`) —
  `slidge/core/mixins/recipient.py`
- slidge `MessageTextMixin` (`send_text`, `correct`, `react`,
  `archive_only`) — `slidge/core/mixins/message_text.py`
- slidge MAM (MUC-only, `MAMStore`, `archive_only` group-only) —
  `slidge/db/store.py:294`, `slidge/core/dispatcher/muc/mam.py`,
  `slidge/group/archive.py:65`
- slidge presence dispatcher (subscription handling) —
  `slidge/core/dispatcher/presence.py:46-56`
- slidge `add_to_roster` (XEP-0356, PermissionError fallback) —
  `slidge/contact/contact.py:399-423`
- slidge `add_to_bookmarks` (XEP-0356, PermissionError fallback) —
  `slidge/group/room.py:1463-1567`
- slidge command system (gateway commands, ad-hoc, chat commands) —
  `slidge/command/base.py`, `slidge/command/categories.py`
- Partially supersedes [ADR-015](015-block-1-to-1-contact-creation-to-prevent-room-name-corruption.md)
  (blanket Contact block → targeted `--` composite-ID guard)
- Depends on [ADR-021](021-message-identity-via-river-message-id.md)
  pattern (`legacy_msg_id` → `id_map` → de-dup), adapted for
  `purge_token` instead of `message_id`
- Related: [ADR-022](022-replay-dedup-and-echo-suppression-via-id-map-and-author-lookup.md)
  (echo suppression pattern; `self_member_id` from `room list --format json`
  is the same value `identity whoami` now reports explicitly. The DM
  echo suppression is simpler because `dm send` returns the `purge_token`
  at send time, unlike `message send` which returns nothing useful.)
