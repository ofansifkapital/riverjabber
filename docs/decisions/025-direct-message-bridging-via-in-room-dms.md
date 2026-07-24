# ADR-025: Direct Message (DM) bridging via River in-room DMs

Date: 2026-07-23

## Status

Proposed — research draft for discussion. No code has been written.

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

1. **DMs are in-room, not separate channels.** A DM is sent *within* a
   room to a specific co-member. Both sender and recipient must be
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
   `dm list` (a polling/blocking fetch, not a stream).

3. **No `message_id` for DMs.** Unlike public messages (which have a
   stable `message_id` = BLAKE3 of signature, an i64), DMs are
   identified by a **`PurgeToken`**: a 16-byte BLAKE3 digest of the
   sender's Ed25519 signature (`direct_messages.rs:160-165`), rendered
   as a 32-char hex string. This is stable and unique per DM (128-bit
   birthday bound, adequate against signature grinding). The `dm list`
   JSON output carries `purge_token` on every message — this is the
   closest thing to a stable message identifier for DMs.

4. **Per-pair cap of 100 DMs.** `MAX_DM_MESSAGES_PER_PAIR = 100`
   (`direct_messages.rs:131`). Per ordered `(sender, recipient)` pair.
   Overflow is silently dropped by the contract. `dm send` checks this
   client-side and surfaces a hard error before sending.

5. **`dm send` / `dm invite` return a `purge_token`, not a message_id.**
   Both commands share a single delivery core (`deliver_dm`,
   `dm.rs:241-423`) that handles membership pre-flight, per-pair-cap
   checks, rejoin bundling, local pre-flight `apply_delta` verification,
   outbound-cache persistence, and JSON output. The JSON output is
   `{"status":"success","recipient":"...","purge_token":"..."}`
   (`dm.rs:411-419`). This is the only identifier riverctl gives us at
   send time. Unlike `riverctl message send` (which returns nothing
   useful), `dm send` does return the purge token — which means **echo
   suppression for outgoing DMs is simpler than for public messages**:
   we know the identifier at send time.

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

## Decision

This ADR proposes a design for bridging River in-room DMs to XMPP 1:1
chats via slidge's `LegacyContact` / `LegacyRoster` framework. The
design is tailored to riverjabber's subprocess-based architecture (we
shell out to `riverctl`, we don't sign locally).

### 1. XMPP mapping: DMs → 1:1 chats (LegacyContact)

River in-room DMs map to XMPP 1:1 (chat) messages, **not** MUC private
messages. This is the standard slidge pattern:

- Each River co-member we've exchanged DMs with becomes a
  `LegacyContact` in slidge's roster.
- The contact's `legacy_id` is the **MemberId** (8-char string, e.g.
  `"XZH7MX7W"`), scoped to a specific room. Since MemberIds are
  per-room, the same person in two different rooms has two separate
  contacts (see §4 below on disambiguation).
- The contact's JID username is derived from the MemberId (slidge's
  `legacy_id_to_jid_username()` → e.g. `xzh7mx7w@riverjabber.localhost`).
- Incoming DMs from that MemberId are delivered via
  `contact.send_text(body, legacy_msg_id=purge_token)`.
- Outgoing 1:1 messages from the XMPP client trigger
  `LegacyContact.on_message()`, which calls `riverctl dm send`.

This is the model used by matridge (Matrix), signalbridge, and other
slidge plugins. It gives us: MAM archiving, read markers (XEP-0333),
edits (XEP-0308), reactions (XEP-0444), and carbon-copying (XEP-0363)
for free, via slidge's existing `RecipientMixin` infrastructure.

### 2. The room-scoping problem: which room does a DM belong to?

This is the central design challenge. River DMs are in-room, but XMPP
1:1 chats have no room context. When the XMPP user sends a message to
`xzh7mx7w@riverjabber.localhost`, the gateway must know **which room**
to call `riverctl dm send <ROOM_ID> <RECIPIENT> <MESSAGE>` against.

Three options, in order of complexity:

**Option A: One contact per (room, MemberId) pair.** The contact's
`legacy_id` is a composite: `"<room_key>:<member_id>"` (e.g.
`"jcah8uep:xzh7mx7w"`). The JID username encodes both. This makes the
room explicit but produces ugly JIDs
(`jcah8uep:xzh7mx7w@riverjabber.localhost`). The user sees a separate
contact per room even for the same person. jabber.el and Gajim both
handle arbitrary JID usernames, but the colon may need URL-encoding or
replacement with a different separator (e.g. `-` or `.`).

