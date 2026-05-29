-- Biboumi XMPP→IRC gateway component
--
-- Biboumi connects to Prosody as an external component (XEP-0114) on port
-- 15347, using the shared secret below.  It translates IRC channels to XMPP
-- MUCs: users join "#channel@biboumi.localhost" in Gajim and are bridged
-- to the corresponding IRC channel on the Ergo server.
--
-- This file should be placed in:
--   ~/.config/prosody/conf.avail/biboumi.cfg.lua
--
-- Then symlinked:
--   ln -sf ../conf.avail/biboumi.cfg.lua ~/.config/prosody/conf.d/

Component "biboumi.localhost"

	-- Shared secret matching biboumi.cfg's "password" field.
	component_secret = "change-me-to-a-shared-secret"

	-- Optional: restrict which JIDs can administrate the gateway.
	-- Uncomment and set to your admin JID if needed:
	-- component_admins = { "user@localhost" }
