# T02g decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-09-30 | T02g-D1 | Enforce reverse-import and post-gate lane boundaries across complete domain trees with both static and isolated-import tests, preserving existing caller characterization. | A few representative imports cannot protect newly added modules or lazy imports; no production behavior change is needed. | Ownership/composition and D042 | proposed.

2026-09-30 | T02g-D2 | Block the seal on a missing instance-bound numeric map-query port; propose a narrow inert typed query adapter under explicit integrator-approved ownership. | Existing display-only MapReader cannot satisfy revisioned numeric queries for the correct FleetServer; singleton wiring or parsing images would violate the contract. | mapping.md/gate-adapters.md, REQ-T02g-2 | pending approval.

2026-09-30 | T02g-D3 | Order T13a after control-owned sensor snapshot publication in T11b rather than implementing acquisition policy in the gate. | Current driver handles/stamp lookup are not immutable SensorSnapshot; the existing graph lacks the provider prerequisite. | sensors.md, task dependencies, REQ-T02g-3 | pending approval.

2026-09-30 | T02g-D4 | D087 resolves T02g-D2 via an inert once-per-FleetServer typed query port and mapping-owned factory; runtime fences opaque retained connection/reset tokens, mapping/map identity and immutable config snapshot before publication. | Numeric revision requests must reach the correct runtime without exposing Session, global lookup or rendered pixels; token rotation covers None→None/failed reset, and new config snapshots invalidate previous results even if equal. | mapping.md/gate-adapters.md, approved main063142d; implemented by T02g | proposed for final acceptance.

2026-09-30 | T02g-D5 | Default query callbacks remain unsupported; four-positional RuntimePorts and legacy MapReader/CLI/snapshot behavior stay compatible. Exact immutable records and result echoes are validated; exceptions/awaitables/malformed callbacks return redacted typed failure and reentrancy returns busy. | This supplies T15c/T16b's reachable boundary without building query algorithms, grids, workers or new policies. The existing factory test extends only its field/type schema assertion and retains every lifecycle assertion. | D087 query port, D042 compatibility | proposed for final acceptance.

2026-09-30 | T02g-D6 | D088 resolves T02g-D3 by T13a→T11b provider ordering and exact bool snapshot acceptance, without gate sensor implementation. | Mutable driver handles cannot substitute for immutable samples, but the gate must not activate acquisition behavior. | main063142d/9bd4118 task dependency resolution | implemented coordination prerequisite, no new canonical decision requested.

2026-09-30 | T02g-D7 | Give the same mapping factory a bounded immutable per-runtime retained-key inventory alongside lookup, and expose immutable connected state while retaining offline maps. | T14a/T15c need scoped fleet sources and static maps after link loss. Inventory caps16 keys with explicit FULL/CLOSED; query calls fence connectivity changes. Mapping owns multi-source revision consistency and offline readiness, not transport. | mapping.md/gate-adapters.md query factory, D087 | proposed for final acceptance.
