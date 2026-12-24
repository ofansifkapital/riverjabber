-- A private XMPP server for riverjabber. Only this machine can reach it.
data_path = Lua.os.getenv("HOME") .. "/.local/share/prosody"
pidfile = data_path .. "/prosody.pid"
log = { info = "*console" }

modules_enabled = { "roster", "saslauth", "disco", "ping", "pep", "bookmarks", "admin_shell" }
modules_disabled = { "s2s" }

interfaces = { "127.0.0.1" }
-- Nothing leaves this machine, so encryption would only add certificates.
c2s_require_encryption = false

VirtualHost "localhost"

Component "riverjabber.localhost"
    component_secret = "component_secret"
