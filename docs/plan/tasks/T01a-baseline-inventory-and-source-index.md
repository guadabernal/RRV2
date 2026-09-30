# T01a – Baseline inventory and source index

Status: done | Lane: foundation | Branch: task/T01a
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

- No unresolved implementation requests or environmental blockers.
- Coordination-check caveat resolved by integrator main commit `f0cf96116fcf76f652412591f359dfcdcaa100db`: task-local ROADMAP/card divergence is expected; coordination tests now normalize disposable setup fixtures. Integrator reports all 23 tests and synchronized plan validation passing. T01a changed no coordination files.
- Pending human evidence (not a software-card blocker): deployed image/source hashes and immutable calibration revisions for all four robots; whether recorded robot 3 encoder failure, robot 2/3 IMU mounting issues and CAM camera failure have since changed. Collect through the integrator's QUESTIONS.md; no hardware action was taken.

## Handoff Notes

- Done: redacted recorded-only inventory of four robots, strict offline completeness checker and six regression tests, operator evidence procedure, source-to-future-destination index, reconciled README/status/setup/protocol prose, preserved historical validation and new software baseline. Source, firmware behavior, dependency declarations and private configuration are unchanged.
- Branch state: `task/T01a` in `/Users/gbernal/dev/RRV2-T01a`; base main `511b40b77e89d777a174409349e4de9fdebedd7f`; coordination start `219bb5c`; last implementation commit `81b82acfb413b6ae2054a04eb7b5b57e760d448c`. The following handoff commit changes only this card. No rebase performed by author; integrator main is `f0cf96116fcf76f652412591f359dfcdcaa100db` at handoff.
- Tests: created isolated CPython 3.12.13 `host/.venv` with both declared requirements files. Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **66 passed, 16 warnings in 82.15 s**. Tk reports 9.0; GUI not launched. Socket simulations worked.
- Builds: `include/robot_local.h` confirmed absent. Used exact AGENTS dummy settings; `pio run -e` each of `rrv2`, `rrv2_wt901`, `rrv2_cam`, `rrv2_cam_nocam`, `rrv2_ota`, `rrv2_wt901_ota`, `rrv2_cam_ota`, `rrv2_cam_nocam_ota`, `bringup`, `conntest`, `tofinit`, `camtest`: **12/12 success, exit 0**. No upload targets. Commands, durations, versions and linker memory evidence: `docs/validation/baseline/2026-09-30.md`.
- Inventory checks: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s docs/inventory -p 'test_*.py'`: **6 passed**. Normal checker exit 0 with eight explicit unknowns; `--require-known` intentionally exit 1, zero structural errors/eight unknowns. Unknown revisions are not inferred from dates or calibrated flags.
- Coordination: task-local validator failed with expected `ROADMAP/card metadata mismatch: T01a`; local coordination suite had 3 failures/1 error across 23 tests due to task-state fixture assumptions. Integrator resolution above is recorded separately; author does not claim these task-local checks passed. `scripts/agent/check-ownership.sh T01a` and `git diff --check` passed, with final handoff commit ownership rerun required below.
- State: all intended changes committed; no intended dirty/untracked files. Ignored `host/.venv` and `.pio` contain local test/build products. Per-build temporary logs are `/tmp/rrv2-t01a-<env>.log` and are not deliverables. Private secrets were neither opened nor copied.
- Gotchas: physical outcomes remain unvalidated. Extraction must preserve the existing exploration resumption, 1500 ms ACK/queue bounds, 350 ms state freshness, motor leases, camera initialization gating and sensor scheduling. All SOURCE-MAP destinations are explicitly planned, not implemented by T01a.
- Next: author is quiescent after submission. Integrator reviews, rebases onto main, reruns the exact host suite/all twelve builds/ownership and synchronized coordination checks, then merges and sets done. No successor task has been started.

- Review correction attempt 1: restored the required `Branch state` handoff label and clarified the robot 1 README row to show only the recorded WT901 deployment; the row already selected `rrv2_wt901` / `rrv2_wt901_ota`, and retained BNO085 compatibility remains in the firmware-environment table. Integrator rebased this branch onto main `ea29ad2`; rebased implementation commit is `3fbc8ec`, prior handoff `6cff0d0`. No product source changed. Correction checks: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'` passed all **23 tests in 6.424 s**; ownership and `git diff --check` passed. Current merge base is `ea29ad2d55770e315e521483cf0490d6ab0db89a`. All intended changes are committed, with no dirty/untracked intended files; author is quiescent again after this correction submission. Integrator owns the independent product gate.

## Integrator acceptance

- Accepted source commit: `51c11bdd67b8f689ecd4f1ab9c44de899b5d0715`; tested against main `ea29ad2d55770e315e521483cf0490d6ab0db89a`; merge `0d4a277fcfb4d98ae07a3eb3b37c63377ab83803`.
- Author quiesced; integrator reviewed scope/acceptance and rebased before independent testing. Full host suite and all twelve firmware environments passed (commands in AGENTS.md); ownership check passed and worktree was clean.
- Integration gate detail: `docs/plan/integration/T01a.json`. Physical outcomes remain pending where tagged human-in-loop.
- Next: task complete; successor eligibility is recorded in ROADMAP.
