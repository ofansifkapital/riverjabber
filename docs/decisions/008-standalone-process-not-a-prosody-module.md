# ADR-008: Standalone process, not a Prosody module

## Status
Accepted

## Context
The gateway could have been implemented as a Prosody module. However, coupling the gateway lifecycle to the Prosody process complicates development, debugging, and deployment. A standalone process gives independence and standard service management.

## Decision
slidge runs as a standalone process connecting to Prosody as a XEP-0114 external component. It does not run as a Prosody module.

This means the gateway can be:

- Restarted independently of Prosody.
- Developed and debugged without restarting Prosody.
- Managed by a systemd unit.

The systemd unit (`riverjabber.service`) is now created and documented in `README.org`.

## Consequences

- The gateway has its own process lifecycle, so it must be started, monitored, and restarted separately.
- Prosody and the gateway communicate over the XEP-0114 component protocol, adding a small amount of network overhead.
- Development ergonomics improve: the gateway can be reloaded without bouncing the XMPP server.
- The systemd unit provides standard service management (restart-on-failure, logging, etc.).
