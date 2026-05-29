import asyncio
import json
import subprocess
import os
import slixmpp


class RiverComponent(slixmpp.ComponentXMPP):
    def __init__(self, jid, secret, host, port, my_jid, room_address, config_dir, room_human_name, my_river_nickname):
        super().__init__(jid, secret, host, port)
        self.my_jid = my_jid
        self.room_address = room_address
        self.config_dir = os.path.expanduser(config_dir)
        self.my_river_nickname = my_river_nickname

        self.room_jid = f"{room_human_name}.{self.room_address}@{jid}"

        self.add_event_handler("session_start", self.start)
        self.add_event_handler("message", self.handle_xmpp_message)

    async def start(self, event):
        asyncio.create_task(self.stream_from_river())

    def handle_xmpp_message(self, msg):
        """Outgoing: Gajim -> Component -> riverctl send"""
        if msg['type'] in ('chat', 'normal') and msg['body']:
            subprocess.run([
                "riverctl",
                "--config-dir", self.config_dir,
                "message", "send",
                self.room_address, msg['body'],
                "--format", "json"
            ])

    async def stream_from_river(self):
        """Incoming: riverctl stream -> Component -> Gajim"""
        while True:
            proc = await asyncio.create_subprocess_exec(
                "riverctl",
                "--config-dir", self.config_dir,
                "message", "stream", self.room_address,
                "--subscribe", "--format", "json",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL
            )

            while True:
                line = await proc.stdout.readline()
                if not line:
                    break

                try:
                    data = json.loads(line.decode().strip())

                    author_key = data.get('author', 'Unknown')
                    nickname = data.get('nickname')
                    content = data.get('content', '')

                    if nickname == self.my_river_nickname:
                        continue

                    short_hash = author_key[:8]
                    display_name = f"{nickname}.{short_hash}" if nickname else short_hash

                    self.send_message(
                        mto=self.my_jid,
                        mfrom=self.room_jid,
                        mbody=f"[{display_name}]: {content}",
                        mtype='chat'
                    )

                except json.JSONDecodeError:
                    continue

            await asyncio.sleep(3)


if __name__ == '__main__':
    # XMPP Component Configuration
    COMPONENT_JID = "riverjabber.localhost"
    SHARED_SECRET = "component_secret"
    PROSODY_HOST = "127.0.0.1"
    PROSODY_PORT = 5347

    # Routing Variables
    MY_XMPP_JID = "riverjabber-tester@localhost"
    FREENET_ROOM_OWNER_KEY = "4uNUKFzZQCnzo4K2ecZ16cMsYEEfoaRS35z6exEsbvm4"
    RIVER_CONFIG_DIR = "~/.local/share/riverjabber"

    # --- NEW VARIABLES ---
    ROOM_HUMAN_NAME = "freenet_official"
    MY_RIVER_NICKNAME = "riverjabber-tester"

    xmpp = RiverComponent(
        COMPONENT_JID,
        SHARED_SECRET,
        PROSODY_HOST,
        PROSODY_PORT,
        MY_XMPP_JID,
        FREENET_ROOM_OWNER_KEY,
        RIVER_CONFIG_DIR,
        ROOM_HUMAN_NAME,
        MY_RIVER_NICKNAME
    )

    xmpp.connect()
    xmpp.loop.run_forever()
