"""Settings shared by the gateway's modules.

Not named config: Slidge would read such a module as its own options.
"""

import os

# Every XMPP account has a folder in here, with its River identities and rooms.
DATA_DIR = os.path.expanduser("~/.local/share/riverjabber")

RIVERCTL_PATH = os.environ.get(
    "RIVERCTL_PATH", os.path.expanduser("~/.cargo/bin/riverctl"))

# How far back to look for missed messages. Rooms usually keep only 100.
INITIAL_MESSAGES = 2000

# How many direct messages to look for, per person. River keeps 100 each way.
DIRECT_MESSAGES = 200

# Seconds without activity in a room before looking for changes its stream missed.
QUIET_DELAY = 2

# Seconds between looks while its stream says nothing at all.
LOOK_INTERVAL = 10

# How long, in seconds, a stuck send may hold up its room.
SEND_TIMEOUT = 15

# How long, in seconds, to look for a sent message in River.
CHECK_TIMEOUT = 5

# Seconds before a stream that stopped starts again.
RECONNECT_DELAY = 3

# How many characters of a message a reply quotes, as in riverctl.
QUOTE_LENGTH = 50
