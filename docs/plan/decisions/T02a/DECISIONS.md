# T02a decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

- 2026-09-30 | T02a-D1 | Place existing firmware motor/encoder/lease implementation in one `control` namespace translation unit, with explicit read/callback APIs and private state. | Preserves original lock scope and array order while keeping main as composition caller; existing `FleetSpeedConfig` remains in its legacy header until shared-contract extraction. | `include/control/motors.h`; existing fleet callback signatures unchanged | Proposed.
- 2026-09-30 | T02a-D2 | Split startup into mutex creation and motor hardware/timer/encoder setup, retaining main's LED initialization between calls. Preserve unlocked diagnostic reads and all existing mode/fault quirks. | A mechanical extraction must not move startup ordering or silently activate synchronization/policy fixes. | Main setup, loop, USB and fleet adapters | Proposed.
- 2026-09-30 | T02a-D3 | Characterize the real separately compiled module using fake hardware and timer APIs; also run the same eight scenarios against a temporary adapter around baseline `c40581c` functions. | Verifies expected behavior existed before extraction, including single-wheel speed-mode retention and lease-before-speed execution; no physical safety claim. | Native foundation tests | Proposed.
