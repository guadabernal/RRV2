# T19a – Implement recoverable camera lifecycle

Status: done | Lane: camera | Branch: task/T19a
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

- REQ-T19a-1 | target owner: contracts (integrator-approved exact scope on existing T03b) | path: `host/tests/foundation/test_firmware_lifecycle_seams.py` | D042 migration for real-camera startup characterization. Current `sensor-fail` pins absence of HTTP, contradicting required recoverable control availability. Add explicit legacy/new modes selected by the camera-owned public header's `RRV2_CAMERA_LIFECYCLE_VERSION` macro (absent means legacy; T19a will define 1 as its production lifecycle API version). Harness prints a version marker separately from SDK events; Python selects exact expected events, rejects unknown versions, and retains every legacy assertion. Version 1 boot still allocates one mutex, attempts detection, cleans failed initialization, and sleeps a successfully detected sensor before server startup; then always attempts port 80 and port 81, including sensor failure. Successful port 80 registration preserves `/`, `/capture`, `/off` GET, `/off` POST, then adds `/health` GET and `/reset` POST in that order. Version 1 failed server startup still records both server attempts without routes; disabled builds still produce zero SDK events. Preserve boot bool/detected/online/frame assertions and the separate fake-app ordering test unchanged. | acceptance: exact legacy sequences pass current main for all six camera/no-camera and success/sensor-fail/server-fail combinations; exact version 1 sequences exercise actual changed production source once T19a lands; no test-only startup suppression. T19a-owned tests supply cooldown/reset/resource fault coverage. | dependency impact: migration landed, implementation resumed; no new prerequisite card requested. | resolution commit: `5cd0f24029b7e2b97daa4d58dd94d00b2c68d52c` (T03b on main).

## Handoff Notes

- Done: Implemented OFF/INITIALIZING/READY/CAPTURING/BACKOFF/FAULT, independent control/stream startup, demand-driven sensor retries (30 seconds; five minutes after three start/heap failures), explicit reset preserving minimum retry spacing, heap admission, idempotent boot/server creation, mutex allocation retry, and atomic legacy health reads. The new reset rejects a borrowed frame; delivery returns it on all send results. Actual production source is exercised by owned fake SDK tests with ASan/UBSan. Added lifecycle documentation and T19a-D1/D2/D3 decision proposals. All required author product checks pass; submitted for integrator review, not marked done.
- Next: Integrator reviews `93daf766ea6206826cfd3c24dd6ee40ca7d40054`, rebases onto current main, reruns the exact gate and synchronized plan validator, then merges if accepted. T19b remains the owner of the public generation-stamped health/lease API and bounded drain behavior.
- Gotchas: No hardware, physical camera recovery, thermal or real fleet results claimed. Application loop never initializes the sensor on recovery; vendor driver call duration on boot/HTTP tasks is not a hard deadline. Legacy `/off` now fails busy while a frame is borrowed; later T19b owns full drain semantics. `lifecycleState()`/legacy health fields are individual atomic observations, not a coherent snapshot. Shared fixtures were untouched here; REQ-T19a-1 resolved on main `5cd0f24029b7e2b97daa4d58dd94d00b2c68d52c`. Optional follow-up for QUESTIONS: HTTP route-registration return codes retain inherited unchecked behavior; future hardening could add atomic registration failure cleanup and retry.
- Branch state: `task/T19a`, `/Users/gbernal/dev/RRV2-T19a`; original assignment base `a5b7961a114f1ae17f1eada0c41ab23607c16d18`, resumed/rebased base main `728010dc2346aca3f51cedd950d17124874e0b34`; implementation commit `93daf766ea6206826cfd3c24dd6ee40ca7d40054`. No intended dirty/untracked files after this handoff commit; ignored venv/build outputs only. No unresolved requests. Author QUIESCENT after committing this handoff.

### Author verification

- Created isolated Python 3.12.13 environment with `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv`; installed current requirements using `/Users/gbernal/.local/bin/uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **629 passed, 16 warnings**, 111.04 seconds. Log `/tmp/rrv2-t19a-pytest.log` is transient, not a task artifact.
- Focused actual-camera run of owned lifecycle tests plus shared `test_firmware_lifecycle_seams.py`: **39 passed**. Owned native harness is compiled with `-fsanitize=address,undefined -fno-omit-frame-pointer -std=c++11 -Wall -Wextra -Werror`. Initial harness compilation exposed a fake variable named `gets` colliding with libc; renamed it `frameGets`, then all final checks passed.
- Confirmed private header absent using `test ! -e include/robot_local.h`; never read or copied secrets. Set `RRV2_OTA_PASSWORD=rrv2-build-check-only` and `PLATFORMIO_BUILD_FLAGS='-DRRV2_WIFI_SSID=\"rrv2-build-check\" -DRRV2_FLEET_TOKEN=\"00000000000000000000000000000000\" -DRRV2_OTA_PASSWORD=\"rrv2-build-check-only\"'`.
- `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`: **all 12 SUCCESS**, 72.210 seconds, build only. Transient log `/tmp/rrv2-t19a-firmware.log`.
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **30 passed**, 29.015 seconds.
- `scripts/agent/check-ownership.sh T19a`: **PASS**, seven changed paths within main Owns. `git diff --check`: **PASS**.
- `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py`: expected branch-local **ERROR: ROADMAP/card metadata mismatch: T19a** because this rebased branch retains base ROADMAP blocked status while its author card advances. This is not reported as a pass; integrator runs the validator on synchronized main per AGENTS. No ownership/dependency amendment or missing product check is hidden.

## Integrator request resolution

- Shared compatibility request resolved on main `5cd0f24029b7e2b97daa4d58dd94d00b2c68d52c` (T03b). Author was explicitly quiescent; branch rebased onto coordination `728010d`. Resume assigned implementation, exercise the new feature-specific adapter paths, and replace stale handoff next/state notes before review.

## Integrator acceptance

- Accepted source `0a6631de7c04aaf75722f9cc70691e2da4142fb6`; tested main `6d348e866702deb2bbfeefe41f855a4c48172cab`; merge `29d9eac18f2a87b5f9df1b9790f82170c66492ee`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T19a.json`. Physical evidence remains pending where applicable.
