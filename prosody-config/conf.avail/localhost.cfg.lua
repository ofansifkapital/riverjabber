-- VirtualHost for the local XMPP client
-- The user's account lives here (e.g., user@localhost)
-- Gajim or other XMPP client connects to localhost:15222

VirtualHost "localhost"

	-- Enabled modules for this host
	modules_enabled = {
		"c2s";          -- Client-to-server connections
	}

	-- Authentication: store hashed passwords in ~/.local/share/prosody/
	authentication = "internal_hashed"

---------- C2S (Client-to-Server) Settings ----------

	-- Listen on a high port (>1024) so root is not required
	c2s_ports = { 15222 }

	-- No TLS: all traffic is localhost-only
	c2s_require_encryption = false

	-- Allow plaintext authentication (no TLS needed on localhost)
	c2s_direct_tls_ports = {}
