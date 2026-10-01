# T13a decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.


2026-10-01 | T13a-P1 | Require bounded projection from actual active validated canonical configuration plus sensor-worker applied readback and loop-side real reset proof revalidation before configured local-grid readiness. | T11b's local generation and optional absent Revision do not prove applied calibrated geometry; Q013 requires real positive integration. | REQ-T13a-1/-2 | Proposed provider request; no production implementation.

2026-10-01 | T13a-P2 | Keep native offline boot/acquisition metadata distinct from shared connected/legacy wire Stamp; retain explicit unknown age/revision and detached capacity-bounded grid snapshots. | Diagnostic boot identity is real but cannot become a fabricated connected session or broaden protocol::Stamp validity. | REQ-T13a-2 | Proposed contract clarification; no protocol/schema changes requested.

2026-10-01 | T13a-P3 | Keep parser/engine/arbiter access on loop, copied settings/readback on worker, and fence late completion against original barrier/config/sensor generation before publication. | Existing control state is not a cross-task API, and STOP/config can invalidate authority while I2C is outstanding. | REQ-T13a-1 | Proposed exact provider semantics; no lock across drivers.

2026-10-01 | T13a-P4 | Separate pending reset-barrier validation from committed applied evidence, and bound failed/abandoned request cleanup. | finishReset consumes the original barrier; requiring it after successful commit would invalidate legitimate later observations, while abandoned pending proof must not strand authority. | REQ-T13a-1 | Proposed provider semantics using existing control authority, no new issuer.
