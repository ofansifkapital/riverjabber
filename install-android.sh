#!/bin/sh
#
# install-android.sh — Install/update Freenet daemon + riverctl on Android
#
# Usage: ./install-android.sh
#
# This script installs the Freenet daemon and the riverctl CLI tool
# on Android's Debian terminal environment.  Once running, open
# http://localhost:7509 in your Android web browser to interact with
# River chat rooms.
#
# This script can be run for both fresh installs and updates.
# It is safe to run multiple times.
#
set -eu

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

RIVERCTL_BIN="${HOME}/.cargo/bin/riverctl"

# ---------------------------------------------------------------------------
# Step 0: Update the base system
# ---------------------------------------------------------------------------

echo "==> Updating system packages..."
sudo DEBIAN_FRONTEND=noninteractive apt update
sudo DEBIAN_FRONTEND=noninteractive apt upgrade -y
sudo apt autoremove -y
echo ""

# ---------------------------------------------------------------------------
# Step 1: Install system packages
# ---------------------------------------------------------------------------

echo "==> Installing system packages..."
sudo apt install -y curl jq
echo ""

# ---------------------------------------------------------------------------
# Step 2: Install/update Freenet daemon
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

echo "==> Ensuring freenet.service is enabled and started..."
sudo systemctl unmask freenet.service 2>/dev/null || true
sudo systemctl daemon-reload
sudo systemctl enable --now freenet.service
echo ""

# ---------------------------------------------------------------------------
# Step 3: Install/update riverctl (pre-built binary)
# ---------------------------------------------------------------------------

echo "==> Installing/updating riverctl..."
RIVERCTL_TAG=$(curl -sL "https://api.github.com/repos/freenet/river/releases/latest" | \
    jq -r '.tag_name')
RIVERCTL_URL="https://github.com/freenet/river/releases/download/${RIVERCTL_TAG}/riverctl-${RIVERCTL_TAG#riverctl-v}-x86_64-unknown-linux-gnu.tar.gz"

mkdir -p "$(dirname "${RIVERCTL_BIN}")"
curl -fsSL "${RIVERCTL_URL}" | tar xz -C "$(dirname "${RIVERCTL_BIN}")"
chmod +x "${RIVERCTL_BIN}"
echo ""

# ---------------------------------------------------------------------------
# Final status
# ---------------------------------------------------------------------------

echo "==> Installation complete!"
echo ""
echo "Freenet status:"
sudo systemctl status --no-pager -l freenet.service 2>&1 | head -5
echo ""
echo "Once Freenet is running, open http://localhost:7509 in your"
echo "Android web browser to interact with River chat rooms."
echo "Use 'riverctl' from the terminal for CLI operations."
