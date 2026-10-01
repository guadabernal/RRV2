# T16a – Define goal critical-zone and readiness policy

Status: done | Lane: navigation | Branch: task/T16a
Depends on: T02g, T03b
Original task: 16

Owns (may edit):
- `host/rrv2/navigation/**`
- `host/tests/navigation/test_goal_readiness.py`
- `docs/navigation/**`
- `docs/plan/tasks/T16a-define-goal-critical-zone-and-readiness-policy.md`
- `docs/plan/decisions/T16a/DECISIONS.md`

Reads (context only):
- `contracts/interfaces/`
- `contracts/config/`
- `host/rrv2/navigation/`
- `host/rrv2/navigation/guidance.py`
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

Goal: Implement goal and critical-zone models in named frames, with readiness checks for localization, traversability, clearance, and unknown space. Use fake map queries until mapping integration is available.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original waypoint accepts a point 0.03-2 m away in local odometry and drives directly toward it; mapping percentage is not a route-safety criterion.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test missing frame, stale/uncertain localization, unknown-space policy, invalid coordinates, and critical-zone priority.
- Persist goal identity/revision without making the planner own robot transport.
- Map fixtures stay local to navigation; shared interface changes go to contracts.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T16a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T16a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: Created `task/T16a` from main `5465206ec1e8357cee1e3c885f7fb5fc3d20ffa9` at `/Users/gbernal/dev/RRV2-T16a`. Start commit contains coordination only; no implementation yet.

## Implementation handoff (2026-10-01)

- Done: Implemented immutable contract-shaped Goal/Zone models with bounded finite coordinates, simple polygon validation, named frames, nonzero monotonic revisions and deterministic critical-zone/robot priority. Added a single-owner explicit-path catalog with64 non-evicting goal IDs,32 zones and128KiB JSON; atomic file/directory-fsynced replace, same-revision idempotency/conflict checks, restart validation and fail-closed ambiguous post-rename outcomes. No automatic mission resume, transport ownership or runtime activation.
- Done: Implemented `create_planner`/set_goal/observe/readiness with shared immutable Estimate/MapQueryPort/Readiness. Gates include active matching calibrated config, ready/fresh bounded localization, explicit acquisition-age evidence, named odometry/reset frame, current coherent map/transform revisions, configured footprint+margin and covariance clearance, critical-zone unknown veto and explicit noncritical unknown policy. Work bounds are34 regions/65536 total cells, each at most256x256. Conservative bounding boxes check endpoints and critical zones; no path through intervening space is certified and plan remains UNSUPPORTED for T16b.
- Done:62 owned tests cover malformed coordinates/polygons, immutable records, critical priorities without collision override, missing/world frame, stale/reset/session identity, correlated covariance, unknown timing versus fresh receipt, map/provider failures and reentrancy, revision/transform changes, conservative clearance/unknown rules, storage retries/restart/caps/corruption and injected failures before/after replacement. All map fixtures and synthetic alignment evidence remain local to navigation tests. No physical evidence claimed.
- Next: Integrator reviews and independently rebases/gates this completed T16a before merge. T16b may consume this owner API when T15c supplies real numeric maps; existing estimation/coordinator work must supply boot/generation-fenced acquisition-age conversion before real readiness activation. T16a uses explicit synthetic evidence for tests only. No outstanding exact shared request and no new card required.
- Gotchas: Arrival time plus Stamp.uncertainty_us is not an acquisition-age proof. Final implementation requires explicit synchronous `acquisition_age_ns(Stamp, MonoNs)->Result[U64]`, checked before/after queries; absence/unknown returns NOT_READY. Current runtime has no such provider and preserves unknown uncertainty, so it is not claimed ready. World/map goals persist but remain blocked until a public transform provider exists. Readiness never grants authority, finds a route, establishes a reservation or certifies physical calibration. Persistence is explicit offline/single-owner I/O, never a network-reader callback or concurrent-writer database.
- Branch state: `/Users/gbernal/dev/RRV2-T16a`, `task/T16a`, base main `5465206ec1e8357cee1e3c885f7fb5fc3d20ffa9`, helper start `e891c17074d79086c7e3f2987031966294390e80`, implementation `9edfed0`, final implementation/time-evidence correction `7a6d9530df5c7d2f729b8e972ccde26e33c77dc8`. T05a remains untouched in its retained blocked tree. No outstanding requests or intended untracked artifacts.
- Checks: Created isolated Python3.12.13 environment via `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv`; initial install used both declared exported requirement files. First full run (before final time-evidence correction) completed1483 passed/1 failed/16 warnings in229.35s (`/tmp/rrv2-t16a-full.log`): camera CLI subprocess --help could not import rrv2 because dependencies alone do not install the packaged project. No camera source/test change. Corrected environment with `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` (`/tmp/rrv2-t16a-sync.log`), matching accepted T21c/T20c setup and integrator AGENTS clarification238c778. Node v26.5.0 present. Exact final suite outcome is recorded below after completion; initial setup failure is not hidden or waived.
- Checks: Final targeted command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/navigation/test_goal_readiness.py`:62 passed in0.41s (`/tmp/rrv2-t16a-targeted.log`). `include/robot_local.h` absent; all12 AGENTS dummy-credential builds passed116.060s using `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest` with exact AGENTS RRV2_OTA_PASSWORD/PLATFORMIO_BUILD_FLAGS (`/tmp/rrv2-t16a-pio.log`). The subsequent correction changes host navigation only; compiled firmware sources are identical. No upload.
- Checks: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`:30 passed44.733s (`/tmp/rrv2-t16a-coordination.log`). `scripts/agent/check-ownership.sh T16a`:6 paths within authoritative main Owns. `git diff --check`:passed. Plan validator reports only the expected task-local T16a status ahead of ROADMAP, never another waived error.

