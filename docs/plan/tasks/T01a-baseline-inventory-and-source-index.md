# T01a – Baseline inventory and source index

Status: ready | Lane: foundation | Branch: task/T01a
Depends on: none
Original task: 1

Owns (may edit):
- `docs/inventory/**`
- `docs/plan/SOURCE-MAP.md`
- `README.md`
- `STATUS.md`
- `docs/WIFI_FLEET.md`
- `docs/FLEET_PROTOCOL.md`
- `docs/VALIDATION_WIFI_2026-09-15.md`
- `docs/validation/baseline/**`
- `docs/plan/tasks/T01a-baseline-inventory-and-source-index.md`
- `docs/plan/decisions/T01a/DECISIONS.md`

Reads (context only):
- `STATUS.md`
- `README.md`
- `platformio.ini`
- `configs/fleet.example.json`
- `docs/WIFI_FLEET.md`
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

Goal: Record the software baseline and a redacted deployment inventory from existing evidence. Separate recorded hardware observations from newly measured results; do not contact, flash, or drive robots. Create the source-to-target index used by later extraction cards.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- STATUS.md:1 records four robots, mixed deployed sleep-off firmware, robot 3 encoder failure, robot 2 IMU tilt, and robot 4 camera-free firmware. Historical validation reports 49 tests; the reviewed baseline actually has 66 passing tests.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add an inventory completeness checker/procedure covering robot identity, recorded build, board, calibration revision, sensors, and unknown values; do not copy credentials.
- Record the 66-test baseline and all build results or exact environmental blockers; reconcile stale prose without claiming physical validation.
- SOURCE-MAP.md names each future destination and notes that its implementation does not exist yet.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T01a` succeeds; handoff and task-scoped decision notes are committed.

Tags: human-in-loop documentation

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T01a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Physical outcomes remain unvalidated; tooling and procedures only.
- Branch state: `task/T01a` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
