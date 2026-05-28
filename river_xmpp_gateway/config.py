"""Configuration management for river-xmpp-gateway.

Reads a TOML configuration file and returns a typed config object.
"""

from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_CONFIG_DIR = Path.home() / ".config" / "river-xmpp-gateway"
DEFAULT_CONFIG_FILE = DEFAULT_CONFIG_DIR / "config.toml"


@dataclass
class Config:
    """Gateway configuration, read from a TOML file."""

    component_domain: str = "riverjabber.localhost"
    component_secret: str = ""
    prosody_host: str = "127.0.0.1"
    prosody_port: int = 15347
    rooms_poll_interval_secs: int = 5
    presence_window_secs: int = 3600
    riverctl_path: str = "riverctl"
    rooms_json_path: str | None = None
    local_user_jid: str = "user@localhost"
    log_level: str = "INFO"

    @property
    def resolved_rooms_json_path(self) -> Path:
        """Return the resolved path to rooms.json.

        If rooms_json_path is set explicitly, use that.  Otherwise,
        resolve from $XDG_DATA_HOME/river/rooms.json, falling back to
        ~/.local/share/river/rooms.json.
        """
        if self.rooms_json_path:
            return Path(self.rooms_json_path).expanduser()

        xdg_data = os.environ.get("XDG_DATA_HOME")
        if xdg_data:
            return Path(xdg_data) / "river" / "rooms.json"

        return Path.home() / ".local" / "share" / "river" / "rooms.json"

    @classmethod
    def from_file(cls, path: Path | str) -> Config:
        """Load configuration from a TOML file.

        Args:
            path: Path to the config.toml file.

        Returns:
            A Config instance populated from the file.

        Raises:
            FileNotFoundError: If the config file does not exist.
            ValueError: If the config file contains invalid TOML.
        """
        path = Path(path)

        if not path.exists():
            raise FileNotFoundError(f"Config file not found: {path}")

        with open(path, "rb") as f:
            raw: dict[str, Any] = tomllib.load(f)

        # Only pass keys that match our dataclass fields.
        field_names = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        filtered = {k: v for k, v in raw.items() if k in field_names}

        return cls(**filtered)

    @classmethod
    def from_default_path(cls) -> Config:
        """Load configuration from the default config file location.

        Returns:
            A Config instance. If the default file does not exist,
            prints a warning and returns a Config with defaults.
        """
        if DEFAULT_CONFIG_FILE.exists():
            return cls.from_file(DEFAULT_CONFIG_FILE)

        print(
            f"Warning: No config file found at {DEFAULT_CONFIG_FILE}. "
            f"Using default settings.",
            file=sys.stderr,
        )
        return cls()
