# DispVM testing workflow

This guide describes how to test riverjabber changes on a QubesOS
disposable VM (dispVM) before merging to master.

## Prerequisites

The following system packages must be installed in the **templateVM**
(not the dispVM — dispVMs use user-sysmaint split and cannot run
`sudo` in the regular user shell):

- `prosody` (from `trixie-backports`)
- `python3-venv`
- `rustup`

## Steps

### 1. Create a git bundle and copy to dispVM

From the dev qube (where the riverjabber repo lives):

```sh
cd ~/.local/gits/riverjabber
git bundle create /tmp/riverjabber.bundle --branches
qvm-copy /tmp/riverjabber.bundle
```

Select your Debian 13 (trixie) dispVM as the target.

> **Why git bundle, not `qvm-copy` of the directory:** `qvm-copy`
> refuses to copy `.venv/` because it contains symlinks
> (`qubes-fs-tree-check: Refusing to copy unsafe symbolic link`).
> The git bundle avoids this and gives a clean checkout.

### 2. Clone the bundle in the dispVM

```sh
git clone ~/QubesIncoming/<source-qube>/riverjabber.bundle riverjabber
cd riverjabber
git checkout hermes/<branch-name>
```

Tab completion may offer `origin/hermes/<branch-name>` — either works,
but `git checkout hermes/<branch-name>` (without `origin/`) creates a
local branch and is cleaner.

### 3. Run the setup script

```sh
sh scripts/dispvm-setup.sh
```

This automates:

- Freenet daemon install (`curl | sh` from freenet.org, auto-answers
  the service prompt with `y`)
- riverctl install (`rustup default stable` → `cargo install riverctl`)
- Directory creation
- Prosody config + service deployment + start
- XMPP user registration (default: `myuser@localhost` / `password`)
- Python venv + `pip install -e .` (pulls slidge + slixmpp + deps)
- riverjabber service deployment + start

To customize the XMPP credentials:

```sh
XMPP_USER=myuser XMPP_PASS=mypassword sh scripts/dispvm-setup.sh
```

The script is idempotent — re-running it skips already-installed
components (freenet, riverctl) and redeploys configs/services.

### 4. Connect your XMPP client

1. Open your XMPP client, connect to `127.0.0.1:5222`
2. Log in as `myuser@localhost` (or whatever you set)
3. Start a chat with `riverjabber.localhost`
4. Register with the gateway (one click, no credentials)
5. Send `join <invite-code>` to join a River room
6. Click the `xmpp:` link to open the room

### 5. Smoke-test checklist

| Test | What it validates |
|------|-------------------|
| Send message → appears in River | `on_message` / `message.body` |
| Receive message from River → appears in XMPP | Stream listener + `get_participant(store=False)` |
| Participant nicknames correct | Direct `part.nickname =` assignment |
| Echo suppression (your own msg doesn't bounce back) | Content-hash stash in `on_message` |
| Leave a room via `leave-group` command | `MUC.on_leave()` + stream task cancellation |
| `rooms` command lists joined rooms | `_riverctl_room_list()` parser |

### 6. Watch logs

```sh
# Gateway logs (most important):
journalctl --user -u riverjabber.service -f

# Prosody logs:
journalctl --user -u prosody.service -f
```

### 7. After successful test

Shut down the dispVM. Merge the branch to master. On the production
qube:

```sh
cd ~/.local/gits/riverjabber
git pull origin master
# If pyproject.toml dependencies changed:
~/.local/share/riverjabber/venv/bin/pip install -e .
# Restart the gateway:
systemctl --user restart riverjabber.service
```

For code-only changes (no dependency changes), `git pull` + restart
is enough — no `pip install` needed (editable mode reads from the
source tree live).
