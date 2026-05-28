"""XMPP component gateway using slixmpp (XEP-0114).

Connects to Prosody as an external component, manages MUC room membership on
behalf of River users, and routes messages bidirectionally.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Callable, Awaitable

from slixmpp import ComponentXMPP, JID
from slixmpp.xmlstream import ET

from .config import Config

logger = logging.getLogger("river-xmpp-gateway.xmpp")


class GatewayComponent(ComponentXMPP):
    """An XMPP component that bridges River rooms to XMPP MUCs.

    Connects to Prosody via XEP-0114 (external component protocol) and
    manages MUC rooms on the conference.riverjabber.localhost service.

    Lifecycle:
        1. Instantiate with a Config
        2. Register outbound callback (XMPP → River)
        3. Call connect() — non-blocking, fires session_start when ready
        4. On session_start, begin joining rooms
        5. Messages arrive via the groupchat_message event
    """

    def __init__(self, config: Config) -> None:
        """Initialise the component with connection parameters from config.

        Args:
            config: Parsed gateway configuration.
        """
        # Pass server_host/server_port as host/port kwargs — these set
        # self.server_host and self.server_port used by connect().
        super().__init__(
            jid=config.component_domain,
            secret=config.component_secret,
            host=config.prosody_host,
            port=config.prosody_port,
        )
        self._config = config

        # Register the MUC plugin (XEP-0045) so we can manage rooms.
        self.register_plugin("xep_0045")

        # Callback for outbound messages: (room_id, text) → None
        self._outbound_callback: Callable[[str, str], Awaitable[None]] | None = None

        # Track which MUC rooms we have joined (as the component itself).
        # We join the component itself so it receives groupchat messages.
        # River users are joined on-demand via pfrom.
        self._component_rooms: set[str] = set()

        # Event handler: fires after successful component handshake.
        self.add_event_handler("session_start", self._on_session_start)

        # Event handler: fires when a groupchat message arrives in any MUC.
        self.add_event_handler("groupchat_message", self._on_groupchat_message)

        # Ready event: set when session_start fires.
        self._ready = asyncio.Event()

    def set_outbound_callback(
        self, cb: Callable[[str, str], Awaitable[None]]
    ) -> None:
        """Register a callback for outbound XMPP→River messages.

        Args:
            cb: Async callable receiving (room_id, message_text).
                room_id is the River room ID (base58-encoded owner key).
        """
        self._outbound_callback = cb

    async def wait_until_ready(self) -> None:
        """Block until the component handshake completes."""
        await self._ready.wait()

    async def _on_session_start(self, _event: ET.Element) -> None:
        """Handle the session_start event after successful handshake.

        The component is now authenticated with Prosody and can send/receive
        stanzas.  We signal readiness so main.py can proceed.
        """
        logger.info(
            "XMPP component connected: %s → %s:%d",
            self.boundjid,
            self._config.prosody_host,
            self._config.prosody_port,
        )
        self._ready.set()

    async def _on_groupchat_message(self, msg: ET.Element) -> None:
        """Handle incoming groupchat messages from XMPP MUCs.

        Filters for messages from the local XMPP user (not bridged River
        users) and forwards them to River via the outbound callback.

        Args:
            msg: A slixmpp Message stanza object.
        """
        from_jid = msg["from"]
        if not from_jid:
            return

        # Forward messages from the local XMPP user (not bridged River users).
        # River users have JIDs in the riverjabber.localhost domain.
        # The local user's MUC address is at conference.riverjabber.localhost.
        if str(from_jid.bare).endswith("@riverjabber.localhost"):
            return

        body = msg["body"]
        if not body:
            # Could be a typing notification (composing chat state) — skip.
            return

        # Determine the MUC room from the sender's JID.
        # In a MUC groupchat, msg['from'] is the sender's room JID
        # (e.g., freenet@conference.riverjabber.localhost/user).
        # The bare JID identifies the room.
        muc_room = str(from_jid.bare)

        # Only forward messages addressed to the component itself.
        # Prosody broadcasts to all occupants; we only want the copy
        # sent to us (riverjabber.localhost), not copies to River users.
        if not str(msg["to"]).endswith(self.boundjid.domain):
            return

        # The River room ID needs to be resolved.  We store a mapping
        # from MUC JID → River room ID.  For now we keep it on the component;
        # it gets populated when RoomManager joins rooms.
        room_id = self._muc_to_room.get(str(muc_room))
        if room_id is None:
            logger.warning(
                "Received message for unknown MUC room %s — ignoring", muc_room
            )
            return

        # Suppress echo: skip messages with text we recently sent to River.
        # When riverctl message send produces a delta, it comes back through
        # the stream and gets re-delivered as a groupchat — we must not
        # forward it back to River.
        if body in self._recently_sent:
            logger.debug("Suppressing echo of recently-sent message: %s", body[:60])
            self._recently_sent.discard(body)
            return

        if self._outbound_callback is not None:
            logger.debug("Outbound message to River room %s: %s", room_id, body)
            await self._outbound_callback(room_id, body)
        else:
            logger.warning("No outbound callback registered, dropping message")

    # MUC room → River room_id mapping.  Populated by main.py when
    # rooms are discovered and MUC JIDs are computed.
    _muc_to_room: dict[str, str] = {}

    # Recently sent message texts (for echo suppression when riverctl
    # send produces a delta that comes back through the stream).
    _recently_sent: set[str] = set()

    def set_room_mapping(self, muc_jid: str, room_id: str) -> None:
        """Record the mapping from a MUC JID to a River room ID.

        Args:
            muc_jid: Full MUC room JID (e.g., ``testroom@conference.riverjabber.localhost``).
            room_id: River room ID (base58-encoded owner verifying key).
        """
        self._muc_to_room[muc_jid] = room_id

    def remove_room_mapping(self, muc_jid: str) -> None:
        """Remove a MUC-to-River room mapping.

        Args:
            muc_jid: Full MUC room JID to remove.
        """
        self._muc_to_room.pop(muc_jid, None)

    async def join_component_to_room(self, muc_jid: str) -> None:
        """Join the component itself to a MUC room.

        The component must be a member of each MUC to receive groupchat
        messages.  It joins with a fixed nickname (e.g., "gateway").

        Args:
            muc_jid: Full MUC room JID.
        """
        if muc_jid in self._component_rooms:
            return

        logger.info("Joining component to MUC: %s", muc_jid)
        await self.plugin["xep_0045"].join_muc_wait(
            room=JID(muc_jid),
            nick="gateway",
            presence_options={"pfrom": self.boundjid.full},
            timeout=10,
        )
        self._component_rooms.add(muc_jid)
        logger.info("Component joined MUC: %s", muc_jid)

        # Invite the local XMPP user so the room appears in their client.
        self.plugin["xep_0045"].invite(
            room=muc_jid,
            jid=self._config.local_user_jid,
            reason="River room bridge",
            mfrom=self.boundjid.full,
        )
        logger.debug("Invited %s to MUC %s", self._config.local_user_jid, muc_jid)

    async def join_user_to_room(
        self, muc_jid: str, user_jid: str, nick: str
    ) -> None:
        """Join a River user (on behalf of the component) to a MUC room.

        The user appears as an occupant of the MUC.  If the room doesn't
        exist yet, Prosody creates it automatically because
        ``restrict_room_creation = false`` in the MUC component config.

        Args:
            muc_jid: Full MUC room JID.
            user_jid: The River user's mapped JID (e.g.,
                ``alice.CHKUFUD@riverjabber.localhost``).
            nick: The display nickname to use in the MUC.
        """
        logger.debug("Joining user %s (%s) to MUC %s", nick, user_jid, muc_jid)
        await self.plugin["xep_0045"].join_muc_wait(
            room=JID(muc_jid),
            nick=nick,
            presence_options={"pfrom": user_jid},
            timeout=10,
        )

    async def leave_user_from_room(
        self, muc_jid: str, user_jid: str, nick: str
    ) -> None:
        """Remove a River user from a MUC room.

        Sends an unavailable presence, which removes the occupant from the
        MUC roster.

        Args:
            muc_jid: Full MUC room JID.
            user_jid: The user's JID to remove.
            nick: The user's nickname (must match the join nickname).
        """
        logger.debug("Leaving user %s from MUC %s", user_jid, muc_jid)
        presence = self.make_presence(
            pto=f"{muc_jid}/{nick}",
            ptype="unavailable",
            pfrom=user_jid,
        )
        presence.send()

    async def send_room_message(
        self, muc_jid: str, from_jid: str, text: str
    ) -> None:
        """Send a groupchat message to a MUC room on behalf of a River user.

        Args:
            muc_jid: Full MUC room JID.
            from_jid: The River user's mapped JID (sender).
            text: The message body.
        """
        logger.debug(
            "Sending message to MUC %s from %s: %s",
            muc_jid,
            from_jid,
            text[:80],
        )
        self.send_message(
            mto=muc_jid,
            mbody=text,
            mtype="groupchat",
            mfrom=from_jid,
        )

    async def leave_component_from_room(self, muc_jid: str) -> None:
        """Remove the component itself from a MUC room.

        Args:
            muc_jid: Full MUC room JID.
        """
        if muc_jid not in self._component_rooms:
            return

        logger.debug("Leaving component from MUC: %s", muc_jid)
        presence = self.make_presence(
            pto=f"{muc_jid}/gateway",
            ptype="unavailable",
            pfrom=self.boundjid.full,
        )
        presence.send()
        self._component_rooms.discard(muc_jid)
