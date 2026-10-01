# T19b – Protect camera buffer ownership during shutdown

Status: done | Lane: camera | Branch: task/T19b
Depends on: T19a
Original task: 19

Owns (may edit):
- `src/camera/**`
- `include/camera/**`
- `host/tests/camera/test_buffer_ownership.py`
- `host/tests/camera/buffer_harness.cpp`
- `host/tests/camera/test_lifecycle.py`
- `docs/camera/lifecycle.md`
- `docs/plan/tasks/T19b-protect-camera-buffer-ownership-during-shutdown.md`
- `docs/plan/decisions/T19b/DECISIONS.md`

Reads (context only):
- `src/camera/`
- `contracts/interfaces/`
- `src/camera/camera_stream.cpp`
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

Goal: Give capture buffers one explicit owner and bounded handoff to delivery. Serialize deinit/reinit with outstanding frames without holding a sensor lock across network sends.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original grab releases camLock before returning a framebuffer to HTTP send; /off can call sleepSensor/deinit while that buffer is outstanding.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test pause, idle timeout, send failure, disconnect, and reinit interleavings with outstanding buffers.
- Assert each frame returned exactly once and no deinit while borrowed driver data is in use.
- Preserve T19a idle timing: time since frame return controls idle shutdown; explicit requestOff/pause queues bounded drain. Prior lifecycle test changes are additive SDK metadata/time adapters only; preserve every existing behavior assertion.
- Bound copies/queue memory and verify both PSRAM and no-PSRAM configurations compile.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T19b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T19b-1 | target owner: integrator (camera-owned historical tests/docs amendment) | exact additional Owns: `host/tests/camera/test_lifecycle.py`, `host/tests/camera/lifecycle_harness.cpp`, `docs/camera/lifecycle.md`. | Reason: actual frame lease validation requires additive SDK fields/time unavailable in T19a fake; bounded idle shutdown intentionally queues off while a frame is borrowed, whereas T19a's `borrowed-reset` expects READY after return even after 30 seconds idle. Update only the fake and explicit version-selected expectation, not remove or weaken legacy coverage. | Proposed interface: camera header defines production `RRV2_CAMERA_BUFFER_LEASE_VERSION=1`; harness preserves old READY expectation when absent and requires OFF after return when version 1 idle-off was queued. Legacy `reset()` may still reject busy; public `requestOff()` queues a drain. Fake camera_fb_t gains width, height, format, timeval timestamp; fake frame initializer supplies VGA JPEG metadata and boot time. A fake `esp_timer.h` exposes `esp_timer_get_time()` from nowMs. Update lifecycle documentation to describe the implemented lease/drain API. | Acceptance: all existing assertions remain except explicitly selected new idle drain result; all current main tests pass before activation, new buffer harness proves no deinit while borrowed and exactly one return. | Dependency impact: same card continues after exact metadata amendment lands; no new card. | Resolution SHA: 874888640d9f0331baf9ff36de1ed5b7ff2965c7, narrowed approval: only additive test_lifecycle.py SDK metadata/time and lifecycle.md; preserve idle since frame return, do not edit lifecycle_harness.cpp or add an assertion-selection macro. Original broader proposal above is superseded.
- REQ-T19b-2 | target owner: contracts (existing T04a by integrator amendment if appropriate) | exact paths: `host/tests/foundation/test_firmware_lifecycle_seams.py`, `contracts/interfaces/camera.md`. | Reason: shared camera SDK fake lacks dimensions/format/timestamp and esp_timer_get_time; native `protocol::Stamp` is valid only for connected/legacy identities, but camera operates without fleet authentication and no identity/revision binding exists. A mandatory Stamp would fabricate identity or break required standalone capture. | Proposed interface: make `FrameLease.stamp` optional until a valid immutable fleet Stamp is explicitly bound by later owner integration; add mandatory `acquired_us:DeviceUs` copied from the driver's boot-local frame timestamp, retaining id/generation/borrowed_bytes/width/height. No fabricated robot/session/boot identity and no shared type or app wiring change. Clarify native API uses existing protocol::Result with typed output `capture(uint64_t deadline_us, FrameLease& out)` and unchanged output on failure, per types.md. Shared fake gains SDK-shaped camera_fb_t fields (`width`, `height`, `format`, `timestamp`) and `esp_timer.h` whose `esp_timer_get_time()` returns 100000; all legacy/v1 boot events and assertions remain exact and unchanged, no actual capture is exercised by that fixture. | Acceptance: migration passes current main unchanged; T19b actual-source metadata/deadline tests compile, local captured frame carries truthful acquired_us and absent Stamp, and valid fleet identity is never invented. | Dependency impact: affected implementation paused until main resolution; no new prerequisite/scaffolding card requested. | Resolution SHA: c61cfa44bbbc30faf0f6de800c99ed9439949797 (accepted T04a camera contract and additive shared SDK adapter).

## Handoff Notes

