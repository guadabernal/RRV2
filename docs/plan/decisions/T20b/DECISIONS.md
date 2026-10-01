# T20b decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

- 2026-10-01 | T20b-D1 | Pass known immutable registry identity explicitly into the HTTP capture collaborator; require contract clarification before implementation. | URL and standalone camera headers do not establish robot/session/boot identity. Returned identity is host association only, never authentication of HTTP contents. Retire/fence old address generations before publication, retain truthful LegacyIdentity when boot is unknown. | `contracts/interfaces/camera.md`, REQ-T20b-1 | proposed, blocked pending provider.
- 2026-10-01 | T20b-D2 | Keep host camera health separate from native physical state, and activate the runtime worker/viewer only through explicit validated camera-owned options. | Existing RuntimePorts lifecycle and current registry snapshot suffice without shared wiring; loopback-only viewer and inert defaults preserve legacy startup. Host health cannot infer powered/detected/thermal state from HTTP. | camera host health clarification in REQ-T20b-1; no new runtime/protocol fields | proposed.
