#!/bin/sh
# dispvm-setup.sh — Set up a riverjabber test environment on a QubesOS dispVM.
#
# This script automates the full setup described in README.org steps 1-7
# plus the Freenet daemon and riverctl installation.  Run it INSIDE the
# dispVM, from the root of the riverjabber git checkout.
#
# Usage:
#   cd ~/riverjabber && sh scripts/dispvm-setup.sh
#
# Environment variables (all optional, with defaults):
#   XMPP_USER      — XMPP username to register     (default: myuser)
#   XMPP_PASS      — XMPP password                  (default: password)
#   RIVERJABBER_REPO — path to riverjabber checkout (default: current dir)
#
# Prerequisites:
#   - A Debian 13 (trixie) based dispVM
#   - The riverjabber git repo cloned and checked out to the branch to test
#   - Internet access (apt, crates.io, freenet.org)
#
# What this script does NOT do:
#   - Install jabber.el or any XMPP client (step 8 — you do this manually)
#   - Join any River rooms (step 8 — you do this via the XMPP client)
#
# After the script finishes, connect your XMPP client to:
#   server: 127.0.0.1  port: 5222  user: ${XMPP_USER}@localhost  pass: ${XMPP_PASS}

set -eu

# --- Configuration ---

XMPP_USER="${XMPP_USER:-myuser}"
XMPP_PASS="${XMPP_PASS:-password}"
REPO_DIR="${RIVERJABBER_REPO:-$(pwd)}"
DATA_DIR="${HOME}/.local/share/riverjabber"
PROSODY_CFG_DIR="${HOME}/.config/prosody"
PROSODY_DATA_DIR="${HOME}/.local/share/prosody"
SYSTEMD_USER_DIR="${HOME}/.config/systemd/user"

# --- Helpers ---

info() {
    printf '\033[0;34m==> %s\033[0m\n' "${1}"
}

success() {
    printf '\033[0;32m  ✓ %s\033[0m\n' "${1}"
}

fail() {
    printf '\033[0;31m  ✗ %s\033[0m\n' "${1}" >&2
    exit 1
}

check_file() {
    [ -f "${1}" ] || fail "Required file not found: ${1} (are you in the riverjabber repo root?)"
}

# --- Pre-flight checks ---

info "Pre-flight checks"
check_file "${REPO_DIR}/deploy/prosody.cfg.lua"
check_file "${REPO_DIR}/deploy/prosody.service"
check_file "${REPO_DIR}/deploy/riverjabber.service"
check_file "${REPO_DIR}/pyproject.toml"
success "All required files present"

# --- Step 1: System packages (prerequisite, not automated) ---
# System packages must be installed in the dispVM's templateVM, not here.
# The dispVM uses user-sysmaint split (no sudo in the regular user shell).
#
# Make sure these are installed from Debian apt repos (in the templateVM):
#   prosody (from trixie-backports), python3-venv

# --- Step 2: Install Freenet daemon ---

info "Installing Freenet daemon"
if command -v freenet >/dev/null 2>&1; then
    success "freenet already installed: $(command -v freenet)"
else
    # Download the install script to a temp file so we can pipe answers
    # to stdin (curl | sh reads the script itself from stdin and takes
    # the y/n answer from /dev/tty, which we cannot pipe to).
    freenet_installer=$(mktemp)
    curl -fsSL https://freenet.org/install.sh -o "${freenet_installer}"
    # Answer "y" to the service setup prompt (default is Y anyway)
    printf 'y\n' | sh "${freenet_installer}"
    rm -f "${freenet_installer}"
    success "Freenet daemon installed"
fi

# Start the freenet node if not already running
# (Only try user service — dispVM has no sudo for system service)
if ! systemctl --user is-active --quiet freenet.service 2>/dev/null; then
    info "Starting Freenet node"
    if systemctl --user list-unit-files 2>/dev/null | grep -q freenet; then
        systemctl --user enable --now freenet.service 2>/dev/null || true
        sleep 2
        success "Freenet node started"
    else
        info "No freenet user service found — the install script may have set up a system service."
        info "If freenet is not running, start it manually from a root shell."
    fi
else
    success "Freenet node already running"
fi

# --- Step 3: Install riverctl ---

info "Installing riverctl"
if command -v riverctl >/dev/null 2>&1; then
    success "riverctl already installed: $(command -v riverctl)"
