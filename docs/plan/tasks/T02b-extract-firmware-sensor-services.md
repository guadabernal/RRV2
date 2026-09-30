# T02b – Extract firmware sensor services

Status: ready | Lane: foundation | Branch: task/T02b
Depends on: T02a
Original task: 2

Owns (may edit):
- `src/main.cpp`
- `src/tof_multi.cpp`
- `src/imu_bno085.cpp`
- `src/imu_wt901.cpp`
- `src/sensors/**`
- `include/sensors/**`
- `include/tof_multi.h`
- `include/imu_bno085.h`
- `host/tests/foundation/test_sensor_extraction.py`
- `docs/plan/SOURCE-MAP.md`
- `platformio.ini`
- `docs/plan/tasks/T02b-extract-firmware-sensor-services.md`
- `docs/plan/decisions/T02b/DECISIONS.md`

Reads (context only):
- `src/main.cpp:434`
- `src/main.cpp:1095`
- `src/main.cpp:1120`
- `src/main.cpp:1266`
- `src/tof_multi.cpp`
- `include/board_config.h`
- `docs/plan/SOURCE-MAP.md` once T01a lands; historical symbols move during Phase 0.
- `docs/plan/DECISIONS.md`
- `docs/plan/INTEGRATION.md`
- `docs/plan/BOUNDARIES.md` (Phase 0 interface checklist).

Must not edit:
- AGENTS.md
- docs/plan/ROADMAP.md
- docs/plan/DECISIONS.md
- docs/plan/INTEGRATION.md
- scripts/agent/**
- other task cards and decision files
- include/robot_local.h
- configs/fleet.local.json
- Anything not explicitly listed in Owns, including parents' `__init__.py` files outside the owned subtree.

Goal: Move acquisition, payload construction, power policy, and bring-up code behind sensor interfaces. Preserve the existing scheduling and power behavior; moving acquisition to its own worker is T11b.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- src/main.cpp:1128 ties acquisition to fleetSensorsWanted or USB streaming. :1166 creates the bring-up task, but :1428 still reads ranging data in the main loop. :1413 explicitly closes the fleet session during a recovery path.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add characterization tests for power-policy inputs, sample envelopes, and topology selection.
- Keep retry limits, timestamps, frame bytes, and recovery side effects unchanged.
- Update build filters for moved files and prove every board variant still builds.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T02b` succeeds; handoff and task-scoped decision notes are committed.

Tags: extraction no-behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T02b-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T02b` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
