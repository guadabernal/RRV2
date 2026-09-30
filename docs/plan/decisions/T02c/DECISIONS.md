# T02c decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

| Date | ID | Decision | Rationale | Affected contracts | Status |
|---|---|---|---|---|---|
| 2026-09-30 | T02c-D1 | Move network, camera and fleet codec implementations unchanged; retain original public header forwarding shims and callback signatures. | Establish lane-owned paths without changing wire bytes, deadlines, recovery, camera buffers or callers. | Legacy fleet/camera APIs, fleet v1 | Proposed for integration |
| 2026-09-30 | T02c-D2 | Keep legacy USB framing, banner, command handlers and LED compatibility state together behind `protocol/usb.h`; use existing synchronous sensor handles. | Preserves exact command side effects and frame-hook timing without inventing concurrent configuration semantics. | USB v1, sensors::Hooks, synchronous configuration adapter | Proposed for integration |
| 2026-09-30 | T02c-D3 | Place startup, loop order and profiler in app/runtime; thin Arduino wrappers delegate. Keep camera begin and server start separate and preserve the success gate. | Later lanes have named hooks, while behavior activation stays with the appropriate later card and contracts-owned composition. | App composition, camera lifecycle | Proposed for integration |
| 2026-09-30 | T02c-D4 | Characterize separately compiled production adapters with fake services and compare actual USB output with host COBS bytes at boundary sizes. | Exercises callbacks, startup failure and wire compatibility without hardware access or duplicated production logic. | Foundation verification | Proposed for integration |
