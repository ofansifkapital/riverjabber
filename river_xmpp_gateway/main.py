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
from typing import Any

from .config import DEFAULT_CONFIG_FILE, Config
from .jid import river_id_to_jid, room_name_to_muc_jid
from .rooms import RoomManager
from .xmpp import GatewayComponent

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


async def _handle_river_message(
    xmpp: GatewayComponent,
    room_id_to_name: dict[str, str],
    msg: Any,
    joined_users: set[str],
) -> None:
    """Handle a parsed RiverMessage from a riverctl stream.

    Maps the River author to a JID, the room name to a MUC JID, and
    delivers the message as an XMPP groupchat stanza.

    Args:
        xmpp: The connected GatewayComponent instance.
        room_id_to_name: Mapping from River room ID → human-readable name.
        msg: A RiverMessage object parsed from riverctl stdout.
    """
    try:
        text = msg.content
        author = msg.author
        nickname = msg.nickname or "unknown"
        room_id = msg.room_id

        if not text or not author:
            logger.debug("Skipping message with missing content or author")
            return

        # The room_id is the base58 room owner key, matching rooms.json keys.
        room_name = room_id_to_name.get(room_id, room_id[:12])

        from_jid = river_id_to_jid(nickname, author)
        muc_jid = room_name_to_muc_jid(room_name)

        # Join the River user to the MUC if not already present.
        join_key = f"{muc_jid}:{from_jid}"
        if join_key not in joined_users:
            try:
                await xmpp.join_user_to_room(muc_jid, from_jid, nickname or "unknown")
                joined_users.add(join_key)
            except Exception:
                logger.warning(
                    "Failed to join user %s to MUC %s, sending message anyway",
                    from_jid,
                    muc_jid,
                )

        logger.debug(
            "River→XMPP: %s says '%s' in %s",
            from_jid,
            text[:80],
            muc_jid,
        )
        await xmpp.send_room_message(muc_jid, from_jid, text)
    except Exception:
        logger.exception("Failed to handle River message")


async def _send_to_river(
    riverctl_path: str,
    room_id: str,
    room_name: str,
    text: str,
) -> None:
    """Send an XMPP-originated message to a River room via riverctl.

    Args:
        riverctl_path: Path to the riverctl executable.
        room_id: The River room ID (base58 owner key).
        room_name: Human-readable room name for logging.
        text: The message text to send.
    """
    cmd = [riverctl_path, "message", "send", room_id, text]
    logger.debug("XMPP→River: spawning %s", " ".join(cmd[:4]))

    try:
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()

        if process.returncode != 0:
            stderr_text = stderr.decode("utf-8", errors="replace").strip()
            logger.warning(
                "riverctl message send failed for room %s (exit %d): %s",
                room_name,
                process.returncode,
                stderr_text[:200],
            )
        else:
            logger.info("XMPP→River: sent message to %s", room_name)
    except OSError as exc:
        logger.error("Failed to spawn riverctl message send: %s", exc)


async def _run_gateway(config: Config) -> None:
    """Run the gateway's async event loop.

    Args:
        config: Parsed configuration.
    """
    # --- XMPP Component ---
    xmpp = GatewayComponent(config)
    xmpp.connect()

    # Wait for the XMPP session to be established before proceeding.
    session_ready = asyncio.Event()

    def _on_session_start(_event: Any) -> None:
        logger.info("XMPP component session established")
        session_ready.set()

    xmpp.add_event_handler("session_start", _on_session_start)
    await session_ready.wait()

    # --- Room Manager ---
    # Keep track of room mappings for outbound routing and message handling.
    room_map: dict[str, str] = {}       # muc_jid → room_id
    room_name_map: dict[str, str] = {}  # room_id → room_name

    # Track which users are already joined to each MUC to avoid redundant joins.
    joined_users: set[str] = set()

    async def _on_room_message(room_id: str, msg: Any) -> None:
        await _handle_river_message(xmpp, room_name_map, msg, joined_users)

    async def _on_room_added(room_id: str, room_name: str) -> None:
        muc_jid = room_name_to_muc_jid(room_name)
        room_map[muc_jid] = room_id
        room_name_map[room_id] = room_name
        xmpp.set_room_mapping(muc_jid, room_id)
        logger.info(
            "Mapped room '%s' → MUC %s (River ID: %s)",
            room_name,
            muc_jid,
            room_id[:12],
        )
        # Join the component to the MUC so it receives groupchat messages.
        await xmpp.join_component_to_room(muc_jid)

    async def _on_room_removed(room_id: str) -> None:
        # Find and clean up the MUC mapping
        muc_jid_to_remove = None
        for mj, rid in list(room_map.items()):
            if rid == room_id:
                muc_jid_to_remove = mj
                break
        if muc_jid_to_remove:
            room_map.pop(muc_jid_to_remove, None)
            xmpp.remove_room_mapping(muc_jid_to_remove)
            await xmpp.leave_component_from_room(muc_jid_to_remove)
        room_name_map.pop(room_id, None)

    manager = RoomManager(
        rooms_json_path=config.resolved_rooms_json_path,
        riverctl_path=config.riverctl_path,
    )
    manager.set_message_callback(_on_room_message)
    manager.set_room_added_callback(_on_room_added)
    manager.set_room_removed_callback(_on_room_removed)

    # --- Outbound callback: XMPP → River ---
    def _on_outbound(room_id: str, text: str) -> None:
        room_name = room_name_map.get(room_id, room_id[:12])
        # Mark this text to suppress echo when it comes back via the stream.
        xmpp._recently_sent.add(text)
        asyncio.create_task(
            _send_to_river(config.riverctl_path, room_id, room_name, text)
        )

    xmpp.set_outbound_callback(_on_outbound)

    # --- Signal handling ---
    loop = asyncio.get_running_loop()
    shutdown_event = asyncio.Event()

    def _sig_handler() -> None:
        logger.info("Received signal, shutting down...")
        shutdown_event.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, _sig_handler)

    # --- Run ---
    poll_task = asyncio.create_task(manager.run(config.rooms_poll_interval_secs))
    logger.info("Gateway running (%d active rooms)", len(manager.active_rooms))

    await shutdown_event.wait()

    # --- Shutdown ---
    logger.info("Shutting down gateway...")
    poll_task.cancel()
    try:
        await poll_task
    except asyncio.CancelledError:
        pass

    await manager.shutdown()
    xmpp.disconnect()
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
    logger.info("  local_user_jid:      %s", config.local_user_jid)

    try:
        asyncio.run(_run_gateway(config))
    except KeyboardInterrupt:
        pass

    return 0


if __name__ == "__main__":
    sys.exit(main())
