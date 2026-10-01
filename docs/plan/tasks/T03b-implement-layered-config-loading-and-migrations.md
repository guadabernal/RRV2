# T03b – Implement layered config loading and migrations

Status: done | Lane: contracts | Branch: task/T03b
Depends on: T02g
Original task: 3

Owns (may edit):
- `host/rrv2/config/**`
- `configs/hardware/**`
- `configs/robots/examples/**`
- `configs/experiments/examples/**`
- `host/tests/contracts/test_config_loader.py`
- `host/tests/foundation/test_native_network_binding.py`
- `host/tests/foundation/test_firmware_lifecycle_seams.py`
- `docs/plan/tasks/T03b-implement-layered-config-loading-and-migrations.md`
- `docs/plan/decisions/T03b/DECISIONS.md`

Reads (context only):
- `contracts/config/`
- `contracts/interfaces/config.md`
- `host/rrv2/config/`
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
- Anything not explicitly listed in Owns, including parents' `__init__.py` files outside the owned subtree.

Goal: Implement the agreed precedence, validation, canonical hash, and legacy fleet JSON migration. Return immutable resolved configuration with subsystem calibration status.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original load_profiles at fleet_server.py:33 only accepts a robots object; Profile at fleet_navigation.py:17 mixes geometry, control, sensor selection, and display fields.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add tests for precedence, no mutation of source layers, deterministic hashes, rejected invalid overrides, and legacy migration.
- Resolve REQ-T06a-1 with additive fake Wi-Fi event/reset/minimum-heap/FreeRTOS adapters and discovery/linkage of network-owned diagnostic sources when present; preserve all 22 actual-network scenarios, stack and allocation checks. The change must pass before diagnostics exists and after T06a lands.
- Migrate the real-camera shared startup characterization using an explicit camera-owned lifecycle capability: retain exact legacy assertions before activation and require control HTTP startup despite failed sensor initialization after activation. Extend only necessary fake SDK adapters; preserve detection/sleep/no-camera/server-error coverage. Coordinate the precise contract with T19a and record its request.
- Fail closed for incompatible hardware/calibration while permitting read-only telemetry.
- Expose the resolved snapshot through the agreed interface without changing network or mapping files.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T03b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- Integrator scope amendment: this existing contracts card owns the two exact shared characterization files above to unblock priority network/camera work; no new prerequisite card is created. Test-only compatibility must land independently of feature implementations.
- No unresolved T03b requests. Exact shared-test scope was granted on main `e8bacf61d540b90c3a06a5e14cdbd570339cb10d`.
- REQ-T06a-1 (network-owned card) and REQ-T19a-1 (camera-owned card, request `28bd055`) compatibility implementations are in `2558e2faeaa520ed965c01fb81e4e96123b8acd6`. They pass independently before either feature exists. Integrator records the eventual main merge SHA in those quiescent cards before resuming their authors; T03b never edits them.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Implemented strict bounded UTF-8 JSON parsing; explicit versioned fleet manifest loading; exact-source-reference hardware→robot→experiment resolution; whole-array and atomic radio/evidence replacement; canonical bytes/hash and immutable source provenance; transactional source-revision catalog; namespaced evidence status; fixed variant-specific ToF wire slots. `load_profiles` reaches `runtime.snapshot_for` and the existing pre-owner Session binding. Layered candidates remain read-only with epoch zero, including claimed validated evidence and observed manifest mismatch. Explicit legacy migration maps all Profile fields into a clearly incomplete draft, reports missing physical calibration, and preserves camera_url through the legacy Profile client adapter. Existing flat fleet behavior and all synthetic unvalidated examples remain compatible. Shared native SDK additions and capability-selected exact camera characterization satisfy the two granted compatibility requests without activating their features.
- Next: Integrator independently reviews/rebases/reruns the required gate, merges T03b, records main resolution SHAs for REQ-T06a-1/REQ-T19a-1, and resumes those owners. No further author implementation remains. T04a/T04b own device transaction/verified activation; no physical validation is claimed.
- Gotchas: Reuse the same ConfigLoader across reloads to enforce source-revision immutability; isolated loaders intentionally have isolated catalogs. Retain Resolution.sources with snapshot bytes for audit. The loader fleet envelope is documented in `host/rrv2/config/README.md`, not a fifth frozen physical schema kind. Incomplete migration drafts deliberately fail robot schema validation until the missing revision/evidence/footprint/sensor models/transforms are supplied; their telemetry profiles are disarmed. All loaded layered profiles stay calibrated=False because declared evidence is not authenticated device activation. T06a/T19a must exercise their feature-specific branches after integration; legacy exact assertions remain enabled now. Optional follow-ups: none beyond already assigned activation and physical qualification cards.
- Branch state: `/Users/gbernal/dev/RRV2-T03b`, `task/T03b`; base main `e8bacf61d540b90c3a06a5e14cdbd570339cb10d`; last implementation commit `2558e2faeaa520ed965c01fb81e4e96123b8acd6`. This handoff is a separate coordination commit. All intended files committed; no dirty/untracked intended files after commit; only ignored isolated environment/build outputs remain. No own requests or environmental blockers. Author QUIESCENT after final submission.

