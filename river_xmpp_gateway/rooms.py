"""Room discovery and riverctl stream subprocess management.

Polls rooms.json periodically, diffs against the current room set, and
manages riverctl message-stream subprocesses for each active room.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
from pathlib import Path
from typing import Any

logger = logging.getLogger("river-xmpp-gateway.rooms")


def read_rooms_json(path: Path) -> dict[str, str]:
    """Read rooms.json and return a mapping of room_id → room_name.

    Args:
        path: Path to the rooms.json file.

    Returns:
        A dict of {room_id: room_name}.  Returns an empty dict if the
        file does not exist or cannot be parsed.
    """
    if not path.exists():
        logger.debug("rooms.json not found at %s", path)
        return {}

    try:
        with open(path, "r") as fh:
            data: dict[str, Any] = json.load(fh)
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Failed to read rooms.json: %s", exc)
        return {}

    rooms_data = data.get("rooms", {})
    if not isinstance(rooms_data, dict):
        logger.warning("rooms.json has unexpected structure: 'rooms' is not a dict")
        return {}

    result: dict[str, str] = {}
    for room_id, room_info in rooms_data.items():
        if not isinstance(room_info, dict):
            continue
        name = _extract_room_name(room_info) or room_id[:12]
        result[room_id] = name

    return result


def _extract_room_name(room_info: dict[str, Any]) -> str | None:
    """Extract the human-readable room name from a room info dict.

    Navigates state → configuration → configuration → display → name →
    {privacy_mode} → value (a list of byte values), and decodes to UTF-8.
    """
    try:
        state: dict[str, Any] = room_info["state"]
        config: dict[str, Any] = state["configuration"]
        inner_config: dict[str, Any] = config["configuration"]
        display: dict[str, Any] = inner_config["display"]
        name_wrapper: dict[str, Any] = display["name"]
        # The privacy mode key (e.g. "Public", "Private") — grab the first one
        for _privacy_mode, name_obj in name_wrapper.items():
            if isinstance(name_obj, dict) and "value" in name_obj:
                byte_values: list[int] = name_obj["value"]
                return bytes(byte_values).decode("utf-8")
    except (KeyError, TypeError, IndexError, UnicodeDecodeError):
        pass

    return None


class RoomManager:
    """Manages room discovery and riverctl subprocess lifecycle."""

    def __init__(
        self,
        rooms_json_path: Path,
        riverctl_path: str = "riverctl",
    ) -> None:
        self._rooms_json_path = rooms_json_path
        self._riverctl_path = riverctl_path
        # room_id → asyncio.subprocess.Process
        self._processes: dict[str, asyncio.subprocess.Process] = {}

    async def run(self, poll_interval_secs: int) -> None:
        """Run the room discovery loop forever.

        Args:
            poll_interval_secs: Seconds between polling rooms.json.
        """
        logger.info(
            "Room discovery starting (poll interval: %ds, path: %s)",
            poll_interval_secs,
            self._rooms_json_path,
        )

        while True:
            try:
                await self._poll()
            except Exception:
                logger.exception("Error during room poll cycle")

            await asyncio.sleep(poll_interval_secs)

    async def shutdown(self) -> None:
        """Stop all running subprocesses and clean up."""
        logger.info("Shutting down room manager (%d rooms)", len(self._processes))
        for room_id in list(self._processes.keys()):
            await self._stop_stream(room_id)

    async def _poll(self) -> None:
        """Read rooms.json, diff, and reconcile subprocess state."""
        current_rooms = read_rooms_json(self._rooms_json_path)
        current_ids = set(current_rooms.keys())
        active_ids = set(self._processes.keys())

        added = current_ids - active_ids
        removed = active_ids - current_ids

        if added or removed:
            logger.info(
                "Room change detected: +%d room(s), -%d room(s)",
                len(added),
                len(removed),
            )

        for room_id in removed:
            logger.info("Removing room: %s", room_id)
            await self._stop_stream(room_id)

        for room_id in added:
            room_name = current_rooms[room_id]
            logger.info("New room discovered: %s (%s)", room_name, room_id)
            await self._start_stream(room_id)

    async def _start_stream(self, room_id: str) -> None:
        """Spawn riverctl message stream for a room.

        Args:
            room_id: The River room ID to subscribe to.
        """
        cmd = [
            self._riverctl_path,
            "message",
            "stream",
            "--subscribe",
            "--format",
            "json",
            room_id,
        ]
        logger.debug("Spawning: %s", " ".join(cmd))

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            logger.error(
                "Failed to spawn riverctl for room %s: %s", room_id, exc
            )
            return

        self._processes[room_id] = process
        logger.info(
            "Started riverctl stream for room %s (pid %d)", room_id, process.pid
        )

    async def _stop_stream(self, room_id: str) -> None:
        """Terminate a riverctl stream subprocess.

        Args:
            room_id: The room whose subprocess should be stopped.
        """
        process = self._processes.pop(room_id, None)
        if process is None:
            return

        if process.returncode is None:
            logger.debug("Terminating riverctl for room %s (pid %d)", room_id, process.pid)
            try:
                process.send_signal(signal.SIGTERM)
                try:
                    await asyncio.wait_for(process.wait(), timeout=5.0)
                except TimeoutError:
                    logger.warning(
                        "riverctl for room %s did not exit, sending SIGKILL", room_id
                    )
                    process.kill()
                    await process.wait()
            except ProcessLookupError:
                pass  # Already exited

        logger.info("Stopped riverctl stream for room %s", room_id)