**Option B: One contact per MemberId, room chosen at send time.** If a
MemberId appears in only one of our joined rooms, there's no ambiguity.
If it appears in multiple rooms, we must disambiguate — either by asking
the user (gateway command), or by using the room where we most recently
received a DM from that MemberId. This produces cleaner JIDs but has an
ambiguity problem that Option A avoids entirely.

**Option C: Room-prefixed contacts with a friendly nickname.** Same as
Option A for the `legacy_id` / JID, but set the contact's display name
to `"nickname (room_name)"` so the user sees `"alice (dev-room)"` in
their roster instead of the raw JID. This is the best UX of the three.

**Recommendation: Option C** (room-prefixed `legacy_id` + friendly
display name). It eliminates ambiguity, works with any XMPP client, and
the display name makes it human-readable. The `legacy_id` format would
be `"<room_key_prefix>:<member_id>"` where `room_key_prefix` is the
first 8 chars of the room's base58 owner key (same abbreviation used
throughout riverctl's DM commands).

### 3. Incoming DMs: polling `dm list` (no stream available)

Since `riverctl message stream` does not emit DM events, we must poll
`dm list --format json` for each room to discover incoming DMs. This is
the fundamental architectural difference from public message bridging.

**Polling design:**

- For each joined room, start a background polling task alongside the
  existing `message stream` task. The task calls
  `riverctl dm list <ROOM_ID> --format json` at a configurable interval
  (e.g. every 10-30 seconds; default TBD).
- Maintain an in-memory `_seen_dm_tokens: dict[room_key, set[purge_token]]`
  per room. On each poll, compare the returned DMs' `purge_token` values
  against the seen set. New tokens = new DMs to deliver.
- For new incoming DMs (`direction: "incoming"`), look up (or create)
  the `LegacyContact` by `"<room_prefix>:<sender_member_id>"`, set the
  display name from `counterparty_nickname`, and call
  `contact.send_text(body, legacy_msg_id=purge_token)`.
- Outgoing DMs in the poll output (`direction: "outgoing"`) are our own
  messages — handle via echo suppression (§5 below).
- `is_invitation: true` DMs are invitation cards, not text messages.
  Render them as a human-readable text message
  `"[Invitation to room <prefix>] — use 'dm accept' gateway command to
  join"` and do not deliver them as regular text. See §7 below.

**Latency:** Polling introduces a delay of up to `poll_interval` seconds
between a DM being sent and the gateway delivering it. This is
acceptable for an async chat bridge. A future riverctl improvement
(DM stream or subscription) would eliminate this; see Future Work.

**Per-pair cap and `--limit`:** The `--limit` flag (default 50) caps
messages per counterparty. We should set `--limit` high enough (e.g.
100, the per-pair cap) to see the full thread on each poll. De-dup via
`_seen_dm_tokens` prevents re-delivery.

### 4. Outgoing DMs: `LegacyContact.on_message()` → `riverctl dm send`

When the XMPP user sends a 1:1 message to a River contact's JID,
slidge's dispatcher calls `LegacyContact.on_message(message)`. We:

1. Parse the `legacy_id` to extract the room key prefix and MemberId.
2. Resolve the full room key from the prefix (we already have
   `get_real_owner_key()` for this, though it currently works with
   lowercased full keys — we may need a prefix lookup against
   `_riverctl_room_list()` results).
3. Call `riverctl dm send <ROOM_ID> <MEMBER_ID> <message_body>`.
4. The `dm send` JSON output gives us the `purge_token` — stash it in
   `_seen_dm_tokens` immediately so the polling task doesn't re-deliver
   our own message as a "new incoming DM" when it next polls.

### 5. Echo suppression for DMs

`dm send` returns the `purge_token` at send time (`dm.rs:324-332`).
This is strictly better than the public-message case (where
`riverctl message send` returns nothing). Echo suppression is simple:

- On `dm send` success, add the returned `purge_token` to
  `_seen_dm_tokens[room_key]`.
- When the polling task next runs `dm list`, our outgoing DM appears
  with `direction: "outgoing"` and the same `purge_token` — already in
  the seen set, so it's skipped.

