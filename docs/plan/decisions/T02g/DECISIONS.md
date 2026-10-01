# T02g decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-09-30 | T02g-D1 | Enforce reverse-import and post-gate lane boundaries across complete domain trees with both static and isolated-import tests, preserving existing caller characterization. | A few representative imports cannot protect newly added modules or lazy imports; no production behavior change is needed. | Ownership/composition and D042 | proposed.

2026-09-30 | T02g-D2 | Block the seal on a missing instance-bound numeric map-query port; propose a narrow inert typed query adapter under explicit integrator-approved ownership. | Existing display-only MapReader cannot satisfy revisioned numeric queries for the correct FleetServer; singleton wiring or parsing images would violate the contract. | mapping.md/gate-adapters.md, REQ-T02g-2 | pending approval.

2026-09-30 | T02g-D3 | Order T13a after control-owned sensor snapshot publication in T11b rather than implementing acquisition policy in the gate. | Current driver handles/stamp lookup are not immutable SensorSnapshot; the existing graph lacks the provider prerequisite. | sensors.md, task dependencies, REQ-T02g-3 | pending approval.