else
    # Use Debian's rustup package, not the rustup.rs script
    if command -v rustup >/dev/null 2>&1; then
        info "rustup already installed"
    else
        fail "rustup not found. Install it from Debian apt repos in the templateVM: apt install rustup"
    fi
    info "Setting up Rust stable toolchain"
    rustup default stable
    # Ensure cargo is in PATH for this session
    export PATH="${HOME}/.cargo/bin:${PATH}"
    info "Building riverctl from crates.io (this takes a few minutes)"
    cargo install riverctl
    success "riverctl installed to ${HOME}/.cargo/bin/riverctl"
fi

# --- Step 4: Create directories ---

info "Creating directories"
mkdir --verbose --parents \
    "${PROSODY_CFG_DIR}" \
    "${PROSODY_CFG_DIR}/certs" \
    "${PROSODY_DATA_DIR}" \
    "${SYSTEMD_USER_DIR}" \
    "${DATA_DIR}"
success "Directories created"

# --- Step 5: Deploy Prosody config and service ---

info "Deploying Prosody config and service unit"
cp --verbose "${REPO_DIR}/deploy/prosody.cfg.lua" "${PROSODY_CFG_DIR}/"
cp --verbose "${REPO_DIR}/deploy/prosody.service" "${SYSTEMD_USER_DIR}/"
success "Prosody config deployed"

# --- Step 6: Enable and start Prosody ---

info "Starting Prosody"
systemctl --user daemon-reload
systemctl --user enable --now prosody.service
sleep 1
if systemctl --user is-active --quiet prosody.service; then
    success "Prosody is running"
else
    fail "Prosody failed to start — check: journalctl --user -u prosody.service"
fi

# --- Step 7: Register XMPP user ---

info "Registering XMPP user: ${XMPP_USER}@localhost"
prosodyctl --verbose --config "${PROSODY_CFG_DIR}/prosody.cfg.lua" \
    register "${XMPP_USER}" localhost "${XMPP_PASS}"
success "XMPP user registered: ${XMPP_USER}@localhost / ${XMPP_PASS}"

# --- Step 8: Set up Python venv and install riverjabber ---

info "Creating Python venv and installing riverjabber"
python3 -m venv "${DATA_DIR}/venv"
"${DATA_DIR}/venv/bin/pip" install --upgrade pip
"${DATA_DIR}/venv/bin/pip" install -e "${REPO_DIR}"
success "riverjabber installed in venv"

# Verify slidge version
SLIDGE_VER="$("${DATA_DIR}/venv/bin/pip" show slidge | grep '^Version:' | cut -d' ' -f2)"
info "Installed slidge version: ${SLIDGE_VER}"

# --- Step 9: Deploy and start riverjabber gateway ---

info "Deploying and starting riverjabber gateway"
cp --verbose "${REPO_DIR}/deploy/riverjabber.service" "${SYSTEMD_USER_DIR}/"
systemctl --user daemon-reload
systemctl --user enable --now riverjabber.service
sleep 2
if systemctl --user is-active --quiet riverjabber.service; then
    success "riverjabber gateway is running"
else
    fail "riverjabber failed to start — check: journalctl --user -u riverjabber.service"
fi

# --- Summary ---

printf '\n'
printf '\033[0;32m========================================\033[0m\n'
printf '\033[0;32m  Setup complete!\033[0m\n'
printf '\033[0;32m========================================\033[0m\n'
printf '\n'
printf 'XMPP server:  127.0.0.1:5222\n'
printf 'XMPP user:    %s@localhost\n' "${XMPP_USER}"
printf 'XMPP password: %s\n' "${XMPP_PASS}"
printf 'Gateway JID:  riverjabber.localhost\n'
printf 'Slidge ver:   %s\n' "${SLIDGE_VER}"
printf '\n'
printf 'Next steps:\n'
printf '  1. Connect your XMPP client to 127.0.0.1:5222\n'
printf '  2. Register with the riverjabber.localhost gateway\n'
printf '  3. Send "join <invite-code>" to the gateway chat\n'
printf '  4. Click the xmpp: link to open the room\n'
printf '\n'
printf 'Watch logs:\n'
printf '  journalctl --user -u riverjabber.service -f\n'
printf '  journalctl --user -u prosody.service -f\n'
printf '\n'
