# Design

What riverjabber is meant to be, and why. The tests show what is built.
Facts come from live tests or upstream source, unless marked otherwise.

## Goals

- Use River rooms from any XMPP client as naturally as slidgnal and matridge do
  for Signal and Matrix. jabber.el is the client that matters most.
- Never duplicate, lose, misdate or reorder a message. The user's local chat
  history is precious.
- Support private rooms as well as public ones.
- Stay spartan and manageable.

## How it works

```
River (Freenet node) <-> riverctl <-> riverjabber (Slidge) <-> Prosody <-> client
```

riverjabber runs one long `riverctl message stream` per room to receive, and one
short command per action. The streams start with the gateway, so the archive fills
even while no client is connected.
Everything is stored under `~/.local/share/riverjabber/`: a `riverctl` folder for
each XMPP account, and Slidge's database in `slidge/`.

## Decisions

### Foundations

- **Official releases of riverctl and Slidge (0.6.0 or later) only.**
- **One person, one machine, loopback only.**
- **Each XMPP account is a separate River identity**, with the account name as its
  nickname. `riverctl` keeps one identity per room in each data folder, so
  riverjabber gives every account its own folder.
- **Using a new invitation for each account is the user's job.** An invitation
  holds the new member's key, so accounts that share one become the same person
  (tested). The gateway does not check.
- **Using each River identity in one place is the user's job too**: the web UI or one
  XMPP client. Another device gets its own identity.
- **Separate identities are not anonymity.** They share one Freenet node.
  Accepted: the user has qubes.
- **A separate process, not a Prosody module**, so each restarts on its own.
- **Slidge does the XMPP work.** Doing it ourselves needed far more code.
- **Get a room's real key from `riverctl room list`.** River keys are
  case-sensitive, but XMPP addresses are lowercased.

### Messages

- **River's message id is the id everywhere.** Edits, reactions, replies and
  deletions must all name the right message.
- **Sending holds a lock for that room.** The stream reader waits until
  `message send` has returned its id. River's echo can arrive before or after
  that (tested). A known id is our echo, so skip it.
- **One lock per room, with a timeout**, so a stuck send cannot block a room
  forever. If a send fails but the message landed anyway, it shows up later as
  the user's.
- **The lock also keeps messages in the order they were typed.** Without it,
  six quick messages arrived shuffled (tested).
- **An unknown message from our own key came from another client.** Show it, as
  the user.
- **Use River's timestamps**, except those in the future: an author can claim any
  time (tested).
- **Clients catch up by arrival, not by time.** River can deliver an old message
  late (tested). Slidge would skip it if the client already had a newer one, so we
  read its archive in another order.
- **A stream can miss a message while it starts**, and show it minutes later (read
  in the source). So look once with `message list`, a few seconds after the start.
- **Undo an edit that failed** by sending the old text again, because jabber.el
  does not. Check in River after each edit: riverctl also reports success for a
  message River does not have (tested).
- **Replay only what the client is missing.** A River room keeps its newest 100
  messages unless its owner sets another limit, so a long outage can lose some.
  Accepted.
- **Slidge's archive has no time limit.** Slidge's default is 7 days (source).
- **A deletion only hides the message.** The local databases keep the text.
- **Switching from the July version must not duplicate history.** Contacts change
  the sender id that jabber.el compares, so replayed old messages could be stored
  again (not seen). Remove the old River chats from a copy of
  `jabber.db` first; replay is then safe. If the user
  keeps them, start without replay. Steps: close Emacs, back up, list the exact
  chats, get approval, delete with `jabber-db-delete-peer-messages`, check that
  every other message is unchanged, then swap the copy in and keep the backup.
- **A stream that stops must not lose or repeat messages.** Kill the old
  `riverctl` before starting another, replay by id, and skip a line that keeps
  failing. Log the exit status and stderr; status 75 means River moved the room
  and we should reconnect.
- **Pass `--` before message text**, so a leading dash is not read as an option.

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
  event's `author` is the message's author, not the person reacting.
- **To change reactions, compare with River's current set** and send only the
  difference.
- **Reactions older than the stream** get their names from one `message list`
  at its start.
- **Compare emojis without the invisible variation selector.** Slidge removes it
  from ❤️ and River's picker keeps it.

### Direct messages

- **Short exchanges use in-room DMs**, shown as one-to-one chats. **Longer talks
  use a private room for two.**
- **Ask River for new DMs every 10 seconds in each room**; riverctl cannot announce
  them. Ask less often if busy rooms are slow.
- **The first check shows every DM to the user that River still has**, with its
  original time. Remember each `purge_token`, the DM's id, so none appears twice.
- **A reply starts with the original as quoted text** (`> like this`), because
  riverctl cannot link DMs.
- **Never purge a DM by ourselves.**
- **Accepted limits:** no edits, reactions or deletions. River refuses people who
  left or have no post-quantum key. It keeps the newest 100 each way per pair, and
  300 per room by default.

### Commands

- **Names follow riverctl, with dashes for spaces**: `room-list`, `room-create`,
  `invite-accept`, `dm-invite`. Slidge reads only the first word as the command.
- **`room-create-private` makes no room.** It points to the web app, and says why.
  Everything after `room-create` is the room's name.
- **If a step fails, show the exact riverctl command** to run by hand, including
  the account's folder.

### Testing

- **The tests are the feature list.** Each expected behaviour has one, named in
  plain words and written before the code. Until it works it is marked as expected
  to fail (`xfail`, strict).
- **Two layers.** Quick automated tests start the real gateway between a fake
  `riverctl` and a stand-in XMPP server, so they outlive a Slidge upgrade. The lab
  runs the real chain: a private Prosody, a separate jabber.el and the gateway,
  with throwaway River identities. It never touches the user's accounts or history.
- **The fake is not evidence.** How River behaves is checked on the
  real chain.
- **Large tests use a local-only Freenet node**, small ones the real network.
- **Check replies in rooms and DMs on the real chain**, from jabber.el and
  Profanity.
- **The lab's setup script lives in the repository**; its keys and data do not.

### Rooms

- **Own private rooms in River's web app, not in riverjabber.** Only that changes
  the room's secret after a ban. After a riverctl ban, the person could still
  read new messages (tested).
- **Our history keeps a banned person's messages.** River deletes them.
- **Closing a chat never leaves the River room**; only `leave-group` does.
- **Everyone has their real role.** River's owner is the owner; everyone else is an
  ordinary participant who can write.
- **Hide the notice that a room exposes your address** (status code 100). Slidge
  sends it because members have contact addresses, but River never shows yours.
- **Keep River's "joined the room" messages** beside the client's own notices,
  which are not stored.
- **Room lists give a clickable `xmpp:` link.**
- **Replies use the XMPP standard, XEP-0461**, in both directions, through
  Slidge and `riverctl message reply`.

## Wanted later

Deputies and bans, mentions, and avatars through the XMPP standard. River has no
profile pictures, attachments or typing notices yet.
