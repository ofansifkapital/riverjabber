#!/usr/bin/env python3
"""River ↔ IRC bridge — pipes riverctl messages to/from Ergo IRC server.

Usage:  python3 bridge.py

Connects to Ergo at localhost:16666, discovers River rooms from
rooms.json, spawns riverctl subprocesses per room, and relays messages
bidirectionally using raw IRC protocol (no dependencies beyond stdlib).
"""

import asyncio
import json
import logging
from pathlib import Path

logger = logging.getLogger("river-irc-bridge")


async def send(writer, cmd, *args):
    line = cmd + " " + " ".join(args) + "\r\n"
    writer.write(line.encode())
    await writer.drain()


async def read_line(reader):
    raw = await reader.readline()
    if not raw:
        raise ConnectionError("Connection closed")
    return raw.decode(errors="replace").rstrip("\r\n")


def read_rooms(path=None):
    """Return {room_id: room_name} from rooms.json."""
    if path is None:
        path = Path.home() / ".local" / "share" / "river" / "rooms.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return {}
    rooms = data.get("rooms", {})
    if not isinstance(rooms, dict):
        return {}

    def extract(info):
        try:
            for obj in info["state"]["configuration"]["configuration"]["display"]["name"].values():
                if isinstance(obj, dict) and "value" in obj:
                    return bytes(obj["value"]).decode()
        except (KeyError, TypeError):
            return None

    return {rid: extract(r) or rid[:12] for rid, r in rooms.items() if isinstance(r, dict)}


def channel(room_name):
    s = "".join(c for c in room_name.lower().replace(" ", "-") if c.isalnum() or c in "-_")
    return "#river-" + s


async def run():
    reader, writer = await asyncio.open_connection("127.0.0.1", 16666)

    async def irc(cmd, *args):
        await send(writer, cmd, *args)

    BOT_NICK = "river-bridge"
    await irc("NICK", BOT_NICK)
    await irc("USER", BOT_NICK, "0", "*", ":River IRC Bridge")

    # Active rooms: room_id -> {name, channel, proc, reader_task}
    active = {}

    async def spawn(room_id, name):
        chan = channel(name)
        await irc("JOIN", chan)
        proc = await asyncio.create_subprocess_exec(
            "riverctl", "message", "stream", "--subscribe", "--format", "json", room_id,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        logger.info("Joined channel %s for room '%s'", chan, name)

        async def read_river():
            assert proc.stdout
            try:
                async for line in proc.stdout:
                    try:
                        msg = json.loads(line.decode(errors="replace"))
                        nick = (msg.get("author") or "?")[:16]
                        body = (msg.get("content") or "").strip()
                        if body:
                            await irc("PRIVMSG", chan, ":" + nick + ": " + body)
                    except json.JSONDecodeError:
                        pass
            except asyncio.CancelledError:
                pass

        task = asyncio.create_task(read_river())
        active[room_id] = {"name": name, "channel": chan, "proc": proc, "task": task}

    async def teardown(room_id):
        entry = active.pop(room_id, None)
        if entry:
            entry["task"].cancel()
            if entry["proc"].returncode is None:
                entry["proc"].terminate()
                try:
                    await asyncio.wait_for(entry["proc"].wait(), 5)
                except TimeoutError:
                    entry["proc"].kill()

    # Channel -> room_id lookup for incoming IRC messages
    chan_to_room = {}

    # Initial room discovery
    for rid, name in read_rooms().items():
        await spawn(rid, name)
        chan_to_room[channel(name)] = rid

    # Poll for new rooms every 5 seconds
    async def poller():
        while True:
            await asyncio.sleep(5)
            try:
                rooms = read_rooms()
                for rid, name in rooms.items():
                    if rid not in active:
                        await spawn(rid, name)
                        chan_to_room[channel(name)] = rid
                for rid in list(active.keys()):
                    if rid not in rooms:
                        logger.info("Room removed: %s", active[rid]["name"])
                        chan_to_room.pop(active[rid]["channel"], None)
                        await teardown(rid)
            except Exception:
                logger.exception("Poll error")

    asyncio.create_task(poller())

    # Read IRC messages
    # Add a log so we know we entered the main dispatch loop
    logger.info("Bridge running, waiting for IRC messages...")

    try:
        while True:
            line = await read_line(reader)

            if not line:
                logger.warning("Empty line — server closed connection")
                break

            logger.debug("<<< %s", line)

            if line.startswith("PING "):
                await irc("PONG", ":" + line[5:])
                continue

            if " PRIVMSG " not in line:
                continue

            parts = line.split(" ", 3)
            if len(parts) < 4:
                continue

            sender = parts[0].split("!")[0].lstrip(":")
            target = parts[2]
            text = parts[3].lstrip(":")

            if sender == BOT_NICK:
                continue

            room_id = chan_to_room.get(target)
            if room_id is None:
                continue

            logger.info("XMPP->River in %s: <%s> %s", room_id, sender, text[:120])
            proc = await asyncio.create_subprocess_exec(
                "riverctl", "message", "send", room_id, text,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            await proc.wait()

    except (ConnectionError, asyncio.CancelledError):
        logger.info("IRC connection lost (shutting down)")
    finally:
        for rid in list(active.keys()):
            await teardown(rid)
        writer.close()
        await writer.wait_closed()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
