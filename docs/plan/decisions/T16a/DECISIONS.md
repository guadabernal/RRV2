# T16a decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-10-01 | T16a-D1 | Implement contract-shaped immutable navigation Goal/Zone values and an explicit bounded single-owner catalog; keep shared Estimate/Readiness/MapQueryPort unchanged. | No transport ownership, global activation, mutable map access or new shared lookalikes; existing runtime stays inert until its owning integration. | navigation.md/mapping.md consumer | proposed.

2026-10-01 | T16a-D2 | Persist only latest revisions with64 non-evicting goal IDs,32 zones and128KiB JSON; idempotent equal content, conflict on equal changed revision, stale on lower revision. Atomic replace plus file/directory fsync; ambiguous post-replace failures fence the instance until reopen. | Identity/revision survive restart without unbounded history or guessed rollback; goal selection/localization never autoresume from disk. Single writer and explicit offline path are documented. | navigation catalog | proposed.

2026-10-01 | T16a-D3 | Require active matching calibrated configuration, ready current Estimate and bounded arrival age plus reported timing uncertainty; use correlated XY covariance's largest eigenvalue. Permit only the explicitly derived odom/robot/epoch frame until a public transform provider exists. | Missing/world/map transforms, stale/reset/session/uncertain evidence must not silently become identity transforms or motion permission. | navigation readiness | proposed.

2026-10-01 | T16a-D4 | Check conservative footprint+margin+uncertainty bounding regions for current pose, goal+tolerance and every critical zone; default unknown denial, explicit endpoint allow, mandatory critical-zone unknown denial. Critical priorities sort descending with deterministic IDs/robot IDs but cannot waive any veto. | This checks goal readiness, never certifies a route. T16b retains actual inflated occupancy search; all per-call work is bounded to34 regions/65536 cells and each256x256. | navigation readiness and docs | proposed.

2026-10-01 | T16a-D5 | Keep readiness policy knobs owner-local explicit immutable options, rather than changing frozen resolved configuration schemas. Honor existing configured footprint/margin/STATE freshness and impose350ms freshness ceiling. | Minimum complete T16a behavior requires no shared schema/application changes; fake MapQueryPort tests stay navigation-local until T15c. | no contract change | proposed.


2026-10-01 | T16a-D6 | Supersede D3's arrival-age-plus-Stamp-uncertainty inference: require an explicit bounded acquisition-age provider using immutable Stamp and host MonoNs; absence returns NOT_READY. Stamp uncertainty alone cannot establish acquisition age or transport delay. | Parent time-domain review correctly identified that current runtime has no conversion proof and preserves unknown uncertainty. Tests inject a documented synthetic anchor; production activation awaits existing estimation/coordinator bounded conversion evidence and its owner-approved public binding. Fresh receipt is only an independent rejection floor, never freshness proof. | navigation-owned optional collaborator; no shared change | proposed.
