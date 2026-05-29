import asyncio
import json
import subprocess
import slixmpp


class RiverComponent(slixmpp.ComponentXMPP):
    def __init__(self, jid, secret, host, port, my_jid, room_address):
        super().__init__(jid, secret, host, port)
        self.my_jid = my_jid
        self.room_address = room_address

        self.add_event_handler("session_start", self.start)
        self.add_event_handler("message", self.handle_xmpp_message)

    async def start(self, event):
        # Fire off the persistent stream reader in the background
        asyncio.create_task(self.stream_from_river())

    def handle_xmpp_message(self, msg):
        """Outgoing: Prosody -> Component -> riverctl send"""
        if msg['type'] in ('chat', 'normal') and msg['body']:
            # Synchronous subprocess call to send the message.
            # Using --format json keeps stdout clean.
            subprocess.run([
                "riverctl", "message", "send",
                self.room_address, msg['body'],
                "--format", "json"
            ])

    async def stream_from_river(self):
        """Incoming: riverctl stream -> Component -> Prosody"""

        while True:
            # We wrap this in a loop so that if Freenet or riverctl crashes,
            # the bridge automatically restarts the subscription stream.
            proc = await asyncio.create_subprocess_exec(
                "riverctl", "message", "stream", self.room_address,
                "--subscribe", "--format", "json",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL  # Suppress any rust
                                                   # tracing logs
            )

            while True:
                line = await proc.stdout.readline()

                # If riverctl exits, readline returns empty bytes
                if not line:
                    break

                try:
                    data = json.loads(line.decode().strip())

                    # Based on src/api.rs JSON structure
                    author_key = data.get('author', 'Unknown')
                    nickname = data.get('nickname')
                    content = data.get('content', '')

                    # Prefer the user's configured River nickname,
                    # fallback to their key
                    display_name = nickname if nickname else author_key[:8]

                    self.send_message(
                        mto=self.my_jid,
                        mfrom=f"{self.room_address}@riverjabber.localhost",
                        mbody=f"[{display_name}]: {content}",
                        mtype='chat'
                    )

                except json.JSONDecodeError:
                    continue

            # If the process died, wait 3 seconds before reconnecting
            # to avoid thrashing
            await asyncio.sleep(3)


if __name__ == '__main__':
    # Component Configuration
    COMPONENT_JID = "riverjabber.localhost"
    SHARED_SECRET = "your_prosody_secret"
    PROSODY_HOST = "127.0.0.1"
    PROSODY_PORT = 5347

    # Endpoints
    MY_XMPP_JID = "you@localhost"
    FREENET_ROOM = "YOUR_FREENET_ROOM_CONTRACT_ADDRESS"

    xmpp = RiverComponent(
        COMPONENT_JID,
        SHARED_SECRET,
        PROSODY_HOST,
        PROSODY_PORT,
        MY_XMPP_JID,
        FREENET_ROOM
    )

    xmpp.connect()
    xmpp.process(forever=True)
