"""Entry point for river-xmpp-gateway.

Parses configuration and starts the gateway daemon.

Usage:
    python3 -m river_xmpp_gateway.main [--config PATH]
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .config import DEFAULT_CONFIG_FILE, Config

logger = logging.getLogger("river-xmpp-gateway")


def setup_logging(level: str) -> None:
    """Configure logging to stdout for journald consumption.

    Args:
        level: Log level name (DEBUG, INFO, WARNING, ERROR).
    """
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
        stream=sys.stdout,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments.

    Args:
        argv: Argument list (defaults to sys.argv[1:]).

    Returns:
        Parsed arguments namespace.
    """
    parser = argparse.ArgumentParser(
        prog="river-xmpp-gateway",
        description="Bridge River chat rooms (Freenet) to XMPP MUCs.",
    )
    parser.add_argument(
        "--config",
        "-c",
        type=Path,
        default=DEFAULT_CONFIG_FILE,
        help="Path to config.toml (default: %(default)s)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run the gateway.

    Args:
        argv: Command-line arguments (for testing).

    Returns:
        Exit code (0 for success).
    """
    args = parse_args(argv)

    try:
        config = Config.from_file(args.config)
    except FileNotFoundError:
        logger.error("Config file not found: %s", args.config)
        return 1
    except (ValueError, OSError) as exc:
        logger.error("Failed to load config: %s", exc)
        return 1

    setup_logging(config.log_level)

    logger.info("river-xmpp-gateway %s starting", sys.modules[__package__].__version__)  # type: ignore[attr-defined]
    logger.info("Config loaded from: %s", args.config)
    logger.info("  component_domain:    %s", config.component_domain)
    logger.info("  prosody_host:        %s", config.prosody_host)
    logger.info("  prosody_port:        %d", config.prosody_port)
    logger.info("  rooms_poll_interval: %ds", config.rooms_poll_interval_secs)
    logger.info("  presence_window:     %ds", config.presence_window_secs)
    logger.info("  river_config_dir:    %s", config.river_config_dir or "(default)")

    logger.info("Gateway started successfully (skeleton — no XMPP or River connections yet)")
    logger.info("Shutting down.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
