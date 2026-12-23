# Design

What riverjabber is meant to be, and why. The tests show what is built.
Facts are tested or from source, unless marked.

## Goals

- Use River rooms from any XMPP client as naturally as slidgnal and matridge do
  for Signal and Matrix. jabber.el is the client that matters most.
- Never duplicate, lose, misdate or reorder a message. The user's local chat
  history is precious.
- Support private and public rooms.
- Stay spartan and manageable.

## How it works

```
River (Freenet node) <-> riverctl <-> riverjabber (Slidge) <-> Prosody <-> client
```

riverjabber runs one long `riverctl message stream` per room to receive, and one
short command per action. The streams start with the gateway, so the archive fills.
`~/.local/share/riverjabber/` holds a `riverctl` folder for each XMPP account, and
Slidge's database in `slidge/`.

## Decisions

### Foundations

- **Official releases of riverctl and Slidge (0.6.0 or later) only.**
- **One person, one machine, loopback only.**
- **Each XMPP account is a separate River identity**, with the account name as its
  nickname. `riverctl` keeps one identity per room in each data folder, so every
  account has its own folder.
- **Using a new invitation for each account is the user's job.** An invitation
  holds the new member's key, so accounts that share one become the same person
  (tested). The gateway does not check.
- **Using each River identity in one place is the user's job too**: the web UI or one
  XMPP client. Another device gets its own identity.
- **Separate identities are not anonymity.** They share one Freenet node.
  Accepted.
- **A separate process, not a Prosody module**, so each restarts on its own.
- **Slidge does the XMPP work.** Our own needed more code.
- **Get a room's real key from `riverctl room list`.** River keys are
  case-sensitive, but XMPP addresses are lowercased.

### Messages

- **River's message id is the id everywhere.** Edits, reactions, replies and
  deletions must all name the right message.
- **Sending holds a lock for that room.** The stream reader waits until
  `message send` has returned its id. River's echo can arrive before or after
  that (tested). A known id is our echo, so skip it.
- **One lock per room, with a timeout**, so a stuck send cannot block it forever.
  It also keeps messages in typed order.
- **An unknown message from our own key came from another client.** Show it, as
  the user.
- **Use River's timestamps**, except those in the future: an author can claim any
  time (tested).
- **Clients catch up by arrival, not by time.** River can deliver an old message
  late (tested). Slidge would skip it if the client had a newer one, so we read
  its archive in another order.
- **A stream can miss changes or go silent**, when it starts (source) or when
  several people write at once (tested). So look again 2 seconds after the start
  or last activity, and every 10 seconds in silence.
  Accepted: quick edits can briefly swap.
- **Show `<encrypted>` until the key to a message arrives.**
- **After each message, edit and deletion, check River**, and show an error if it
  failed. riverctl reports success even if River dropped it (tested). Never
  send it again: it could appear twice.
- **Undo an edit that failed** by sending the old text: jabber.el does not.
- **Replay only what the client is missing.** A River room keeps 100 messages by
  default, so a long outage can lose some. Accepted.
- **Slidge's archive has no time limit.**
- **A deletion only hides the message**, and all its edits, or Gajim keeps showing
  it. The local databases keep the text.
- **A message missing from River's list is deleted only if** the list has an older
  one by its author and a newer one by anyone, and the room's settings are unchanged
  since. Age, bans and limits take the oldest first; the list can be out of date
  (source). Accepted: some missed deletions stay unnoticed.
- **Switching from the July version must not duplicate history.** Sender ids
  changed, so replay could store old messages again (not seen). First remove the old
  River chats from a copy of `jabber.db`; if the user keeps them, start without
  replay. Steps: close Emacs, back up, list the exact chats, get approval, delete
  with `jabber-db-delete-peer-messages`, check that every other message is
  unchanged, then swap the copy in and keep the backup.
- **A stream that stops must not lose or repeat messages.** Kill the old
  `riverctl` before starting another, replay by id, and skip a line that keeps
  failing.
