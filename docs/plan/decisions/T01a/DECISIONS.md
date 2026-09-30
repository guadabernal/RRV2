# T01a decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-09-30 | T01a-D1 | Treat public deployment evidence as recorded-only facts with per-field provenance; unknown deployed build/calibration revisions remain null with reasons. | Prevent a successful local build or a calibrated flag from becoming a claim about current hardware. | Inventory documentation only; no runtime configuration contract. | Proposed for integration.

2026-09-30 | T01a-D2 | Preserve dated validation results and link to a separate current software baseline; index planned extraction destinations without claiming implemented interfaces. | Historical 49-test evidence and current 66-test evidence describe different runs; future lane hooks still require the serial extraction/contract gate. | Documentation and source-map maintenance. | Proposed for integration.
