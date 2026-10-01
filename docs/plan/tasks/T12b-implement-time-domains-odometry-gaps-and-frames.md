# T12b – Implement time domains odometry gaps and frames

Status: ready | Lane: mapping | Branch: task/T12b
Depends on: T12a, T21b
Original task: 12

Owns (may edit):
- `host/rrv2/estimation/**`
- `host/rrv2/mapping/**`
- `host/tests/mapping/test_time_frames.py`
- `docs/plan/tasks/T12b-implement-time-domains-odometry-gaps-and-frames.md`
- `docs/plan/decisions/T12b/DECISIONS.md`

Reads (context only):
- `host/rrv2/estimation/odometry.py`
- `host/rrv2/mapping/live_map.py`
- `contracts/interfaces/`
- `host/rrv2/estimation/`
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

Goal: Implement boot-aware time unwrapping, bounded interpolation, odometry gap handling, and explicit map/odom/base/sensor transforms. Expose uncertainty and discontinuities rather than silently anchoring invalid samples.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original Odometry rejects dt >2 s; odom_at clamps outside its pose history; reconnect resets previous counts and yaw; TOF millis is generated during payload construction.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test wraparound, reboot, long gaps, out-of-order observations, IMU gaps, and measurements outside interpolation limits.
- Prove local odometry stays continuous while map corrections may jump.
- Persist frame/boot identity through the declared record envelope and mark unknown motion through gaps.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T12b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T12b-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T12b` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
