#!/bin/sh
#
# install-android.sh — Install/update riverjabber on Android 16 (Debian 13/trixie)
#
# Usage: ./install-android.sh <xmpp_username>
#
# Arguments:
#   $1 — XMPP username to create on the local Prosody server (if not existing).
#        The password is always set to "x".
#
# This script can be run for both fresh installs and updates.
# It is safe to run multiple times.
#
# Requires: sudo access, curl, git.

set -eu

# ---------------------------------------------------------------------------
# Validate arguments
# ---------------------------------------------------------------------------

usage() {
    echo "Usage: ${0} <xmpp_username>" >&2
    exit 1
}

if [ "${1:-}" = "" ]; then
    echo "Error: XMPP username is required." >&2
    usage
fi

XMPP_USER="${1}"
XMPP_PASS="x"

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

GITS_DIR="${HOME}/.local/gits"
REPO_DIR="${GITS_DIR}/riverjabber"
REPO_URL="https://codeberg.org/ofansifkapital/riverjabber.git"
CARGO_BIN_DIR="${HOME}/.cargo/bin"
VENV_DIR="${HOME}/.local/share/riverjabber/venv"

# ---------------------------------------------------------------------------
# Step 0: Update the base system
# ---------------------------------------------------------------------------

echo "==> Updating system packages..."
sudo DEBIAN_FRONTEND=noninteractive apt update
sudo DEBIAN_FRONTEND=noninteractive apt upgrade -y
sudo apt autoremove -y
echo ""

# ---------------------------------------------------------------------------
# Step 1: Clone or update the riverjabber repository
# ---------------------------------------------------------------------------

echo "==> Setting up riverjabber repository..."
mkdir -p "${GITS_DIR}"

if [ -d "${REPO_DIR}/.git" ]; then
    echo "    Repository exists, pulling latest changes..."
    git -C "${REPO_DIR}" pull
else
    echo "    Cloning repository..."
    git clone "${REPO_URL}" "${REPO_DIR}"
fi
echo ""

# ---------------------------------------------------------------------------
# Step 2: Install system packages
# ---------------------------------------------------------------------------

echo "==> Installing system packages..."
sudo apt install -y prosody/trixie-backports python3-venv rustup curl git
echo ""

# ---------------------------------------------------------------------------
# Step 3: Install/update rustup toolchain and symlink rust tools
# ---------------------------------------------------------------------------

echo "==> Setting up Rust toolchain..."
rustup default stable

mkdir -p "${CARGO_BIN_DIR}"
for tool in cargo rustc rustfmt rustdoc clippy-driver cargo-clippy; do
    # rustup acts as a proxy: when invoked as "cargo" it runs cargo, etc.
    ln --symbolic --verbose --force /usr/bin/rustup "${CARGO_BIN_DIR}/${tool}"
done
echo ""

# ---------------------------------------------------------------------------
# Step 4: Install/update Freenet daemon
# ---------------------------------------------------------------------------

echo "==> Installing/updating Freenet daemon..."
# The Freenet install script asks "Should I enable the user level systemd
# service for freenet [y/N]".  Answer "y" to enable the service.
#
# Run in a subshell with set +e because Freenet's install.sh uses
# non-zero exit codes for non-fatal conditions (e.g., "already
# installed" detection) which would abort our script under set -e.
echo "y" | (
    set +e
    curl -fsSL https://freenet.org/install.sh | sh
)
echo ""

# ---------------------------------------------------------------------------
# Step 5: Install/update riverctl via cargo
# ---------------------------------------------------------------------------

echo "==> Installing/updating riverctl..."
"${CARGO_BIN_DIR}/cargo" install riverctl
echo ""

# ---------------------------------------------------------------------------
# Step 6: Create required directories
# ---------------------------------------------------------------------------

echo "==> Creating directories..."
mkdir --verbose --parents \
    "${HOME}/.config/prosody" \
    "${HOME}/.config/prosody/certs" \
    "${HOME}/.local/share/prosody" \
    "${HOME}/.config/systemd/user" \
    "${HOME}/.local/share/riverjabber"
echo ""

# ---------------------------------------------------------------------------
# Step 7: Deploy Prosody config and user-level service unit
# ---------------------------------------------------------------------------

echo "==> Deploying prosody.cfg.lua..."
cp --verbose "${REPO_DIR}/prosody.cfg.lua" \
    "${HOME}/.config/prosody/prosody.cfg.lua"

echo "==> Deploying prosody.service..."
cp --verbose "${REPO_DIR}/prosody.service" \
    "${HOME}/.config/systemd/user/prosody.service"

echo "==> Enabling and starting prosody.service..."
systemctl --user daemon-reload
systemctl --user enable --now prosody.service
echo ""

# Give prosody a moment to start
sleep 1

# ---------------------------------------------------------------------------
# Step 8: Create the XMPP user account (if it doesn't already exist)
# ---------------------------------------------------------------------------

echo "==> Checking XMPP user '${XMPP_USER}' on localhost..."

# Check if the user already exists by attempting credentials check.
# prosodyctl check_credentials returns 0 if credentials are valid.
# We use a dummy password just to test existence — if it fails with
# "The account does not exist" we know we need to create it.
if prosodyctl --config "${HOME}/.config/prosody/prosody.cfg.lua" \
    check_credentials "${XMPP_USER}" localhost "${XMPP_PASS}" \
    >/dev/null 2>&1; then
    echo "    User '${XMPP_USER}' already exists, skipping creation."
else
    echo "    Creating XMPP user '${XMPP_USER}' with password '${XMPP_PASS}'..."
    prosodyctl --verbose --config "${HOME}/.config/prosody/prosody.cfg.lua" \
        register "${XMPP_USER}" localhost "${XMPP_PASS}"
fi
echo ""

# ---------------------------------------------------------------------------
# Step 9: Set up Python virtual environment and install riverjabber
# ---------------------------------------------------------------------------

echo "==> Creating Python virtual environment..."
python3 -m venv "${VENV_DIR}"

echo "==> Installing riverjabber (editable install)..."
"${VENV_DIR}/bin/pip" install -e "${REPO_DIR}"
echo ""

# ---------------------------------------------------------------------------
# Step 10: Deploy and start riverjabber gateway service
# ---------------------------------------------------------------------------

echo "==> Deploying riverjabber.service..."
cp --verbose "${REPO_DIR}/riverjabber.service" \
    "${HOME}/.config/systemd/user/riverjabber.service"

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
echo "Your XMPP account: ${XMPP_USER}@localhost  (password: ${XMPP_PASS})"
echo "Connect your XMPP client to 127.0.0.1 port 5222."
echo "Then chat with riverjabber.localhost to register with the gateway."