## Optional follow-ups for existing owner cards / QUESTIONS

- Real acquisition-age readiness needs the explicit bounded device↔host conversion/evidence already required by estimation/coordinator contracts. Missing conversion remains NOT_READY; preserve original Stamp fields. Existing T12b/T17a or their actual integration should request an exact public binding if needed, not invent zero uncertainty or infer transport delay from host arrival. No T16a runtime readiness claim.
- T16b owns route search and may refine conservative endpoint/critical-zone bounding-box overrejection with footprint-inflated occupancy. T15c/public transforms must precede world/map-frame admission; this catalog does not invent identity transforms. Future storage integration can move explicit offline goal saves behind the existing bounded storage owner when actual clients need asynchronous persistence.

- Checks: Final exact command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` on implementation7a6d953 with locked installed project: **1489 passed,16 warnings in160.13s** (`/tmp/rrv2-t16a-final-full.log`). This successful complete rerun supersedes the documented initial setup failure. All task tool sessions have exited; full suite, twelve firmware builds, coordination and ownership/diff pass. Status is review for integrator acceptance, never done.
- Branch state: This final documentation commit leaves the tree clean with no intended untracked files and no outstanding requests. Author explicitly **QUIESCENT** for integrator review/rebase/gate. No T05a or foreign worktree files were edited.

## Stream/time ordering correction handoff (2026-10-01)

- Done: Final read-only integration review found a real ordering defect after the earlier automated gate passed: acquisition counters are per stream, while the first planner compared all IDs globally. Actual T12b estimator outputs were read as context only; no unmerged code/API was imported or changed. Corrected owned Planner.observe to retain exactly two STATE/IMU replay slots and an independent acquisition-time publication fence. Newer IMU IDs may be lower than/equal to STATE IDs; older high-ID cross-stream input cannot replace pose. Equal device timestamps across streams are conservatively stale without consuming the attempted stream ID.
- Done: Same-stream latest exact replay is idempotent without republishing old status/pose; changed content conflicts and older ID/time is stale. New odometry epoch immediately clears readiness and rejects subsequent older origins, including when new-epoch time is missing, older or tied. Boot-scoped time/replay floors survive reset. Unknown acquisition time returns NOT_READY and clears current evidence without substituting receipt time; exact replay cannot restore it. Replacement identity still retires the planner until reconstruction, and unknown stream names cannot grow retention. Independent acquisition-age proof remains necessary for readiness.
- Done: Added ten independent public-Estimate cases (72 navigation tests total): STATE100→newer IMU2/equal100→STATE101, replay from the other stream without status regression, old high-ID input without poisoning its stream's next valid ID, per-stream conflict/ID/time checks, strict same-time policy, reset floor before unknown/stale timing, and missing acquisition time. Existing tests now advance synthetic acquisition time when they advance IDs, preserving their prior rejection/readiness expectations and synthetic clock evidence.
- Next: Await final exact-source full suite below, then integrator independently reviews/rebases/gates and merges. No shared contract amendment, new card, runtime binding or physical validation is part of this correction. All prior mapping/frame/conversion activation limitations remain documented and unchanged.
- Gotchas: Admitting a newer IMU Estimate marked uncertain conservatively blocks readiness until a later ready Estimate; admission is not localization-quality certification. Comparing device acquisition microseconds for ordering uses one retained identity/boot and never compares them directly to host clocks. Equal-time ambiguity is rejected, not resolved by arrival order or guessed sensor priority.
- Branch state: Integrator-rebased base `e07f6385cd63936da7569bd0328223aa1133638f`, resumed clean review checkpoint `6eae75a9661278295f29cbdb7f26fa01a0acf779`, latest implementation `2e95fa7e2519c0c5c3716e5387e533b291bc4f78` on `task/T16a` in `/Users/gbernal/dev/RRV2-T16a`. Root correction assignment recorded main9de1551; no author rebase/merge or foreign-path edit. No outstanding requests.
- Checks: Refreshed this worktree's own installed project and dependencies with `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` (`/tmp/rrv2-t16a-ordering-sync.log`). Focused exact flags targeting `host/tests/navigation/test_goal_readiness.py`:72 passed in0.38s (`/tmp/rrv2-t16a-ordering-targeted.log`). Private header absent; all12 exact AGENTS dummy-credential environments built again after correction in16.331s (`/tmp/rrv2-t16a-ordering-pio.log`), no upload. Coordination unittest command:30 passed22.013s (`/tmp/rrv2-t16a-ordering-coordination.log`). Ownership:6 paths within current main Owns; diff check passed.

- Checks: Final exact command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **1499 passed,16 warnings in163.14s**, implementation2e95fa7 (`/tmp/rrv2-t16a-ordering-full.log`). All requested post-correction gates pass. All task tool sessions exited.
- Next: Submitted review for integrator's independent correction review/rebase/gate; no implementation work remains within this card's acceptance. Previous await-final-suite wording above is superseded by the passing result.
- Branch state: Final handoff commit leaves clean tracked/untracked state, no outstanding requests and no running tools. Status review, never done. Author explicitly **QUIESCENT**; no T05a/other-lane changes, merges, hardware operations or secrets access.

## Integrator acceptance

- Accepted source `8100528645f638e16a6ade6416ede19fa60ee798`; tested main `a5182b0c4dc4c9602f26a5687c0c57c7a6e7c837`; merge `40d5d549d89c23729672fdbd9262582b883a9a16`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T16a.json`. Physical evidence remains pending where applicable.