Validation (worktree root, Python3.12.13):

- Environment: `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv`; `/Users/gbernal/.local/bin/uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt` succeeded, isolated to this worktree.
- Exact final host regression: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **597 passed,16 warnings**,91.32s; log `/tmp/rrv2-t03b-tests.log`. Includes45 new configuration tests and all552 baseline cases. Earlier full run before the last edge regression passed596/16 warnings; one focused new test initially misspelled MissionControl's class name and was corrected (no product test failure hidden).
- Focused loader suite: same pytest flags with `host/tests/contracts/test_config_loader.py`: **45 passed**. Real Session pre-owner snapshot identity, motion-admission rejection, read-only incomplete migration, fixed byte fixtures, immutable sources, precedence, invalid overrides, bounded parsing, normalized identity duplicates, revision conflicts and wire-slot/evidence edge cases are covered.
- Focused shared compatibility: same pytest flags with `host/tests/foundation/test_native_network_binding.py host/tests/foundation/test_firmware_lifecycle_seams.py`: **29 passed**. All22 actual-network scenarios retain sanitizer, stack and allocator checks; all6 camera/no-camera startup cases retain exact legacy events and C++ return/detection/sleep/frame assertions.
- Confirmed private header absence with `test ! -e include/robot_local.h`; never read/copied it or fleet-local secrets. Build environment: `RRV2_OTA_PASSWORD=rrv2-build-check-only`; `PLATFORMIO_BUILD_FLAGS='-DRRV2_WIFI_SSID=\"rrv2-build-check\" -DRRV2_FLEET_TOKEN=\"00000000000000000000000000000000\" -DRRV2_OTA_PASSWORD=\"rrv2-build-check-only\"'`.
- `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`: **all12 SUCCESS**,72.640s; log `/tmp/rrv2-t03b-builds.log`. Build-only, no uploads or hardware operations.
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **30 passed**,28.358s.
- `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py`: passed67 cards, DAG/metadata/acceptance and all21 zero-overlap lane pairs before branch-local review status (ROADMAP remains integrator-owned).
- `scripts/agent/check-ownership.sh T03b` and `git diff --check`: passed. Decision inbox committed with implementation; final ownership/clean-tree checks repeated after handoff.

## Integrator acceptance

- Accepted source `a00195b62dd97b1b221809a07dabca31d191dfca`; tested main `7fb00fe23fbd54c4313137f916d3b20dfb0c097c`; merge `5cd0f24029b7e2b97daa4d58dd94d00b2c68d52c`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T03b.json`. Physical evidence remains pending where applicable.
