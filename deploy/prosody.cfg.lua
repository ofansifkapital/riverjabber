-- ~/.config/prosody/prosody.cfg.lua
daemonize = false
data_path = Lua.os.getenv("HOME") .. "/.local/share/prosody"
pidfile = Lua.os.getenv("HOME") .. "/.local/share/prosody/prosody.pid"

-- Log directly to standard output so `journalctl --user -u prosody` catches it
log = {
    info = "*console";
    error = "*console";
}

modules_enabled = {
    "roster", "saslauth", "dialback", "disco", "ping", "time", "uptime",
    "admin_shell"
}

-- Allow prosodyctl shell commands from localhost (for user management)
admin_shell_muc = false
admin_shell_admins = {}

-- Disable Server-to-Server and forced TLS for a purely local loopback
modules_disabled = { "s2s" }
c2s_require_encryption = false

-- Strictly bind to the loopback interface to isolate the plaintext daemon
interfaces = { "127.0.0.1" }

VirtualHost "localhost"

Component "riverjabber.localhost"
    component_secret = "component_secret"
