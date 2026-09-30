# T02i decision proposals

Append-only task-local inbox. Record date, decision, rationale, affected contracts and proposed status; integrator alone appends accepted decisions to the canonical log.

## T02i-D1 — 2026-09-30 — proposed, pending REQ-T02i-1

Use one contracts-owned Python value namespace for the shared `Revision`,
`Result` and `ReadOnlyJSON` vocabulary before binding host lifecycle/config
consumers. Existing T21a defines these only as language-neutral contracts;
creating private substitutes in config/control/API would make future cross-lane
interfaces incompatible. Proposed location is `rrv2.protocol.types`, inert and
independent of runtime, transport and GUI implementations. This is a request,
not authorization to create that path or amend the contract. Integrator must
approve and land the namespace/ownership decision on main before work resumes.
