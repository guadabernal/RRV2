# T11b decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-10-01 | T11b-P1 | Proposed: local acquisition metadata must exist independently of optional fleet Stamp and applied canonical revision; a driver-applied local configuration generation is distinct from the USB reporting mirror/control active hash. | Offline sensing precedes authenticated fleet identity, and current native control configuration is not a validated sensor projection. | contracts/interfaces/sensors.md, REQ-T11b-1 | Pending provider/integrator acceptance; no implementation.

2026-10-01 | T11b-P2 | Proposed: activate one acquisition owner only after optional bounded USB command/reply dispatch exists; retain legacy fallback only before activation. Keep ACK after applied readback, and driver work separate from loop-owned sends. | Direct USB driver calls and acquisition LED callback side effects prevent safe worker activation under current wiring. | include/protocol/usb.h, src/protocol/usb.cpp, src/app/runtime.cpp, REQ-T11b-2 | Pending provider/integrator acceptance; no implementation.

2026-10-01 | T11b-P3 | Proposed: migrate only explicit asynchronous worker expectations using the real public declaration, retaining byte/config/demand/expiry assertions and old absent-declaration behavior. Never kill a live bus owner and concurrently rebuild its bus. | Current shared/prior same-lane fixtures intentionally characterize synchronous driver work and forced bring-up task deletion. | REQ-T11b-2/3 | Pending exact grant/provider; no assertion edits performed.

2026-10-01 | T11b-P4 | Draft implementation uses one persistent I2C acquisition owner, fixed copied command/completion slots and detached latest snapshots; main owns network/USB sends and the completed configuration mirror. Worker receives copied finite-demand deadlines rather than calling a loop-owned network query. | Applies accepted M8 ABI without a second bus owner or invented configuration proof. | sensors.md, REQ-T11b-4 | Unfinished implementation; actual safety/concurrency/gate proof pending.

2026-10-01 | T11b-P5 | Require additive shared SDK hold/intLevel definitions for the existing public IMURST path; no weak-symbol fallback or assertion suppression. | First actual-source compile exposes missing fake methods when IMURST moves into the worker owner. | REQ-T11b-4 | Pending shared provider; author checkpoint blocked.


2026-10-01 | T11b-P6 | Proposed: preserve successful A-only side-effecting LED capture, while auxiliary acquisitions observe commanded duty through a separate synchronized read-only USB accessor. | Calling capture for B/C consumes A transition and requests extra blink; a mutable reporting mirror or old A byte cannot truthfully replace acquisition-time duty. | REQ-T11b-5 | Pending exact shared provider; WIP blocked, no outside edits.

2026-10-01 | T11b-P7 | Owned completion requirement: independently queued IMU samples must pass actual acquisition-time generation fencing at every configuration/recovery boundary. | Retiring publication slots alone cannot prevent an older BNO ring observation from being relabelled with the newly applied generation. | Existing sensors.md coherent-generation requirement | Unfinished consumer fix/tests recorded; no new shared interface requested.
