# T21c – Make packaging builds and CI reproducible

Status: done | Lane: contracts | Branch: task/T21c
Depends on: T21b
Original task: 21

Owns (may edit):
- `pyproject.toml`
- `uv.lock`
- `host/requirements.txt`
- `host/requirements-fleet.txt`
- `platformio.ini`
- `.github/workflows/**`
- `host/rrv2/runtime/**`
- `src/app/**`
- `src/main.cpp`
- `host/rrv2/__init__.py`
- `host/tests/contracts/test_packaging.py`
- `host/tests/foundation/native_network_binding.cpp`
- `host/tests/foundation/test_phase0_boundaries.py`
- `host/rrv2/config/schema.py`
- `docs/development.md`
- `contracts/interfaces/camera.md`
- `docs/plan/tasks/T21c-make-packaging-builds-and-ci-reproducible.md`
- `docs/plan/decisions/T21c/DECISIONS.md`

Reads (context only):
- `platformio.ini`
- `host/requirements.txt`
- `host/requirements-fleet.txt`
- `host/rrv2/runtime/`
- `docs/plan/INTEGRATION.md`
- `docs/plan/BOUNDARIES.md` (Phase 0 interface checklist).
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

Goal: Package the host with explicit runtime, UI, analysis, and test dependency groups and a reproducible lock. Add CI for full tests and all firmware variants, preserving launch wrappers and separate Tk constraints.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- PlatformIO pins espressif32@7.0.1 but library constraints and Python requirements float. The reviewed installation uses Arduino 2.0.17 / IDF 4.4.7; no CI or pyproject was found.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Integration correction1: extend exact shared test_phase0_boundaries.py ownership characterization for main-approved T21d transport/server.py receipt exception. Require exact card/lane/file, its T21c prerequisite and completed prior T06b owner, plus T07b depending on T21d; preserve every earlier T21b/lane/shim rejection assertion. Add synthetic negative cases for missing serialization/provider/prerequisite, other card/lane/file/directory and unrelated grants. Do not require a planned T21d to be done during this provider gate. This is a characterization update for integrator metadata43b38c6, not a product behavior change.
- Resolve REQ-T20b-1 (request0f13df69): in exact camera.md, pass immutable Identity|LegacyIdentity into CaptureClient.capture and distinguish host association from HTTP authentication. Define owner-local immutable HostCameraHealth with bounded host-only counters/times and explicit unknowns; preserve native CameraHealth/FrameLease, wire types, runtime ports and other method signatures. Specify current registry/address-generation fencing, including repeated session IDs and stale disconnects. Provider is documentation only and must pass independently; actual capture/health/replacement caller tests belong to T20b.
- Resolve REQ-T07a-1 (request310aaa1) in exact native_network_binding.cpp: explicit RRV2_NETWORK_DEADLINES_VERSION marker, absent selects exact original timing, version1 selects5s no-progress/independent configured handshake edges (fixture4567ms), unknown versions reject. Preserve every other identity/drain/storage/reconnect/policy assertion and all22 scenarios; pass independently on current main before T07a activation.
- Installed wheel must resolve bundled authoritative offline config schemas without a repository checkout; schema.py is granted only resource discovery for packaging, not validation/schema semantic changes. Test installed schema validation and headless CLI outside the source tree. Document clean locked environment commands, Node/native compiler prerequisites and supported Python/Tk constraints in docs/development.md.
- Provision and pin the Node.js test runner for T20a embedded-page fault tests (locally validated v26.5.0), expose it on PATH in clean environments/CI, and record its version. It is a test-tool prerequisite, not a product runtime dependency; missing Node must fail clearly without skipping tests.
- Add clean-environment import/CLI smoke tests and document supported Python/Tk versions.
- CI supplies non-operational credentials and runs loopback tests and the full build matrix without uploads.
- Do not upgrade firmware framework as an incidental packaging change; any shared wiring change must follow an accepted request.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T21c` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- No pending outside-path requests. Provider work for REQ-T07a-1 is implemented in rebased packaging commit `d14fee917a9812edb1309d78f7c7b3882db0ee4a` under the main grant `cc771c1b0810ad93669452e36e817fa98683c4af`; marker-absent compatibility passes independently. Integrator records the eventual main merge SHA as resolution in retained T07a before its author resumes. T07a worktree was not edited during this assignment. REQ-T20b-1 documentation provider is implemented in `b0628a9e5823305b366e5b8208890d896f6f6e9f` under exact main grant `27a54597038a70d3d06e2b0c7a53c63c1ef09a76`; integrator records its eventual provider merge SHA for T20b.

## Handoff Notes

- Done: Added installable wheel/sdist and `rrv2-fleet` CLI while retaining legacy fleet wrappers; runtime base dependencies plus explicit UI/analysis/test/firmware groups; hashed `uv.lock` and generated requirements exports. Python 3.12 compatibility, Tk 8.6+ external prerequisite and Node 26.5.0 provisioning are documented. Wheels bundle byte-identical authoritative offline schemas; source/editable validation still uses repository contracts. Installed captures default to the current working directory, checkout defaults remain unchanged. CI pins action SHAs, Python/uv/Node/PlatformIO, uses non-operational credentials, runs loopback/full tests and all twelve build-only environments. Existing espressif32 7.0.1 / Arduino 2.0.17 / IDF 4.4.7 framework artifact and SparkFun 1.0.3 are pinned, not upgraded. Added exact marker-based shared timing fixture compatibility; all 22 legacy/default binding scenarios remain exercised. Added the exact documentation-only REQ-T20b-1 provider: immutable capture identity is host registry association, not HTTP authentication; separate bounded HostCameraHealth has host-only times/counters and explicit unknowns; nonreused host address/connection generations fence stale replacement/disconnect even when wire session IDs repeat. Native CameraHealth/FrameLease and other method signatures remain unchanged. Integration correction1 adds only the exact serialized T21d transport ownership exception plus 23 synthetic cases; all original T21b and generic lane/shim assertions remain unchanged.
- Next: Integrator reviews, rebases and independently gates this branch, then merges. Resolve retained T07a request with that main merge SHA and resume its network implementation only after assignment; no T07a changes were folded into this provider. Resolve T20b’s request with the same provider merge; its worker owns actual capture/health/fencing caller implementation and tests.
- Gotchas: Hosted GitHub CI has been configured but not remotely executed/pushed. Tk display and physical hardware outcomes remain pending; local smoke is simulated loopback only. The first full author run had `930 passed, 4 errors` because the T06b native-selection fixture reuses the harness prefix and its `-Werror` detected unused global deadline constants. Moving those constants into the original harness main fixed all four errors without changing the downstream test or assertions; focused 26 scenarios and final full suite pass. Plan validator passed all 67 cards/DAG/metadata/ownership before the final branch status changed from in-progress to review; that review transition intentionally precedes main scheduling metadata, which the integrator synchronizes. No schema/wire validation semantics, firmware deadlines, control behavior, framework upgrade, private credentials or hardware operation changed.
- Branch state: `task/T21c`, worktree `/Users/gbernal/dev/RRV2-T21c`, base main `7aaa755ed2d0f94414d81553036d8377c22fbf86` (includes T20a, T04b, T12a and approved T21d metadata); last implementation commit `177a0b604be96d3b89d79079e5d6bf3f7d1ea0be`. This handoff is the only later intended change. All intended files committed; no dirty/untracked intended files or active task test/build process at submission; ignored `host/.venv` and `.pio` contain local dependencies/build output. Status review, not done. No unresolved requests.

### Exact validation

- Isolated environment: `uv venv --python 3.12 host/.venv` (via `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups` creation), CPython 3.12.13; 50 locked packages installed including declared runtime/analysis/test/firmware dependencies. `uv lock --check` passes. `node --version` = `v26.5.0`.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` → **1179 passed, 16 warnings in 140.50 s**, exit 0. Includes clean non-editable wheel installation outside source with locked runtime dependencies, valid/invalid schema checks, CLI and loopback start/close, no Tk/analysis imports, archive secret exclusion, byte-identical authoritative schemas and sdist-to-wheel content equality; all native sanitizer/stack/no-allocator checks remain active.
- Private header absence confirmed with `test ! -e include/robot_local.h` without reading it. `RRV2_OTA_PASSWORD=rrv2-build-check-only PLATFORMIO_BUILD_FLAGS='-DRRV2_WIFI_SSID=\"rrv2-build-check\" -DRRV2_FLEET_TOKEN=\"00000000000000000000000000000000\" -DRRV2_OTA_PASSWORD=\"rrv2-build-check-only\"' host/.venv/bin/pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest` → **12 succeeded in 36.173 s**, exit 0, build only.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m unittest discover -s scripts/agent -p 'test_*.py'` → **30 passed** in 20.661 s. Plan validator passed before review status transition, as recorded above.
- `scripts/agent/check-ownership.sh T21c` → **PASS, 15 changed paths within authoritative main Owns**. `git diff --check` passes; final status clean after handoff commit. No test/build session remains running.

- CI action provenance verified directly with `git ls-remote <upstream> <ref>` during implementation (not guessed): `https://github.com/actions/checkout.git refs/tags/v4` → `11d5960a326750d5838078e36cf38b85af677262`; `https://github.com/actions/setup-python.git refs/tags/v5` → `a26af69be951a213d495a4c3e4e4022e16d87065`; `https://github.com/actions/setup-node.git refs/tags/v4` → `49933ea5288caeca8642d1e84afbd3f7d6820020`; `https://github.com/astral-sh/setup-uv.git refs/tags/v6` → `d0d8abe699bfb85fec6de9f7adb5ae17292296ff`. All commands exit 0; workflow uses these immutable commit IDs. T20a and T04b are included in the current rebased branch; the final 1179-test run exercises the real Node page tests with the pinned runner.