- Done: Implemented one explicit driver-backed FrameLease slot shared by public capture/release and HTTP delivery, nonreused lease IDs, separate capture-observation IDs, sensor generations, checked frame metadata/driver timestamps, absent optional fleet Stamp, atomic output-on-success, queued coalescing off/pause and two-second drain timeout without reclaiming borrowed memory. Stream continuation fences its original generation so pause cannot restart capture. Snapshot uses fixed atomic32 publication with three bounded attempts and an explicit unavailable marker. Preserved all prior lifecycle assertions and idle-since-return behavior; prior test edit is only the approved additive SDK adapter. Added 68 actual-source ownership tests and updated lifecycle docs/decision inbox. Author product checks all pass; submitted review, not done.
- Next: Integrator reviews implementation `99234473eed85406070f5bff8f9a45e0ef372abb`, rebases onto current main, reruns the exact full gate and synchronized plan validator, then merges if accepted. T20a owns subsequent independent/adaptive delivery policy.
- Gotchas: Snapshot failed/generation0/last_reason busy means unavailable; other zero fields must not be interpreted as sensor observations. Frame validation checks bounded JPEG framing, not a complete JPEG decode. SDK calls are not preempted; late returned frames are rejected and returned once. Off timeout retains the active driver/buffer until its owner releases; no physical shutdown or thermal guarantee is claimed. No fleet identity is fabricated and no hardware operated. Inherited optional Q005 HTTP route-registration hardening remains out of scope. Both requests resolved with main SHAs below; no unresolved owner/contract request.
- Branch state: `task/T19b` at `/Users/gbernal/dev/RRV2-T19b`; original assignment base `10c5c256ad676e38aacaa4a8a14acd5f88138608`, rebased/resumed base main `3618ef8fcb362d7b03a9ed59702b8a5a13a13d5f`; implementation commit `99234473eed85406070f5bff8f9a45e0ef372abb`. No intended dirty/untracked files after this handoff commit; ignored local venv/build outputs only. All author test/build processes finished. Author QUIESCENT after handoff commit.

### Author verification (2026-10-01)

- Created isolated Python 3.12.13 environment with `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv`; installed declared requirements with `/Users/gbernal/.local/bin/uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`.
- Exact full command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **759 passed, 16 warnings**, 123.71 seconds. Transient log `/tmp/rrv2-t19b-pytest.log`.
- Focused same-flags run of `host/tests/camera/test_buffer_ownership.py host/tests/camera/test_lifecycle.py host/tests/foundation/test_firmware_lifecycle_seams.py`: **107 passed**, 10.02 seconds. New buffer tests contribute 68 cases: 33 scenarios each under DRAM/PSRAM ASan+UBSan, disabled build, and a ThreadSanitizer reader/writer stress run. Old camera/shared checks remain 39. Initial additive fake timestamp used a narrowing long-to-suseconds_t initializer on macOS; changed only that fake microsecond value to its bounded int representation, then all checks passed.
- Tests cover immutable borrowed metadata/bytes during off/service; pause/drain with and without an intervening service tick; stale/double/wrong releases after reinit; full counters without wrap; byte limits and malformed/late metadata returned once; unchanged failure output; all three MJPEG send-failure stages; disconnect; generation-fenced pause; busy driver/release; unavailable publication fallback that changes no lifecycle/counters; and 10,000 capture/release iterations with concurrent coherent snapshot reads.
- Confirmed private header absence with `test ! -e include/robot_local.h`, without reading/copying secrets. Build-only environment: `RRV2_OTA_PASSWORD=rrv2-build-check-only` and `PLATFORMIO_BUILD_FLAGS='-DRRV2_WIFI_SSID=\"rrv2-build-check\" -DRRV2_FLEET_TOKEN=\"00000000000000000000000000000000\" -DRRV2_OTA_PASSWORD=\"rrv2-build-check-only\"'`.
- `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`: **all 12 SUCCESS**, 78.357 seconds, no upload target. Transient log `/tmp/rrv2-t19b-firmware.log`.
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **30 passed**, 30.334 seconds.
- `scripts/agent/check-ownership.sh T19b`: **PASS**, eight changed paths within main Owns. `git diff --check`: **PASS**.
- `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py`: expected branch-local **ERROR: ROADMAP/card metadata mismatch: T19b**, because base ROADMAP retains blocked while author status advances. This is not reported as a pass; the integrator runs the synchronized plan validator per AGENTS. No product check was skipped or waived.

### Resolved request provenance

- REQ-T19b-1 resolved by main `874888640d9f0331baf9ff36de1ed5b7ff2965c7`: narrow additive `test_lifecycle.py` SDK metadata/time adapter and lifecycle documentation ownership only. No edit to `lifecycle_harness.cpp` or new assertion-selection macro.
- REQ-T19b-2 resolved by accepted T04a merge `c61cfa44bbbc30faf0f6de800c99ed9439949797`: native typed-output capture, mandatory truthful local acquisition ID/time, optional fleet Stamp and additive shared SDK fake. No shared protocol type or app wiring changes here.

## Integrator acceptance

- Accepted source `4f8d6a80c807c12e56ea2d70ad4b6de54efe1920`; tested main `f384ed2dea15582021fb3be52d827a2fb09e3fd2`; merge `7710515a16958a26f5d77dc6af48d405d4b29116`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T19b.json`. Physical evidence remains pending where applicable.
