# T02h – Add firmware lifecycle extension hooks

Status: done | Lane: foundation | Branch: task/T02h
Depends on: T21a
Original task: 2

Owns (may edit):
- `src/app/**`
- `include/camera/camera_stream.h`
- `src/camera/camera_stream.cpp`
- `include/estimation/service.h`
- `src/estimation/service.cpp`
- `include/navigation/service.h`
- `src/navigation/service.cpp`
- `platformio.ini`
- `host/tests/foundation/test_firmware_adapters.py`
- `host/tests/foundation/test_firmware_lifecycle_seams.py`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02h-add-firmware-lifecycle-extension-hooks.md`
- `docs/plan/decisions/T02h/DECISIONS.md`

Reads (context only):
- `docs/plan/ROADMAP.md`
- `docs/plan/DECISIONS.md`
- `docs/plan/INTEGRATION.md`
- `docs/plan/BOUNDARIES.md`
- `docs/plan/SOURCE-MAP.md`
- `contracts/interfaces/gate-adapters.md`
- `contracts/interfaces/types.md`
- `contracts/protocol/fleet-v2.md`

Must not edit:
- AGENTS.md
- docs/plan/ROADMAP.md
- docs/plan/DECISIONS.md
- docs/plan/INTEGRATION.md
- scripts/agent/**
- .codex/**
- contracts/**
- include/robot_local.h
- configs/fleet.local.json
- Other task cards/decision inboxes and all paths outside Owns. Request contract amendments from the integrator; do not silently redesign T21a.

Goal: Establish the firmware lifecycle hooks identified by T21a without activating recovery, estimation, navigation, or new control policy. Keep the final gate small by verifying these concrete owner-local seams before host and protocol wiring.

Baseline findings (current extraction snapshot `de7fd71`; historical baseline remains `c40581c`):
- At de7fd71, src/app/runtime.cpp:32 starts the camera server only after begin succeeds; moving that branch to bool camera::boot() lets T19a change its own startup policy later without editing app code.
- At de7fd71, src/app/runtime.cpp:62 owns loop ordering; platformio.ini production source discovery includes app/control/network/sensors/camera/protocol but no future estimation/navigation modules. Existing native test host/tests/foundation/test_firmware_adapters.py asserts startup, failed camera, loop and USB ordering.

Acceptance criteria:
- Implement camera::boot exactly as begin → startServer only on success → return success; retain original app success/failure log messages and camera-disabled behavior.
- Add inert estimation/navigation begin/service adapters and source discovery in all production/OTA variants; preserve diagnostic source filters, existing order, timeouts and hardware effects. Default hooks allocate no memory and start no work.
- Extend native fake-service tests to prove setup/loop hooks are reachable and camera failure/success behavior, USB behavior and call ordering remain unchanged. Existing assertions must retain their behavioral meaning.
- Update SOURCE-MAP with exact hook paths, signatures, owner and future activation cards; document that no local mapping/navigation/recovery is active.
- Run exact full host pytest and all twelve firmware builds from AGENTS.md; record results and meaningful new tests. `scripts/agent/check-ownership.sh T02h` must pass.
- Commit complete handoff, task-local decisions and resolved request provenance. Do not claim hardware validation.

Tags: extraction no-behavior-change foundation-scaffolding

Session boundary:
- One serial foundation worker, one card/worktree at a time. No parallel lanes until T02g is done. Aim for one coherent mechanism; if implementation exceeds roughly 600 production lines changed or needs outside paths, stop affected work with a proposed split/request.

## Blocked / Requests

- No unresolved request at creation. This card resolves a missing Phase 0 seam identified by T21a. New requests use REQ-T02h-N with exact paths, owner, interface, reason, acceptance and dependency impact.

## Handoff Notes

- Done: Implemented out-of-line `camera::boot()` with unchanged begin →
  success-only server startup → bool result. App keeps its camera guard and exact
  success/failure logs. Added empty estimation/navigation begin/service modules,
  called after existing setup and after acquisition in estimator-then-navigation
  order. Production discovery includes both directories for all eight inherited
  production/OTA environments; diagnostic filters are unchanged. SOURCE-MAP and
  task-local proposals T02h-D1–D3 document ownership and future activation.
- Done: Native composition tests preserve USB and prior setup/loop assertions
  while proving the owner hooks are reached. New tests compile the real camera
  source for enabled/disabled builds, sensor success/failure and HTTP startup
  failure; real inert modules link without hardware libraries and trap C++ heap
  allocation. No robot, physical camera, upload or motion operation occurred.
- Next: Integrator independently reviews, rebases onto current main, reruns exact
  host suite/all twelve builds/ownership, validates synchronized planning state,
  then merges if accepted. T02i must wait for T02h done on main. Author is
  quiescent after the handoff commit; no unresolved requests.
- Gotchas: Camera boot still returns detection success if HTTP startup fails;
  absent camera still prevents server startup. Defaults activate no new recovery,
  estimator, navigation, mapping, queue or task. Under D042 the shared foundation
  camera characterizations require an approved capability-aware contracts-owned
  migration when T19a intentionally changes startup behavior. T02g must track
  that dependency; baseline assertions must not be silently waived.
- Branch state: `task/T02h`, assigned worktree `/Users/gbernal/dev/RRV2-T02h`;
  base main `0abfc223890e0c248cbfd46bcf329a32d66a287b`; last implementation commit
  `bb8cdeccd3c3154c64b97d7e9f146860a10a89a8`. At handoff preparation only this
  card is dirty; this handoff commit leaves no tracked changes or untracked
  intended files. Ignored local `host/.venv` and `.pio` are build/test outputs;
  temporary build logs are `/tmp/T02h-build-<environment>.log`. No secrets were
  read/copied; `test ! -e include/robot_local.h` passed before all builds.

Commands and outcomes (2026-09-30, assigned worktree root):

- `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv` and
  `/Users/gbernal/.local/bin/uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`:
  PASS; isolated Python 3.12.13 environment, declared dependencies installed.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/foundation/test_firmware_adapters.py host/tests/foundation/test_firmware_lifecycle_seams.py`:
  PASS, 45 tests in 3.50 s.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`:
  PASS, **331 passed, 16 warnings in 92.93 s**.
- Exported `RRV2_OTA_PASSWORD=rrv2-build-check-only` and
  `PLATFORMIO_BUILD_FLAGS='-DRRV2_WIFI_SSID=\"rrv2-build-check\" -DRRV2_FLEET_TOKEN=\"00000000000000000000000000000000\" -DRRV2_OTA_PASSWORD=\"rrv2-build-check-only\"'`.
  `pio run -e rrv2`, `pio run -e rrv2_wt901`, `pio run -e rrv2_cam`,
  `pio run -e rrv2_cam_nocam`, `pio run -e rrv2_ota`,
  `pio run -e rrv2_wt901_ota`, `pio run -e rrv2_cam_ota`,
  `pio run -e rrv2_cam_nocam_ota`, `pio run -e bringup`,
  `pio run -e conntest`, `pio run -e tofinit`, `pio run -e camtest`:
  **all twelve PASS**, build only, no upload target.
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`:
  PASS, 23 tests.
