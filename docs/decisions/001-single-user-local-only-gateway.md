# ADR-001: Single-user local-only gateway

## Status
Accepted

## Context
The gateway is a personal bridge between River and XMPP for a single operator. Supporting multiple XMPP users sharing the same Prosody instance introduces complexity around nickname management, registration, authentication, and session isolation that is unnecessary for the intended use case.

## Decision
The gateway serves one user on one machine. Multiple XMPP users sharing the same Prosody instance is not a goal. This simplifies:

- **Nickname management** — one nickname per riverjabber instance.
- **Registration** — no password, no username; just "click register".
- **Security** — loopback-only, no TLS, no authentication.
- **Session management** — one session = one user = one identity.

## Consequences

- The gateway cannot be deployed as a shared multi-tenant service.
- All trust boundaries collapse to the local machine; a compromised host compromises the gateway.
- Future multi-user support would require rethinking registration, nicknames, and the loopback-only network binding.
- Operations are trivial: one process, one config, one user to onboard.