No author-lookup, no race window, no `archive_only` workaround needed.
The `purge_token` is the stable identifier we wished `message send`
gave us for public messages.

For slidge's `id_map` / carbon-copy: we should pass
`legacy_msg_id=purge_token` to `contact.send_text()` so that slidge
populates `id_map` for the contact (enabling edits, reactions, read
markers on DMs). On the outgoing side, `on_message()` should return the
`purge_token` (extracted from `dm send` output) so the dispatcher
populates `id_map` from the XMPP side too. This is the symmetric case
that ADR-021/022 struggled with for public messages but works cleanly
here because `dm send` returns the identifier.

### 6. Re-enabling LegacyContact without reintroducing ADR-015's bug

ADR-015 blocked `LegacyRoster.by_legacy_id()` and
`jid_username_to_legacy_id()` to prevent stray Contact records from
corrupting room names. The bug was: XMPP clients send exploratory IQs
to bare room JIDs (e.g. `<room_key>@riverjabber.localhost`), slidge
routes them to the Contact handler, which lazily creates a Contact
with the room JID, and that Contact then intercepts disco#info
responses meant for the MUC.

The fix must distinguish room JIDs from contact JIDs. With Option C's
`legacy_id` format (`"<room_prefix>:<member_id>"`), contact JIDs have
a colon (or other separator) in the username, while room JIDs are bare
base58 keys. We can safely re-enable `by_legacy_id()` with a guard:

```python
async def by_legacy_id(self, legacy_id):
    # Only allow composite (room:member) IDs, not bare room keys
    if ":" not in legacy_id:
        raise XMPPError(
            condition="item-not-found",
            text="Not a valid DM contact ID.",
        )
    return await super().by_legacy_id(legacy_id)

async def jid_username_to_legacy_id(self, username):
    # Reject usernames that look like bare room keys (no separator)
    if ":" not in username:
        raise XMPPError(
            condition="item-not-found",
            text="This looks like a room JID, not a DM contact.",
        )
    return await super().jid_username_to_legacy_id(username)
```

This preserves ADR-015's protection (room JIDs never create Contacts)
while allowing DM contacts with composite IDs. The separator character
needs validation — colons are valid in XMPP node identifiers (per
RFC 6122), but we should verify client compatibility. If colons cause
issues, `.` or `-` are alternatives, though they risk collisions with
room key characters (base58 includes `-` in some encodings — need to
check; base58 alphabet is `123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijk
mnopqrstuvwxyz`, no `-`, no `.`, so both are safe separators).

### 7. Invitation DMs (`dm invite` / `dm accept`)

Invitation DMs are now bidirectional in riverctl:

**Receiving (existing):** When `dm list` returns a DM with
`is_invitation: true`, it's a room invitation embedded in a DM. We
should:

- **Not** deliver it as a regular text message to the 1:1 chat.
- Instead, deliver a human-readable notification:
  `"📩 Invitation to room <prefix> from <sender_nickname>. "
   "Reply with 'accept' to join, or ignore."`
- Implement a contact-scoped gateway command (or simple text reply
  handler) that, when the user sends `"accept"` in that 1:1 chat, calls
  `riverctl dm accept <CARRIER_ROOM> --from <SENDER> --room <TARGET>`
  and reports the result.

This mirrors the River UI's "Accept" button. The existing `CmdJoin`
gateway command could be extended, but a simpler approach is a
per-contact state flag (`_pending_invite`) that intercepts the next
message in that chat.

