# T05b – Separate sensor acquisition from motion lifecycle

Status: ready | Lane: control | Branch: task/T05b
Depends on: T05a
Original task: 5

Owns (may edit):
- `src/control/**`
- `src/sensors/**`
- `include/control/**`
- `include/sensors/**`
- `host/rrv2/control/**`
- `host/tests/control/test_sensor_policy.py`
- `docs/plan/tasks/T05b-separate-sensor-acquisition-from-motion-lifecycle.md`
- `docs/plan/decisions/T05b/DECISIONS.md`

Reads (context only):
- `host/rrv2/control/`
- `src/sensors/`
- `contracts/interfaces/`
- `host/rrv2/mapping/`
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

Goal: Implement independent acquisition demand and motion state through the service interfaces. Correct per-robot exploration configuration and gate map reset through control before issuing a map operation.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original halt at fleet_server.py:487 switches sensors off; explore at :399 reuses the first cfg; reset_map at :478 replaces live odometry without stopping a mission. main.cpp:1128 idles sensors after host demand disappears.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add heterogeneous group tests for A/B/C and A/B/no-center layouts.
- Assert stopping/takeover can preserve acquisition and mapping demand; idle policy remains explicit.
- Test reset while moving is rejected or completes a verified hold first; mapping code remains owned by mapping.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T05b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T05b-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T05b` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
