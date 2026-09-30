# T02h – Add firmware lifecycle extension hooks

Status: in-progress | Lane: foundation | Branch: task/T02h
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

- Done: Integrator created this bounded prerequisite after the T21a adapter audit; no implementation started.
- Next: Wait for dependencies to be done on main and exclusive assignment, then implement only this card.
- Gotchas: Defaults must preserve behavior; later feature ownership is not permission to activate those features here.
- Branch state: Created `task/T02h` from main `0abfc223890e0c248cbfd46bcf329a32d66a287b` at `/Users/gbernal/dev/RRV2-T02h`. Start commit contains coordination only; no implementation yet.