## Integrator resume

Main27a5459 grants exact camera.md and REQ-T20b-1 acceptance before this rebase. Provider documentation only: preserve original native/host contracts except explicitly amended host capture identity and host-health distinction. Original packaging acceptance remains required. Author resumes this existing card after explicit quiescence; no new card.

## Integration correction1

Independent source9825689/base43b38c6 gate:1155pass/1fail, all12 builds/ownership passed. The sole failure is the shared ownership characterization rejecting the integrator-approved T21d transport exception introduced on main after author review. Main7aaa755 grants only test_phase0_boundaries.py compatibility/negative-case correction. Preserve existing assertions; implement the exact characterization and rerun full gates. This is the one submitted-review correction attempt. Clean provider rebase completed; no production behavior correction requested.

Correction1 completed in `177a0b604be96d3b89d79079e5d6bf3f7d1ea0be`: exact T21d/contracts/transport/server.py grant requires the unique T21c prerequisite and explicit dependency, unique completed network T06b, and unique network T07b with explicit T21d serialization. T21c/T21d need not already be done for planned metadata. Existing T21b acceptance/rejection and generic lane/shim checks were preserved; 23 new cases reject missing/duplicate/wrong prerequisites/providers/successors, absent or substring-only edges, other card/lane/file/directory, legacy shim and unrelated/additional control grants. Focused boundary suite:66 passed; final exact full suite:1179 passed/16 warnings; all12 builds,30 coordination tests, plan validation before review transition, ownership15paths and diff checks pass. No test was waived; no production source changed for the correction. Author test/build sessions have all completed and the worktree is clean after this handoff. Ready for the sole integrator's independent corrected-review gate; no main rebase or metadata widening was performed by the author.

## Integrator acceptance

- Accepted source `682187134b131278ce6ad28b0cd726fffda9a546`; tested main `e3800b7b71c05cda0917b3dece83299107f9f555`; merge `4cbb85125a25d3e9c6b50d90708d63ead4655d7a`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21c.json`. Physical evidence remains pending where applicable.
