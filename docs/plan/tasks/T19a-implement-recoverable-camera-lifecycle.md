# T19a – Implement recoverable camera lifecycle

Status: ready | Lane: camera | Branch: task/T19a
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

- None at setup. Format new requests as `REQ-T19a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T19a` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
