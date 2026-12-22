"""Settings shared by the gateway's modules."""

import os

# Every XMPP account has a folder in here, with its River identities and rooms.
DATA_DIR = os.path.expanduser("~/.local/share/riverjabber")

RIVERCTL_PATH = os.environ.get(
    "RIVERCTL_PATH", os.path.expanduser("~/.cargo/bin/riverctl"))

# How far back to look for missed messages. Rooms usually keep only 100.
INITIAL_MESSAGES = 2000

# Seconds after a stream starts before looking for messages it missed.
CATCH_UP_DELAY = 3

# How long, in seconds, a stuck send may hold up its room.
SEND_TIMEOUT = 15

# Seconds before a stream that stopped starts again.
RECONNECT_DELAY = 3
