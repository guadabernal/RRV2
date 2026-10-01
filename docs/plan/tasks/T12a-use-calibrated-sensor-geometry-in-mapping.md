# T12a – Use calibrated sensor geometry in mapping

Status: in-progress | Lane: mapping | Branch: task/T12a
Depends on: T02g, T03b
Original task: 12

Owns (may edit):
- `host/rrv2/mapping/**`
- `host/tests/mapping/test_geometry.py`
- `docs/plan/tasks/T12a-use-calibrated-sensor-geometry-in-mapping.md`
- `docs/plan/decisions/T12a/DECISIONS.md`

Reads (context only):
- `host/rrv2/mapping/live_map.py`
- `host/rrv2/mapping/`
- `contracts/config/`
- `contracts/interfaces/`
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

Goal: Apply calibrated extrinsics, grid orientation, field of view, and floor filtering per sensor. Keep projection separate from map accumulation for direct geometric tests.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original SENSOR_MOUNT_DEG is A +25, B 0, C -25; MapConfig fixes radius/height and grid orientation. Robot 4 actually uses A -35 and B +35 with no center.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add synthetic ray tests for both layouts, rotated grids, sensor offsets, absent sensors, and invalid zones.
- Verify identical physical rays project consistently across different robot profiles.
- Reject missing required calibration instead of silently inheriting robot 1 geometry.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T12a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T12a-1 | target owner: contracts existing T21b (integrator assigned exact amendment on main c6d7c51) | exact path: `host/tests/foundation/test_phase0_boundaries.py`, `test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims` | Reason: full regression's sole failure rejects T21b's already approved exact `host/rrv2/transport/server.py` grant as a network path. | Proposed interface/change: provider recognizes only that approved exact temporary grant while preserving all other lane/path assertions; no T12a edit permission requested. | Acceptance: provider passes independently on main, then rebased T12a full suite and all gates pass unchanged. | Dependency impact: full-regression prerequisite on existing T21b provider only; geometry implementation complete, no new card/split. | Resolution SHA: pending provider merge; amendment c6d7c51 is authorization, not a passing provider resolution.

Optional follow-up for QUESTIONS: retire explicitly labelled legacy-unverified runtime/replay geometry through a later caller/fixture migration; do not reinterpret a legacy calibrated flag as measured extrinsics. Integrator approved retaining this compatibility mode while requiring strict snapshot-bound geometry and no configured-to-legacy fallback.

## Handoff Notes

- Done: Read AGENTS/ROADMAP/card/context/config and mapping contracts, source-map/boundaries, decisions/integration. Implemented immutable per-sensor quaternion/translation, signed grid/FOV/range projection, rotated-ray floor filtering and separate accumulation. Active snapshot binding prepares map/path replacement before pointer commit; staged/missing configured states do not enable maps, reset retains geometry and carry requires equal identity/hash/revision/epoch. Explicit legacy adapters and all prior assertions preserved. New geometry tests: 61 passed; unchanged focused lifecycle/service characterizations: 37 passed. Full suite: 846 passed, 1 failed (known REQ1 shared ownership assertion), 16 warnings, 131.12s; two additional geometry cases subsequently pass in the focused61. All12 builds pass (77.768s), coordination30 pass, ownership/diff pass.
- Next: Integrator lands T21b shared assertion provider, rebases this quiescent branch and records REQ1 resolution; rerun exact full regression/all12/ownership and update review only when green. T20a remains separately clean/quiescent at 1e2d60f; on serialized reassignment its page still needs bounded cooldown probes replacing permanent five-failure stop, per integrator review.
- Gotchas: Pure projection may evaluate complete staged synthetic documents offline, but live MappingState requires active snapshot and never infers physical validation. Base z=0 is the existing planar floor assumption; terrain/tilt/physical mounting evidence remains unmeasured. Legacy-unverified is an explicit compatibility mode approved by integrator, not snapshot calibration fallback. No outside implementation edits. Local plan validator reports expected ROADMAP/card T12a status mismatch (branch in-progress while base ledger ready); only integrator updates synchronized ledger.
- Branch state: `task/T12a`, `/Users/gbernal/dev/RRV2-T12a`, base main `6c2d9b5fecd7a93164e984d781f75c22ff5f591b`; implementation `2b9d1baa6b2e551ecc312003207195d7856ae7af`, followed by this committed dependency handoff. Intended clean tree, no untracked intended files or author processes after commit. Outstanding REQ1 only. Author QUIESCENT; blocked, not review.

Validation commands/evidence: isolated `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv` (Python3.12.13), followed by uv pip install into that environment from both repository requirement files. Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` produced the REQ1-only failure above; log `/tmp/rrv2-t12a-pytest.log`. Same flags for `host/tests/mapping/test_geometry.py`: 61 passed in 0.58s. `pio run` with all12 AGENTS environments and exact dummy credentials after private-header absence check:12 SUCCESS, log `/tmp/rrv2-t12a-build.log`. `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`:30 passed in30.932s. `scripts/agent/check-ownership.sh T12a` and `git diff --check` passed; synchronized plan validation deferred to integrator as noted. No secrets read/copied, uploads or physical tests.

## Provider resolution and resume

REQ-T12a-1 is resolved by independently verified T21b merge c32478e195de7fb4cda435ebf146d08635930c08. Exact shared ownership characterization now recognizes its serialized transport query grant and preserves generic lane/shim rejection;931 tests/all12+2opt-in builds passed. Clean rebase onto main e4d5fba completed. Repeat full author gates and submit review; no additional implementation change is presumed.
