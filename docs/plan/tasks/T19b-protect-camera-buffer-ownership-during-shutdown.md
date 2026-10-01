# T19b – Protect camera buffer ownership during shutdown

Status: in-progress | Lane: camera | Branch: task/T19b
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

- Done: Read AGENTS/ROADMAP/card, camera/types contracts, accepted decisions/integration rules/source map/boundaries, actual camera source and SDK shape. Identified mandatory standalone Stamp mismatch and exact test adapter migrations before implementation. No implementation started.
- Next: Integrator resolves exact owner amendment and contracts clarification/additive SDK adapter, rebases this quiescent branch and records main resolution SHAs; then implement one-slot generation-stamped leases, coherent snapshot, bounded queued drain and actual-source tests.
- Gotchas: Do not invent fleet identity for local camera. Do not hide SDK fields behind production test fallbacks or weaken prior lifecycle assertions. T19a's existing idle-borrowed behavior must migrate explicitly. No tests/builds or physical claims yet for T19b.
- Branch state: `task/T19b`, `/Users/gbernal/dev/RRV2-T19b`, base main `10c5c256ad676e38aacaa4a8a14acd5f88138608`; no implementation commit; intended clean tree after request commit. Outstanding REQ-T19b-1 and REQ-T19b-2. Author QUIESCENT.

Integrator resume annotation: requests resolved on main as specified above; branch rebased onto3618ef8. Original request-only handoff above is historical. Next: implement the existing acceptance criteria within the authoritative main Owns list, then replace handoff with exact implementation/check state. No new card or ownership widening authorized.
