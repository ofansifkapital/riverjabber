-- MUC + Component configuration for the River ↔ XMPP Gateway
--
-- conference.riverjabber.localhost: MUC service for bridged River rooms
-- riverjabber.localhost:          XEP-0114 component for the gateway daemon

---------- MUC Service ----------

Component "conference.riverjabber.localhost" "muc"

	-- Module configuration
	modules_enabled = {
		"muc_mam";      -- Message archiving for MUCs
	}

	-- Allow the gateway to create rooms on demand
	restrict_room_creation = false

	-- MUC settings
	muc_log_by_default = true
	muc_log_presences = false

	-- Max history messages returned on join (tune as needed)
	max_history_messages = 50

---------- Gateway Component (XEP-0114) ----------

Component "riverjabber.localhost"

	-- Shared secret must match config.toml's [component_secret]
	-- Generate a strong random secret:
	--   dd if=/dev/urandom bs=32 count=1 2>/dev/null | base64
	component_secret = "change-me-to-a-shared-secret"

	-- Listen on a high port (>1024) so root is not required
	component_ports = { 15347 }

	-- No TLS: all traffic is localhost-only
	component_require_encryption = false
