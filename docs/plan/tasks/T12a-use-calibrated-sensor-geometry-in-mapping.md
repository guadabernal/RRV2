# T12a – Use calibrated sensor geometry in mapping

Status: done | Lane: mapping | Branch: task/T12a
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

- REQ-T12a-1 | target owner: contracts existing T21b (integrator assigned exact amendment on main c6d7c51) | exact path: `host/tests/foundation/test_phase0_boundaries.py`, `test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims` | Reason: full regression's sole failure rejects T21b's already approved exact `host/rrv2/transport/server.py` grant as a network path. | Proposed interface/change: provider recognizes only that approved exact temporary grant while preserving all other lane/path assertions; no T12a edit permission requested. | Acceptance: provider passes independently on main, then rebased T12a full suite and all gates pass unchanged. | Dependency impact: full-regression prerequisite on existing T21b provider only; geometry implementation complete, no new card/split. | Resolution SHA: c32478e195de7fb4cda435ebf146d08635930c08 (independently verified T21b provider merge; exact exception retains all other lane/shim assertions).

Optional follow-up for QUESTIONS: retire explicitly labelled legacy-unverified runtime/replay geometry through a later caller/fixture migration; do not reinterpret a legacy calibrated flag as measured extrinsics. Integrator approved retaining this compatibility mode while requiring strict snapshot-bound geometry and no configured-to-legacy fallback.

## Handoff Notes

- Done: Minimum complete T12a acceptance is implemented and verified after provider rebase. Immutable per-sensor quaternion/translation, signed grid/FOV/range projection and rotated-ray floor filtering are separate from accumulation. Active configuration prepares replacement map/path before pointer publication; staged/missing configured states do not enable live mapping, reset retains geometry and carry requires equal identity/hash/revision/epoch. Explicitly labelled legacy compatibility and all historical assertions remain. **Exact full suite: 992 passed, 16 warnings, 192.86s**, including61 new geometry tests. **All12 firmware builds SUCCESS, 122.850s**. **Coordination30 passed, 48.452s**. Ownership7 paths and diff checks pass. REQ1 resolved; no blockers.
- Next: Integrator independently reviews/rebases/retests and merges T12a, then marks done and releases mapping ownership. Author submits review only. T20a remains quiescent for its separate integration; this turn made no changes there.
- Gotchas: Pure projection can evaluate complete staged synthetic documents offline; live MappingState requires an active snapshot and does not infer physical calibration. Base z=0 is the documented planar floor assumption, with terrain/tilt and real sensor mounting unmeasured. Legacy-unverified is the integrator-approved compatibility path, never snapshot calibration fallback; its eventual retirement is the optional follow-up above. No shared tests/implementation were edited. Local plan validator reports only expected T12a ROADMAP/card status mismatch (base ledger blocked, author review); synchronized ledger validation belongs to integrator.
- Branch state: `task/T12a`, `/Users/gbernal/dev/RRV2-T12a`, rebased base main `e4d5fbad59ee791b57345b63426bce9f8571f764`; implementation `d05ac2e55c6d081a92c3bd1c81f61bfc05466c15`, provider annotation `c5d80e3ab32d72e1ea8d34a97fcf54c2f8b87d7d`, followed by this final review handoff. Intended clean tree after commit; no dirty/untracked intended files, unresolved requests or author processes. Author **QUIESCENT** for integration.

Final commands/evidence: isolated uv Python3.12.13 environment, rechecked current declared dependencies via `/Users/gbernal/.local/bin/uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`; Nodev26.5.0 available per current AGENTS. Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`:992 passed/16 warnings, `/tmp/rrv2-t12a-final-pytest.log`. Private-header absence confirmed before exact non-operational AGENTS credentials and `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`:12 SUCCESS, `/tmp/rrv2-t12a-final-build.log`. `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`:30 passed, `/tmp/rrv2-t12a-final-coordination.log`. `scripts/agent/check-ownership.sh T12a` and `git diff --check`:pass. Earlier pre-provider846-pass/1-failure run is superseded by this full passing regression. No secrets read/copied, hardware upload or physical validation.

## Provider resolution

REQ-T12a-1 resolved by independently verified T21b merge `c32478e195de7fb4cda435ebf146d08635930c08`. The shared ownership characterization recognizes exactly its serialized transport query grant and retains generic lane/shim rejection. Integrator rebased onto `e4d5fbad59ee791b57345b63426bce9f8571f764`; final author gates above passed on that source with the existing geometry implementation retained.

## Integrator acceptance

- Accepted source `0b2b50620d6e19e2c1cdd75b42e810689d077136`; tested main `27a54597038a70d3d06e2b0c7a53c63c1ef09a76`; merge `9d30201e43322241e6c7a59084b1041480ff0e3a`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T12a.json`. Physical evidence remains pending where applicable.
