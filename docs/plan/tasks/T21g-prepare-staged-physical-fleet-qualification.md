# T21g – Prepare staged physical fleet qualification

Status: deferred | Lane: validation | Branch: task/T21g
Depends on: T21f
Original task: 21

Owns (may edit):
- `scripts/validation/**`
- `docs/validation/system/**`
- `host/tests/system/test_report_schema.py`
- `docs/plan/tasks/T21g-prepare-staged-physical-fleet-qualification.md`
- `docs/plan/decisions/T21g/DECISIONS.md`

Reads (context only):
- `STATUS.md`
- `docs/inventory/`
- `docs/network/`
- `docs/camera/`
- `docs/control/`
- `docs/navigation/`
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

Goal: Assemble a human-executed qualification sequence from bench safety checks to four-robot coordinated runs. Build report validation tooling and leave actual hardware outcomes pending.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Robot 3 lacks right encoder counts, robot 2 IMU seating is unstable, robot 4 signs/counts are pending, and robots 1/3 have older firmware per STATUS.md. No software test repairs those issues.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Validate report completeness for build/config IDs, calibration, measured stopping distances, radio conditions, thermal data, and raw logs.
- Require repair/calibration evidence before interpreting coordinated-motion results.
- Provide rollback/USB recovery and supervised stop procedures; never upload, drive, or mark physical checks passed without explicit human authorization/evidence.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T21g` succeeds; handoff and task-scoped decision notes are committed.

Tags: human-in-loop documentation

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T21g-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Physical outcomes remain unvalidated; tooling and procedures only.
- Branch state: `task/T21g` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.

## Qualification context from Q016

Include explicit pending physical loop/each acquisition-worker stack high-water and free/minimum heap measurements for board/IMU/camera/opt-in variants under simultaneous load and delayed-driver/configuration stress. Record exact source/config hashes, workload, peaks/margins and unknowns. Draft T13a6144B reserve and compiler frame totals exclude some prebuilt-library usage; never treat compilation as measured stack safety. Tooling/procedures/fake evidence only in this agent card; humans supply actual outcomes.

## User-directed deferral — teleop stopping point

Deferred by the user until a later run. Do not start or resume this card during the T11c → T18a → T18b delivery. Dependencies, acceptance and requests remain unchanged; this is not a completion or technical failure.
