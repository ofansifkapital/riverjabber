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
