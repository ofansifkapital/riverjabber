#!/bin/sh
#
# install-android.sh — Install riverjabber on Android 16 (Debian 13/trixie)
#
# Usage: ./install-android.sh <xmpp_username>
#
# Arguments:
#   $1 — XMPP username to create on the local Prosody server.
#        The user will be prompted for a password during registration.
#
# This script assumes it is run from the root of the riverjabber repository.
# It requires sudo access to install system packages.

set -eu

# ---------------------------------------------------------------------------
# Validate arguments
# ---------------------------------------------------------------------------

usage() {
    echo "Usage: $0 <xmpp_username>" >&2
    exit 1
}

if [ "${1:-}" = "" ]; then
    echo "Error: XMPP username is required." >&2
    usage
fi

XMPP_USER="${1}"

# ---------------------------------------------------------------------------
# Paths (all relative to HOME, as the script runs as a normal user)
# ---------------------------------------------------------------------------

HOME_DIR="${HOME}"
REPO_DIR="$(pwd)"
VENV_DIR="${HOME_DIR}/.local/share/riverjabber/venv"

# ---------------------------------------------------------------------------
# Step 1: Install prosody from trixie-backports + python3-venv
# ---------------------------------------------------------------------------

echo "==> Installing prosody/trixie-backports and python3-venv..."
sudo apt update
sudo apt install prosody/trixie-backports python3-venv -y
echo ""

# ---------------------------------------------------------------------------
# Step 2: Create required directories
# ---------------------------------------------------------------------------

echo "==> Creating directories..."
mkdir --verbose --parents \
    "${HOME_DIR}/.config/prosody" \
    "${HOME_DIR}/.config/prosody/certs" \
    "${HOME_DIR}/.local/share/prosody" \
    "${HOME_DIR}/.config/systemd/user" \
    "${HOME_DIR}/.local/share/riverjabber"
echo ""

# ---------------------------------------------------------------------------
# Step 3: Deploy Prosody config and user-level service unit
# ---------------------------------------------------------------------------

echo "==> Deploying prosody.cfg.lua..."
cp --verbose "${REPO_DIR}/prosody.cfg.lua" \
    "${HOME_DIR}/.config/prosody/prosody.cfg.lua"

echo "==> Deploying prosody.service..."
cp --verbose "${REPO_DIR}/prosody.service" \
    "${HOME_DIR}/.config/systemd/user/prosody.service"

echo "==> Enabling and starting prosody.service..."
systemctl --user daemon-reload
systemctl --user enable --now prosody.service
echo ""

# Give prosody a moment to start
sleep 1

# ---------------------------------------------------------------------------
# Step 4: Create the XMPP user account
# ---------------------------------------------------------------------------

echo "==> Creating XMPP user '${XMPP_USER}' on localhost..."
echo "    Enter a password for ${XMPP_USER}@localhost:"
prosodyctl --verbose --config "${HOME_DIR}/.config/prosody/prosody.cfg.lua" \
    register "${XMPP_USER}" localhost
echo ""

# ---------------------------------------------------------------------------
# Step 5: Set up Python virtual environment and install riverjabber
# ---------------------------------------------------------------------------

echo "==> Creating Python virtual environment..."
python3 -m venv "${VENV_DIR}"

echo "==> Installing riverjabber (editable install)..."
"${VENV_DIR}/bin/pip" install -e "${REPO_DIR}"
echo ""

# ---------------------------------------------------------------------------
# Step 6: Deploy and start riverjabber gateway service
# ---------------------------------------------------------------------------

echo "==> Deploying riverjabber.service..."
cp --verbose "${REPO_DIR}/riverjabber.service" \
    "${HOME_DIR}/.config/systemd/user/riverjabber.service"

echo "==> Enabling and starting riverjabber.service..."
systemctl --user daemon-reload
systemctl --user enable --now riverjabber.service
echo ""

# ---------------------------------------------------------------------------
# Final status
# ---------------------------------------------------------------------------

echo "==> Installation complete!"
echo ""
echo "Prosody status:"
systemctl --user status --no-pager -l prosody.service 2>&1 | head -5
echo ""
echo "Riverjabber status:"
systemctl --user status --no-pager -l riverjabber.service 2>&1 | head -5
echo ""
echo "Your XMPP account: ${XMPP_USER}@localhost"
echo "Connect your XMPP client to 127.0.0.1 port 5222."
echo "Then chat with riverjabber.localhost to register with the gateway."
