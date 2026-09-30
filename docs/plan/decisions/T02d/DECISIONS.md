# T02d decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.


- 2026-09-30 | T02d-D1 | Extract link-only TransportSession/RobotRegistry and TCP ConnectionServer; inject all application callbacks through TransportHooks. | Network ownership must not acquire mission, map, estimator or controller implementations; T02e/T02f can move their callbacks independently. | Future transport/control/estimation/mapping interfaces; SOURCE-MAP field/callback table | proposed
- 2026-09-30 | T02d-D2 | Keep fleet_server.Session as a staged application compatibility subclass and preserve every original positional/keyword constructor argument through a small shim; keep FleetServer public state as writable aliases to single owners. | Dataclass inheritance otherwise reorders optional arguments; compatibility must survive the extraction while domain handles are separated serially before T02g. | Legacy Session/FleetServer API | proposed
- 2026-09-30 | T02d-D3 | Preserve authentication/admission ordering, active duplicate rejection, command/read/write deadlines, controller cancellation/STOP/offline order, reconnect carryover and synchronous record writes. | This is a no-behavior-change extraction; future policy cards own recovery/backpressure changes. Tests use loopback and fake adapters only. | Current v1 transport lifecycle and recovery behavior | proposed
