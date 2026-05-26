"""Entry point for river-xmpp-gateway.

Parses configuration and starts the gateway daemon.

Usage:
    python3 -m river_xmpp_gateway.main [--config PATH]
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
from pathlib import Path

from .config import DEFAULT_CONFIG_FILE, Config
from .rooms import RoomManager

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


async def _run_gateway(config: Config) -> None:
    """Run the gateway's async event loop.

    Args:
        config: Parsed configuration.
    """
    manager = RoomManager(
        rooms_json_path=config.resolved_rooms_json_path,
        riverctl_path=config.riverctl_path,
    )

    loop = asyncio.get_running_loop()
    shutdown_event = asyncio.Event()

    def _sig_handler() -> None:
        logger.info("Received signal, shutting down...")
        shutdown_event.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, _sig_handler)

    poll_task = asyncio.create_task(manager.run(config.rooms_poll_interval_secs))

    await shutdown_event.wait()
    poll_task.cancel()
    try:
        await poll_task
    except asyncio.CancelledError:
        pass

    await manager.shutdown()
    logger.info("Gateway shut down.")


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

    logger.info(
        "river-xmpp-gateway %s starting",
        sys.modules[__package__].__version__,  # type: ignore[attr-defined]
    )
    logger.info("Config loaded from: %s", args.config)
    logger.info("  component_domain:    %s", config.component_domain)
    logger.info("  prosody_host:        %s", config.prosody_host)
    logger.info("  prosody_port:        %d", config.prosody_port)
    logger.info("  rooms_poll_interval: %ds", config.rooms_poll_interval_secs)
    logger.info("  presence_window:     %ds", config.presence_window_secs)
    logger.info("  rooms_json_path:     %s", config.resolved_rooms_json_path)
    logger.info("  riverctl_path:       %s", config.riverctl_path)

    try:
        asyncio.run(_run_gateway(config))
    except KeyboardInterrupt:
        pass

    return 0


if __name__ == "__main__":
    sys.exit(main())