- **Pass `--` before message text**, which can start with a dash.

### People

- **A person is their full verifying key**, never a nickname. One person in two
  rooms normally has two keys and appears as two people. Never link them.
- **Names are always `nickname.XXXXXXXX`**, with River's member id, the user's own
  included, because nicknames get reused. The id is only 40 bits and can be forged,
  so code compares full keys.
- **A person's address is `xxxxxxxx.fullkey`**, in lowercase; a room's is its key
  alone. An owner's key is also the room's (tested), so people need a marker.
- **Every member is an XMPP contact but is never added to the roster**
  (`is_friend` stays off).
- **Room addresses must never become contacts**, which once broke room names.
  Accept only known River members.
- **The list of people follows River's**, which drops most members once none of
  the room's newest messages are theirs. They return when they write.

### Reactions

- **Send one update per person, holding all their emojis.** Use `reactors`; the
  event's `author` wrote the message.
- **Compare River with Slidge's archive**, and send only changes.
- **Take them from `message list`**, 2 seconds later: the stream can repeat old
  ones.
- **Undo refused ones, and move them to new nicknames**, for jabber.el.
- **Compare emojis without the invisible variation selector, but send it.** Only
  Slidge removes it.

### Direct messages

- **Short exchanges use in-room DMs**, shown as one-to-one chats. **Longer talks
  use a private room for two.**
- **Ask River for new DMs every 10 seconds in each room**; riverctl cannot announce
  them.
- **The first check shows every DM to the user that River still has**, with its
  original time. Remember each `purge_token`, the DM's id, so none appears twice.
- **A reply starts with the original as quoted text** (`> like this`), because
  riverctl cannot link DMs.
- **Never purge a DM by ourselves.**
- **Accepted limits:** no edits, reactions or deletions. River refuses people who
  left or have no post-quantum key. It keeps the newest 100 each way per pair, and
  300 per room by default.

### Commands

- **Names follow riverctl, with dashes for spaces**, such as `room-list`. Slidge
  reads only the first word.
- **`room-create-private` makes no room.** It points to the web app, and says why.
- **`invite-create` makes an invitation for one person.**
- **If a step fails, show the exact riverctl command**, with the account's folder.

### Testing

- **The tests are the feature list.** Each expected behaviour has one, named in
  plain words and written before the code. Until it works it is marked `xfail`.
- **Two layers.** Quick tests start the real gateway between a fake `riverctl` and
  stand-in XMPP server, so they outlive a Slidge upgrade. The lab runs the real
  chain: a private Prosody, gateway and clients, with throwaway River
  identities. It never touches the user's accounts or history. Its data is never
  committed.
- **The lab uses jabber.el, Gajim and Profanity**, because clients differ.
- **The fake is not evidence.** River's behaviour is checked on the real chain.
- **Large tests use a local-only Freenet node**, small ones the real network.

### Rooms

- **Own private rooms in River's web app.** There, a ban changes the secret, even
  with it closed; in riverctl's rooms, a banned person still reads new messages
  (tested).
- **If the user is banned, say so once and stop listening.** Accepted: no notice
  if only their inviter was banned, while the gateway was off.
- **Our history keeps a banned person's messages.** River deletes them.
- **Closing a chat never leaves the River room**; only `leave-group` does.
- **Everyone has their real role.** River's owner is the owner; others are ordinary
  participants who can write.
- **Hide the notice that a room exposes your address** (status code 100). River
  never shows it.
- **Keep River's "joined the room" messages** beside the client's own notices,
  which are not stored.
- **Replies use the XMPP standard, XEP-0461**, in both directions, through
  Slidge and `riverctl message reply`. If River lost the original, send the
  quote as text, unless it was deleted.

## Wanted later

Joining public rooms by proof of work, and opening or closing your own to it
(riverctl can, source); bans as the owner's deputy (riverctl can, tested); mentions;
XMPP avatars. River has no profile pictures, attachments or typing notices yet.
