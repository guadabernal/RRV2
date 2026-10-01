# T19a decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

- 2026-09-30 | T19a-D1 | Recover on capture demand after 30 seconds, extending to five minutes after three consecutive start/heap failures; explicit reset retains minimum retry spacing. | Prevent hot allocation loops without permanently requiring reboot or initializing the camera in the fleet loop. | Owner-local lifecycle version 1; no wire/schema change. | Proposed for integration.
- 2026-09-30 | T19a-D2 | Keep independent/idempotent control and stream HTTP startup behind existing camera::boot, retry only missing servers; preserve boot detection bool and app logging. | Existing Phase 0 seam is sufficient; D042 shared migration landed before activation. | REQ-T19a-1 resolved by main 5cd0f24029b7e2b97daa4d58dd94d00b2c68d52c. | Proposed for integration.
- 2026-09-30 | T19a-D3 | Reject reset/off while one HTTP frame is borrowed, return every obtained frame on send failure, and make legacy health reads individually atomic. | New reset must not deinitialize memory still used by HTTP; full generation-stamped leases and drain semantics remain T19b. | Camera-owned API only; no coherent snapshot/public lease claimed. | Proposed for integration.
