# T11b – Isolate acquisition timing from networking

Status: todo | Lane: control | Branch: task/T11b
Depends on: T11a
Original task: 11

Owns (may edit):
- `src/sensors/**`
- `include/sensors/**`
- `host/tests/control/test_acquisition_scheduling.py`
- `host/tests/control/acquisition_harness.cpp`
- `docs/plan/tasks/T11b-isolate-acquisition-timing-from-networking.md`
- `docs/plan/decisions/T11b/DECISIONS.md`

Reads (context only):
- `include/sensors/service.h`
- `contracts/interfaces/sensors.md`
- `src/sensors/`
- `contracts/interfaces/`
- `STATUS.md`
- `src/app/runtime.cpp`
- `src/sensors/service.cpp`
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
- contracts/**
- include/protocol/**
- include/fleet_wire.h
- host/rrv2/protocol/**
- host/fleet_protocol.py
- host/rrv2/config/**
- host/tests/fixtures/**
- host/tests/test_fleet.py
- platformio.ini
- src/main.cpp
- src/app/**
- host/fleet_server.py
- host/rrv2/runtime/**
- Anything not explicitly listed in Owns, including parents' `__init__.py` files outside the owned subtree.

Goal: Move acquisition and recovery to a bus-owned worker with bounded snapshots for control and transport. Preserve sensor configuration bytes while making capture timing and freshness explicit.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- STATUS.md records ToF reads consuming about 0.7 s of loop time per second and STATE near 16 Hz. Original main-loop reads and sensor power calls share mutable driver state with bring-up.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Publish the sensors::snapshot(SensorSnapshot&, caller-capacity) equivalent of sensors.md at the acquisition boundary, with bounded caller-owned immutable sample backing, coherent config revision/acquisition stamps and no partial output on insufficient capacity. The exact overload must preserve the contract's bool snapshot interface. Add native consumer tests for capacity failure, stale/wrapped acquisition IDs, multiple independent snapshot readers and single I2C ownership; T13a may depend on this interface only after this card is done.
- Inject delayed I2C calls and recovery failures; assert control/network consumers never block on driver locks.
- Test one owner per bus, ordered config updates, sample timestamp semantics, and queue limits.
- Keep real timing/bus stability claims pending hardware validation.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T11b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T11b-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T11b` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
