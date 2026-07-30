"""Shared configuration constants for the riverjabber gateway."""

import os

# Directory where riverctl stores its state (rooms.json, keys, etc.).
# Also where slidge's SQLite database lives under the slidge/ subdir.
CONFIG_DIR = os.path.expanduser("~/.local/share/riverjabber")

# Path to the riverctl binary.  Override via RIVERCTL_PATH env var for
# testing or non-standard install locations.
RIVERCTL_PATH = os.environ.get(
    "RIVERCTL_PATH", os.path.expanduser("~/.cargo/bin/riverctl")
)

# Number of recent messages to pull when starting a stream for a room
# (riverctl --initial-messages).  River will return at most this many,
# or fewer if the room's own replay limit is lower.  Default 2000
# matches the current Freenet main room's configured limit.
#
# Override via RIVERJABBER_INITIAL_MESSAGES env var (must be a
# non-negative integer).
_initial_messages_raw = os.environ.get("RIVERJABBER_INITIAL_MESSAGES", "2000")
try:
    INITIAL_MESSAGES = int(_initial_messages_raw)
except ValueError:
    raise ValueError(
        f"RIVERJABBER_INITIAL_MESSAGES must be a non-negative integer, "
        f"got: {_initial_messages_raw!r}"
    )
if INITIAL_MESSAGES < 0:
    raise ValueError(
        f"RIVERJABBER_INITIAL_MESSAGES must be non-negative, "
        f"got: {INITIAL_MESSAGES}"
    )
