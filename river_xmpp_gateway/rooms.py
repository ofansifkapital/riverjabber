"""Room discovery and riverctl stream subprocess management.

Polls rooms.json periodically, diffs against the current room set, and
manages riverctl message-stream subprocesses for each active room.

Each stream's stdout (JSONL lines) is read asynchronously and forwarded
to a message callback registered by the caller (main.py).
"""

from __future__ import annotations

import asyncio
import json
import logging
import signal
from pathlib import Path
from typing import Any, Callable, Awaitable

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


# ---------------------------------------------------------------------------
# Typed message representation from riverctl JSONL output
# ---------------------------------------------------------------------------

class RiverMessage:
    """A parsed message from the riverctl JSONL stream.

    Fields match the JSON output from `riverctl message stream --format json`
    as documented in api.rs's `output_message` and `subscribe_and_stream`.
    """

    __slots__ = (
        "message_id", "room_id", "author", "nickname",
        "content", "timestamp", "edited", "reactions",
    )

    def __init__(
        self,
        message_id: str,
        room_id: str,
        author: str,
        nickname: str | None,
        content: str,
        timestamp: str,
        edited: bool = False,
        reactions: dict[str, int] | None = None,
    ) -> None:
        self.message_id = message_id
        self.room_id = room_id
        self.author = author          # 8-char base32 MemberId
        self.nickname = nickname      # preferred_nickname or None
        self.content = content
        self.timestamp = timestamp    # RFC 3339
        self.edited = edited
        self.reactions = reactions or {}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> RiverMessage:
        """Parse a RiverMessage from a JSON dict as emitted by riverctl."""
        return cls(
            message_id=data.get("message_id", ""),
            room_id=data.get("room", ""),
            author=data.get("author", ""),
            nickname=data.get("nickname"),
            content=data.get("content", ""),
            timestamp=data.get("timestamp", ""),
            edited=data.get("edited", False),
            reactions=data.get("reactions", {}),
        )


MessageCallback = Callable[[str, RiverMessage], Awaitable[None]]
"""A callback receiving (room_id, RiverMessage)."""

RoomChangeCallback = Callable[[str, str], Awaitable[None]]
"""A callback receiving (room_id, room_name) when a new room is added."""

RoomRemoveCallback = Callable[[str], Awaitable[None]]
"""A callback receiving (room_id) when a room is removed."""


class RoomManager:
    """Manages room discovery and riverctl subprocess lifecycle.

    Reads rooms.json periodically, spawns riverctl stream subprocesses,
    and delivers parsed messages to a registered callback.
    """

    def __init__(
        self,
        rooms_json_path: Path,
        riverctl_path: str = "riverctl",
    ) -> None:
        self._rooms_json_path = rooms_json_path
        self._riverctl_path = riverctl_path

        # room_id → asyncio.subprocess.Process
        self._processes: dict[str, asyncio.subprocess.Process] = {}
        # room_id → asyncio.Task (stdout reader)
        self._reader_tasks: dict[str, asyncio.Task[None]] = {}
        # room_id → room_name for currently active rooms
        self._active_rooms: dict[str, str] = {}

        # Registered callbacks
        self._message_callback: MessageCallback | None = None
        self._room_added_callback: RoomChangeCallback | None = None
        self._room_removed_callback: RoomRemoveCallback | None = None

    def set_message_callback(self, cb: MessageCallback) -> None:
        """Register a callback for incoming River messages."""
        self._message_callback = cb

    def set_room_added_callback(self, cb: RoomChangeCallback) -> None:
        """Register a callback invoked when a new room is discovered."""
        self._room_added_callback = cb

    def set_room_removed_callback(self, cb: RoomRemoveCallback) -> None:
        """Register a callback invoked when a room is removed."""
        self._room_removed_callback = cb

    @property
    def active_rooms(self) -> dict[str, str]:
        """Return currently active rooms as {room_id: room_name}.

        Only populated for rooms that were discovered with a name.
        """
        return dict(self._active_rooms)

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
            self._active_rooms.pop(room_id, None)
            if self._room_removed_callback is not None:
                try:
                    await self._room_removed_callback(room_id)
                except Exception:
                    logger.exception(
                        "Error in room-removed callback for %s", room_id
                    )
            await self._stop_stream(room_id)

        for room_id in added:
            room_name = current_rooms[room_id]
            logger.info("New room discovered: %s (%s)", room_name, room_id)
            self._active_rooms[room_id] = room_name
            await self._start_stream(room_id)
            if self._room_added_callback is not None:
                try:
                    await self._room_added_callback(room_id, room_name)
                except Exception:
                    logger.exception(
                        "Error in room-added callback for %s", room_id
                    )

    async def _start_stream(self, room_id: str) -> None:
        """Spawn riverctl message stream for a room and start reading stdout.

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
            "--initial-messages",
            "5",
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

        # Spawn a reader task that reads JSONL from stdout.
        reader_task = asyncio.create_task(self._read_stream(room_id, process))
        self._reader_tasks[room_id] = reader_task

    async def _read_stream(
        self, room_id: str, process: asyncio.subprocess.Process
    ) -> None:
        """Read JSONL lines from a riverctl subprocess stdout.

        Parses each line and invokes the message callback.  Runs until
        the process exits or stdout is closed.

        Args:
            room_id: The River room ID this stream belongs to.
            process: The running subprocess.
        """
        if process.stdout is None:
            logger.error("No stdout for riverctl stream of room %s", room_id)
            return

        logger.debug("Started reader for room %s (pid %d)", room_id, process.pid)

        try:
            while True:
                line = await process.stdout.readline()
                if not line:
                    # EOF — subprocess exited or stdout closed
                    break

                line_str = line.decode("utf-8", errors="replace").strip()
                if not line_str:
                    continue

                try:
                    data = json.loads(line_str)
                except json.JSONDecodeError:
                    logger.warning(
                        "Invalid JSON from riverctl for room %s: %s",
                        room_id,
                        line_str[:120],
                    )
                    continue

                msg = RiverMessage.from_json(data)
                if self._message_callback is not None:
                    try:
                        await self._message_callback(room_id, msg)
                    except Exception:
                        logger.exception(
                            "Error in message callback for room %s", room_id
                        )
        except asyncio.CancelledError:
            logger.debug("Reader task cancelled for room %s", room_id)
        except Exception:
            logger.exception("Reader error for room %s", room_id)
        finally:
            logger.debug("Reader stopped for room %s", room_id)

    async def _stop_stream(self, room_id: str) -> None:
        """Terminate a riverctl stream subprocess and its reader task.

        Args:
            room_id: The room whose subprocess should be stopped.
        """
        # Cancel the reader task first.
        reader_task = self._reader_tasks.pop(room_id, None)
        if reader_task is not None and not reader_task.done():
            reader_task.cancel()
            try:
                await reader_task
            except asyncio.CancelledError:
                pass

        process = self._processes.pop(room_id, None)
        if process is None:
            return

        if process.returncode is None:
            logger.debug(
                "Terminating riverctl for room %s (pid %d)", room_id, process.pid
            )
            try:
                process.send_signal(signal.SIGTERM)
                try:
                    await asyncio.wait_for(process.wait(), timeout=5.0)
                except TimeoutError:
                    logger.warning(
                        "riverctl for room %s did not exit, sending SIGKILL",
                        room_id,
                    )
                    process.kill()
                    await process.wait()
            except ProcessLookupError:
                pass  # Already exited

        logger.info("Stopped riverctl stream for room %s", room_id)
