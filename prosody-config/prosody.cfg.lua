-- Prosody main configuration file
-- See https://prosody.im/doc/configure for full documentation
--
-- This is a user-level Prosody instance for the River ↔ XMPP Gateway.
-- All traffic is localhost-only: no TLS, no federation, custom ports >1024.
--
-- Install: copy this directory tree to ~/.config/prosody/ and
--          prosody.service to ~/.config/systemd/user/

---------- Server-wide settings ----------

-- Administrators (bare JIDs)
admins = { "user@localhost" }

-- Only listen on localhost (no external network access)
interfaces = { "127.0.0.1" }

-- High ports (>1024) so root is not required
c2s_ports = { 15222 }
component_ports = { 15347 }

-- No TLS: all traffic is localhost-only
c2s_require_encryption = false
c2s_direct_tls_ports = {}
component_require_encryption = false

-- PID file (in user-writable location)
pidfile = Lua.os.getenv("HOME") .. "/.local/share/prosody/prosody.pid"

-- Storage
storage = "internal"
data_path = Lua.os.getenv("HOME") .. "/.local/share/prosody"

-- Certificates (not used: no TLS on localhost)
certificates = ""

-- Only allow registered users to create accounts
allow_registration = false

-- We use prosodyctl adduser, so no in-band registration needed
-- (This also means no account deletion via XMPP, which is fine for a local server)

---------- Modules ----------

-- Core modules to load
modules_enabled = {

	-- Generally required
	"roster";      -- Allow users to have a roster (contact list)
	"saslauth";    -- Authentication for clients and servers
	"tls";         -- TLS support (we disable it per-vhost, but module must load)
	"dialback";    -- S2S dialback support
	"disco";       -- Service discovery

	-- Not required, but recommended
	"carbons";     -- Message carbons (keep multiple clients in sync)
	"pep";         -- Personal Eventing Protocol (user avatars, OMEMO, etc.)
	"private";     -- Private XML storage (XEP-0049)
	"blocklist";   -- XEP-0191 blocking command
	"vcard4";      -- vCard4 (modern user profiles, XEP-0292)
	"vcard_legacy";-- vCard temp (older user profiles, XEP-0054)

	-- Nice to have
	"version";     -- Replies to software version requests
	"uptime";      -- Reports server uptime
	"time";        -- Let others know the time on this server
	"ping";        -- XMPP pings
	"register";    -- Allow users to change their password
	"mam";         -- Message Archive Management (XEP-0313)

	-- Admin interfaces
	"admin_adhoc"; -- Admin ad-hoc commands
	"admin_shell"; -- Admin telnet console (disabled by default, see below)

	-- MUC
	"muc";         -- Multi-User Chat (loaded here, configured per-host)
	"muc_mam";     -- Message Archive Management for MUCs
}

-- Modules NOT loaded (we don't need these on a local-only server):
-- "c2s";          -- loaded per-VirtualHost instead
-- "s2s";          -- no federation
-- "http";         -- no HTTP endpoints needed currently

-- Disable admin telnet console by default (security: local-only anyway,
-- but no need for it unless debugging)
-- To enable: uncomment the line below
-- admin_shell_interface = "127.0.0.1"
-- admin_shell_port = 15582

---------- Logging ----------

log = {
	info = "*console";  -- Log to stdout (captured by journald)
	error = "*console";
	warn = "*console";
}

---------- VirtualHost / Component configs ----------

-- Include enabled virtual hosts and components
Include "conf.d/*.cfg.lua"