**Sending (new, #457):** `riverctl dm invite <CARRIER_ROOM> <RECIPIENT>
--room <TARGET_ROOM> [-m <MSG>]` sends a structured invitation DM. This
is relevant to riverjabber if we want the XMPP user to invite a DM
contact to another room. The user would need to specify:

- Which DM contact (or equivalently, which carrier room + recipient).
- Which target room to invite them to.

A gateway command (`dm invite <contact_jid> <target_room>`) or a text
reply in the 1:1 chat could trigger this. However, this adds
significant scope and is deferred to a follow-up. The initial
implementation should focus on text DMs only; invitation-DM sending
from the XMPP side can be added later once the core DM flow is stable.

Alternatively, we can defer all invitation-DM bridging (both send and
receive) to a follow-up ADR and simply render incoming invitation DMs
as text notifications without the accept capability. This reduces
scope for the initial DM implementation.

### 8. Should we use slidge's gateway commands to manage incoming DM requests?

**No, not for the initial implementation.** Here's the reasoning:

Slidge's gateway command system (`slidge/command/`) provides ad-hoc
commands (XEP-0050) and chat commands for user-facing interactions.
The existing `CmdJoin` and `CmdRooms` commands use this system for room
operations. For DMs, the question is whether we need gateway commands
for:

- **Initiating a DM:** The XMPP user opens a chat with a contact JID and
  starts typing. No command needed — `on_message()` handles it. But the
  user needs to know the contact JID, which requires knowing the
  recipient's MemberId (visible via `riverctl member list <ROOM>`). A
  gateway command like `dm <room> <member_id>` could create the contact
  and return its JID, but this is a UX convenience, not a necessity —
  incoming DMs auto-create contacts, and the user can reply directly.
  The new `identity whoami` command helps the user discover their *own*
  MemberId, but the recipient's MemberId still comes from `member list`.

- **Listing DM threads:** A `dm list` gateway command could show
  active DM threads and their contact JIDs. This is useful for
  discoverability but not required for the core DM flow.

- **Accepting invitation DMs:** As discussed in §7, a reply-based
  "accept" flow is simpler than a gateway command for this case.

**Recommendation:** Defer gateway commands for DM management to a
follow-up. The initial implementation should focus on:
1. Auto-creating contacts from incoming DMs (the polling task does
   this).
2. Delivering incoming DMs to the correct 1:1 chat.
3. Sending outgoing DMs via `on_message()`.
4. Echo suppression via `purge_token`.

A `dm-threads` gateway command (list active DM contacts with their
JIDs and room context) would be a natural follow-up for
discoverability, since the user needs to know a contact's JID to
initiate a DM from the XMPP side.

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

## Consequences

- **DMs become functional in both directions.** Incoming River DMs are
  delivered to XMPP 1:1 chats; outgoing 1:1 messages are sent as River
  DMs via `riverctl dm send`.

- **ADR-015 is partially superseded.** The blanket block on
  `LegacyContact` creation is replaced with a targeted guard that
  allows composite (room:member) IDs while still blocking bare room
  keys. Room name corruption is prevented by the separator-based guard.

- **Polling introduces latency.** Incoming DMs are delayed by up to
  `poll_interval` seconds. This is the fundamental trade-off of not
  having a DM stream. The interval should be configurable (default
  15-30s) and could be made adaptive (shorter after a DM is seen, longer
  during idle periods).

- **One subprocess per room per poll.** Each poll spawns a `riverctl dm
  list` subprocess. For N rooms, this is N subprocesses per poll cycle.
  This is acceptable for the small number of rooms a single-user
  gateway typically joins (< 10). The subprocess is short-lived (fetch
  + decrypt + exit).

- **No real-time DM delivery.** Unlike public messages (which use
  `message stream --subscribe` for real-time push), DMs are
  poll-based. The user will not see a DM until the next poll completes.
  This is the single biggest UX limitation and is noted as a candidate
  for upstream improvement.

- **Contact JIDs are composite.** Users see contacts like
  `jcah8uep:xzh7mx7w@riverjabber.localhost` with display name
  `"alice (dev-room)"`. This is functional but less elegant than a
  single global identity. It reflects River's own model (MemberIds are
  per-room), so it's architecturally honest.

- **`purge_token` is the DM message identifier.** It plays the same
  role as `message_id` for public messages: stable, unique, usable for
  de-dup and `id_map` population. The 32-char hex form is passed as
  `legacy_msg_id` (a string) to slidge.

- **`dm send` returning `purge_token` simplifies echo suppression.**
  Unlike `riverctl message send` (which returns nothing), `dm send`
  returns the identifier at send time. No race window, no author-lookup
  fallback needed for DMs.

- **Invitation DMs need special handling.** They are not text messages
  and should not be delivered as such. The initial implementation can
  render them as text notifications; the accept flow can be deferred.

## Open questions for discussion

1. **Separator character:** Colon (`:`) vs dot (`.`) vs other for the
   composite `legacy_id`. Colons are RFC 6122-valid in XMPP node
   identifiers but may confuse some clients. Need to verify jabber.el
   and Gajim handle them correctly in roster display and message
   addressing.

2. **Poll interval default:** 15s? 30s? 60s? Should it be per-room or
   global? Should we poll more frequently for rooms where we recently
   received a DM?

3. **Contact lifecycle:** When should DM contacts be removed from the
   roster? When we leave the room? When the DM thread is purged? Or
   should they persist indefinitely?

4. **Room key prefix resolution:** `get_real_owner_key()` currently
   resolves lowercased full keys. For composite IDs with 8-char
   prefixes, we need a prefix-to-full-key lookup. This can be a dict
   populated during `RiverBookmarks.fill()` (we already have the full
   room list).

5. **MAM archiving for 1:1 chats:** slidge archives 1:1 messages in
   its MAM store when `legacy_msg_id` is passed. Do we need to backfill
   DM history on first contact creation (similar to
   `--initial-messages` for rooms)? `dm list --limit 100` gives us the
   full per-pair thread, which we could deliver as backfill on first
   encounter.

6. **Multi-room DM contacts:** If the same person is in 3 rooms with
   us and sends DMs in 2 of them, we get 2 separate contacts (Option C).
   Is this acceptable, or should we attempt to merge them? Merging
   requires a cross-room identity, which River doesn't provide
   (MemberIds are per-room, derived from per-room signing keys).

7. **Should we support initiating DMs from the XMPP side without a
   prior incoming DM?** The user would need to know the recipient's
   MemberId and room. A gateway command (`dm new <room> <member_id>`)
   could create the contact and open the chat. This is useful but
   adds scope.

## Future work

- **Upstream: DM stream in riverctl.** If riverctl adds a `dm stream`
  subcommand (or extends `message stream` to emit DM events), we could
  switch from polling to real-time subscription, eliminating the
  latency. The River UI gets real-time DMs via the subscription
  mechanism; riverctl just doesn't expose it for DMs yet. This would
  be the highest-impact upstream contribution for DM bridging.

- **Upstream: per-reactor identity for DMs.** If riverctl's DM output
  ever includes sender/recipient metadata beyond what `dm list` currently
  shows, we could enrich the contact display.

- **Invitation DM accept flow.** §7 outlines the design; implementation
  deferred until core DM bridging is stable.

- **Invitation DM send flow.** `dm invite` (#457) now makes it possible
  to send structured invitation DMs from riverctl. Bridging this to XMPP
  (so the user can invite a DM contact to another room from their XMPP
  client) is a natural follow-up. Deferred until the core DM flow and
  the invitation-DM accept flow are both stable.

- **DM purge bridging.** §10 outlines the semantic mismatch; deferred.

- **Gateway commands for DM management.** §8 outlines the candidates;
  deferred until the core flow is validated.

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
- `dm list --format json` output shape —
  `~/.local/gits/river/cli/src/commands/dm.rs:759-787` (JSON branch)
- `dm send` / `dm invite` JSON output (returns `purge_token`) —
  `~/.local/gits/river/cli/src/commands/dm.rs:411-419`
- `deliver_dm` shared delivery core (text + invite DMs) —
  `~/.local/gits/river/cli/src/commands/dm.rs:241-423`
- `format_dm_body_for_cli` (invite DM body rendering) —
  `~/.local/gits/river/cli/src/commands/dm.rs:1392-1408`
- slidge `LegacyContact` (1:1 chat model, friend request lifecycle) —
  `slidge/contact/contact.py`
- slidge `LegacyRoster` (contact lookup, `by_legacy_id`, `fill`) —
  `slidge/contact/roster.py`
- slidge `RecipientMixin` (`on_message`, `on_react`, `on_displayed`) —
  `slidge/core/mixins/recipient.py`
- slidge `MessageTextMixin` (`send_text`, `correct`, `react`,
  `archive_only`) — `slidge/core/mixins/message_text.py`
- slidge command system (gateway commands, ad-hoc, chat commands) —
  `slidge/command/base.py`, `slidge/command/categories.py`
- Partially supersedes [ADR-015](015-block-1-to-1-contact-creation-to-prevent-room-name-corruption.md)
  (blanket Contact block → targeted composite-ID guard)
- Depends on [ADR-021](021-message-identity-via-river-message-id.md)
  pattern (`legacy_msg_id` → `id_map` → de-dup + MAM), adapted for
  `purge_token` instead of `message_id`
- Related: [ADR-022](022-replay-dedup-and-echo-suppression-via-id-map-and-author-lookup.md)
  (echo suppression pattern; `self_member_id` from `room list --format json`
  is the same value `identity whoami` now reports explicitly)
