# T19a – Implement recoverable camera lifecycle

Status: in-progress | Lane: camera | Branch: task/T19a
Depends on: T02g
Original task: 19

Owns (may edit):
- `src/camera/**`
- `include/camera/**`
- `host/tests/camera/test_lifecycle.py`
- `host/tests/camera/lifecycle_harness.cpp`
- `docs/camera/**`
- `docs/plan/tasks/T19a-implement-recoverable-camera-lifecycle.md`
- `docs/plan/decisions/T19a/DECISIONS.md`

Reads (context only):
- `src/camera/`
- `contracts/interfaces/`
- `src/app/runtime.cpp`
- `src/camera/camera_stream.cpp`
- `docs/plan/SOURCE-MAP.md`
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

Goal: Introduce OFF/INITIALIZING/READY/CAPTURING/BACKOFF/FAULT lifecycle with bounded recovery. Start control availability independently of successful sensor detection through the existing app callback interface.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original camera_stream.cpp:17 gives up after three starts; main.cpp:1377 starts HTTP servers only when begin succeeds. A failed initial sensor can therefore leave no request path for recovery.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test startup failure followed by recovery, repeated failure cooldown, explicit reset, and camera-disabled build behavior.
- Ensure camera faults do not reset fleet connectivity or repeatedly exhaust heap.
- Request composition changes from contracts if Phase 0 hook is insufficient; do not edit app files.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T19a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T19a-1 | target owner: contracts (integrator-approved exact scope on existing T03b) | path: `host/tests/foundation/test_firmware_lifecycle_seams.py` | D042 migration for real-camera startup characterization. Current `sensor-fail` pins absence of HTTP, contradicting required recoverable control availability. Add explicit legacy/new modes selected by the camera-owned public header's `RRV2_CAMERA_LIFECYCLE_VERSION` macro (absent means legacy; T19a will define 1 as its production lifecycle API version). Harness prints a version marker separately from SDK events; Python selects exact expected events, rejects unknown versions, and retains every legacy assertion. Version 1 boot still allocates one mutex, attempts detection, cleans failed initialization, and sleeps a successfully detected sensor before server startup; then always attempts port 80 and port 81, including sensor failure. Successful port 80 registration preserves `/`, `/capture`, `/off` GET, `/off` POST, then adds `/health` GET and `/reset` POST in that order. Version 1 failed server startup still records both server attempts without routes; disabled builds still produce zero SDK events. Preserve boot bool/detected/online/frame assertions and the separate fake-app ordering test unchanged. | acceptance: exact legacy sequences pass current main for all six camera/no-camera and success/sensor-fail/server-fail combinations; exact version 1 sequences exercise actual changed production source once T19a lands; no test-only startup suppression. T19a-owned tests supply cooldown/reset/resource fault coverage. | dependency impact: T19a affected implementation paused until migration is landed on main; no new prerequisite card requested. | resolution commit: pending.

## Handoff Notes

- Done: Read assignment, current source, frozen camera/gate interfaces, boundary report and D042 characterization. Confirmed camera::boot is sufficient; no app composition edit required. Committed REQ-T19a-1 before behavior implementation.
- Next: Integrator assigns exact fixture migration to contracts, lands it, rebases this branch, and records resolution SHA; then resume T19a implementation and full checks.
- Gotchas: Shared test cannot be edited here or bypassed. No implementation/tests/builds run yet; no physical claims. Author QUIESCENT pending shared migration.
- Branch state: `task/T19a` in `/Users/gbernal/dev/RRV2-T19a`, base main `a5b7961a114f1ae17f1eada0c41ab23607c16d18`; last coordination commit `a54c019`; no implementation commit, no intended dirty/untracked files after this request commit. Outstanding REQ-T19a-1.

## Integrator request resolution

- Shared compatibility request resolved on main `5cd0f24029b7e2b97daa4d58dd94d00b2c68d52c` (T03b). Author was explicitly quiescent; branch rebased onto coordination `728010d`. Resume assigned implementation, exercise the new feature-specific adapter paths, and replace stale handoff next/state notes before review.
