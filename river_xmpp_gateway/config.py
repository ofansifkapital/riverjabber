"""Configuration management for river-xmpp-gateway.

Reads a TOML configuration file and returns a typed config object.
"""

from __future__ import annotations

import sys
import tomllib
from dataclasses import dataclass, field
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
    prosody_port: int = 5347
    rooms_poll_interval_secs: int = 30
    presence_window_secs: int = 3600
    river_config_dir: str | None = None
    log_level: str = "INFO"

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