- `scripts/agent/check-ownership.sh T02h`: PASS, 13 paths within main Owns.
- `git diff --check`: PASS.
- `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py`:
  exit 1, `ERROR: ROADMAP/card metadata mismatch: T02h`. Expected local
  coordination difference: assigned branch retains ROADMAP ready while its card
  progresses to review. ROADMAP is integrator-owned; synchronized-tree validator
  remains the integrator's required check, not an author-claimed pass.

## Integrator acceptance

- Accepted source commit: `3e0de5375c58a2b607f51f1409b4e0efc03c2dc0`; tested against main `0b616d538c1adfa9ca9bde9e54dd370fe30f5066`; merge `3c593a5be585dd3822d0d1b498c8ca8b4da7bb97`.
- Author quiesced; integrator reviewed scope/acceptance and rebased before independent testing. Full host suite and all twelve firmware environments passed (commands in AGENTS.md); ownership check passed and worktree was clean.
- Integration gate detail: `docs/plan/integration/T02h.json`. Physical outcomes remain pending where tagged human-in-loop.
- Next: task complete; successor eligibility is recorded in ROADMAP.

- Independent acceptance: reviewed all production edits and existing/new native tests; production camera boot is tested separately from composition fakes for enabled/disabled, sensor failure and HTTP failure cases. Existing ordering and diagnostic filters remain unchanged. Rebased host suite **331 passed,16 warnings**, all12 builds/ownership passed. No failed-review correction.
