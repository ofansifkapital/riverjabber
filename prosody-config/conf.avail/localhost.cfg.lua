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


