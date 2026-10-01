# T13a decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.


2026-10-01 | T13a-P1 | Require bounded projection from actual active validated canonical configuration plus sensor-worker applied readback and loop-side real reset proof revalidation before configured local-grid readiness. | T11b's local generation and optional absent Revision do not prove applied calibrated geometry; Q013 requires real positive integration. | REQ-T13a-1/-2 | Proposed provider request; no production implementation.

2026-10-01 | T13a-P2 | Keep native offline boot/acquisition metadata distinct from shared connected/legacy wire Stamp; retain explicit unknown age/revision and detached capacity-bounded grid snapshots. | Diagnostic boot identity is real but cannot become a fabricated connected session or broaden protocol::Stamp validity. | REQ-T13a-2 | Proposed contract clarification; no protocol/schema changes requested.

2026-10-01 | T13a-P3 | Keep parser/engine/arbiter access on loop, copied settings/readback on worker, and fence late completion against original barrier/config/sensor generation before publication. | Existing control state is not a cross-task API, and STOP/config can invalidate authority while I2C is outstanding. | REQ-T13a-1 | Proposed exact provider semantics; no lock across drivers.

2026-10-01 | T13a-P4 | Separate pending reset-barrier validation from committed applied evidence, and bound failed/abandoned request cleanup. | finishReset consumes the original barrier; requiring it after successful commit would invalidate legitimate later observations, while abandoned pending proof must not strand authority. | REQ-T13a-1 | Proposed provider semantics using existing control authority, no new issuer.

2026-10-01 | T13a-P5 | Pure local-grid owner borrows two fixed caller buffers and performs clipped, bounded signed-byte ray updates without heap allocation; complete batches are validated before mutation. | Rolling retains overlap and clears newly exposed cells; unknown is -1 and occupancy saturates at 0..100. requiredBytes counts the grid owner and both buffers, not separately owned odometry, projection scratch or detached snapshot backing. Integration must budget those too. | estimation native owner only | Limited kernel implementation; service integration pending REQ1/2.

2026-10-01 | T13a-P6 | Expire the whole occupancy window when its oldest contributing observation exceeds configured age; newer empty/valid frames never extend old evidence indefinitely. | Conservative full-window retirement avoids per-cell timestamp memory while preserving truthful bounded age. All cells can become unknown before the most recent frame becomes stale. | native GridSnapshot oldest_us/acquired_us | Limited kernel implementation; not physical coverage or safety evidence.

2026-10-01 | T13a-P7 | Admit only matching boot/full Revision/generation and forward stream-local nonzero IDs/times. Current encoder half-range ambiguity, excessive numerical displacement or >500ms interval latches a gap until explicit reset; malformed/stale/foreign input does not create continuity. | No missing displacement integration or implicit recovery. Sixteen actual anchors provide bounded linear-position/shortest-yaw interpolation, never extrapolation. max_step_m is an explicit algorithmic admission bound, not a measured speed or stopping guarantee. | native odometry mathematics | Implemented pure kernel; control-issued reset and active-config projection remain required in future service.

2026-10-01 | T13a-P8 | Keep current estimation lifecycle inert and omit RRV2_LOCAL_GRID_API during limited kernel work. | This checkpoint has no activated configured service and cannot satisfy Q013 or full T13a acceptance. Existing wire Stamp validity and provider ownership are untouched. | REQ-T13a-1/-2, D306 | Blocked checkpoint pending accepted provider SHAs and explicit full-integration resumption.
