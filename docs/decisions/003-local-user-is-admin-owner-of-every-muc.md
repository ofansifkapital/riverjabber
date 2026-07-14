# ADR-003: Local user is admin/owner of every MUC

## Status
Accepted

## Context
River chat rooms have no concept of moderators or admins visible to the XMPP side; all participants are peers. However, XMPP MUCs require the user's own occupant to have at least `MucRole.PARTICIPANT` to send messages. Without an adequate role, the gateway user — who is also the operator — would be unable to participate in their own rooms.

## Decision
Since the gateway user is the operator, their occupant is unconditionally given `MucAffiliation.OWNER` (highest authority) and `MucRole.MODERATOR` (voice + kick/ban capability). This is pragmatic: there is no River-side authority to delegate to, and the user should never be restricted by their own gateway.

Note: `MucAffiliation` and `MucRole` are `Literal` types (not enums) in `slidge.util.types`, so plain strings `"owner"` and `"moderator"` are used.

## Consequences

- The user can always send messages and moderate rooms, regardless of River's peer model.
- The XMPP-side role does not reflect River's flat hierarchy; this is a cosmetic mismatch only.
- If multi-user support is ever added, this unconditional elevation would need to be scoped per user.
- Using string literals instead of enums is a slidge implementation detail that must be respected when upgrading slidge.
