# T05b decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-10-01 | T05b-D1 | Reject moving/in-flight map reset before calling the existing map operation; retain the active-configured fail-closed guard. | Minimum acceptance needs no fabricated stopped barrier or new runtime reset effect. Idle legacy reset stays explicit. | control reset lifecycle; REQ-T05b-1 characterization | proposed, awaiting provider.

2026-10-01 | T05b-D2 | Resolve a separate default exploration config per selected profile while preserving an explicit caller-supplied common configuration override. | A/B/C and A/B/no-center defaults must not inherit the first robot's layout; intentional explicit configuration remains compatible. | host control exploration; REQ-T05b-1 | proposed.

2026-10-01 | T05b-D3 | Aggregate at most8 host consumers into existing session-scoped bool/TTL SENSORS, with no per-consumer/rate wire encoding; keep bounded native local demands independent of remote/USB demand and motor STOP. | The frozen body has no consumer namespace or kind/rate fields. TTL/rate policy must be truthful and bounded, with no authority or physical-success inference. | REQ-T05b-2 sensors/transport/protocol clarification | proposed, blocked pending provider.

2026-10-01 | T05b-D4 | Request a public detached current native Identity plus non-reused connection generation before capturing/retiring remote acquisition demand. | Existing welcomed/legacy demand booleans cannot fence same-wire-ID reconnect; STOP cannot substitute for session retirement. Network owner provides the seam, control never inspects private policy or edits concurrent network paths. | REQ-T05b-2 existing T07b provider | proposed.
