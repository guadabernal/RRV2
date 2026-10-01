# T20a – Provide adaptive independent JPEG capture delivery

Status: in-progress | Lane: camera | Branch: task/T20a
Depends on: T19b
Original task: 20

Owns (may edit):
- `src/camera/**`
- `include/camera/**`
- `host/tests/camera/test_capture_delivery.py`
- `host/tests/camera/test_lifecycle.py`
- `docs/camera/**`
- `docs/plan/tasks/T20a-provide-adaptive-independent-jpeg-capture-delivery.md`
- `docs/plan/decisions/T20a/DECISIONS.md`

Reads (context only):
- `src/camera/`
- `contracts/config/`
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

Goal: Deliver independent bounded JPEG captures with frame ID, timestamp, deadlines, and configurable low rates. Start at 1-2 fps with latest-frame semantics and adapt to sustained backpressure.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original stream is fixed at 10 fps and exits on frame/send failure; the viewer has no recovery loop. Two PSRAM framebuffers can capture continuously even when HTTP delivery is slow.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- REQ-T20a-1 grants only additive prior test_lifecycle.py SDK send_wait_timeout, CAMERA_GRAB_WHEN_EMPTY and httpd_resp_set_status support; preserve every old assertion, scenario, frame byte and default PSRAM buffer count. Shared SDK compatibility REQ-T20a-2 must land through T21b before this card is integrated.
- Test interrupted bodies, invalid JPEG/oversize payloads, slow clients, rate adaptation, and fresh next-frame recovery.
- Evaluate single-buffer/on-demand settings without promising thermal improvement from delivery rate alone.
- Bound retries and preserve camera/fleet failure isolation.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T20a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T20a-1 | target owner: integrator | exact additional Owns: `host/tests/camera/test_lifecycle.py` only. | Reason: T20a delivery will use actual SDK send timeouts, explicit rate-admission HTTP status and optional single-buffer/WHEN_EMPTY evaluation, absent from prior camera SDK fakes. | Proposed change: additive `httpd_config_t.send_wait_timeout` (integer seconds), `CAMERA_GRAB_WHEN_EMPTY=0`, and `httpd_resp_set_status(httpd_req_t*, const char*)` stub returning ESP_OK while asserting no mutex is held. Preserve every existing fake assertion, frame byte, scenario and default `fb_count==(psram?2:1)` expectation. No `lifecycle_harness.cpp` or prior buffer test ownership requested. | Acceptance: main baseline still passes unchanged; T20a actual-source tests exercise configured send timeout/status and optional single-buffer behavior in their own fakes, while old defaults and lease tests stay enabled. | Dependency impact: same existing card continues after exact amendment; no new card. | Resolution SHA: 2b5126ffdfa6edbd8f65224fff646907e0053bbc (exact prior fake path granted; shared REQ2 remains pending T21b merge).
- REQ-T20a-2 | target owner: contracts (existing T21b by integrator-approved exact amendment) | exact path: `host/tests/foundation/test_firmware_lifecycle_seams.py`. | Reason: shared actual-camera boot compile needs the same real SDK additions before T20a activation. | Proposed change: add `httpd_config_t.send_wait_timeout`, `CAMERA_GRAB_WHEN_EMPTY=0`, and `httpd_resp_set_status(httpd_req_t*, const char*)` fake (assert false when called, matching other unused HTTP response functions; return ESP_FAIL). Preserve exact legacy/v1 startup events, route order, detection return, sleep ordering and all existing assertions. No feature marker, shared schema, or app wiring change. | Acceptance: migration compiles and passes current main before T20a exists; future actual T20a source compiles against it, retaining every baseline assertion. | Dependency impact: independent compatibility must land on main before T20a review; no scaffold/prerequisite split. | Resolution SHA: pending.

- REQ-T20a-3 | target owner: integrator and unstarted contracts T21c | exact paths: `AGENTS.md` test prerequisites and `docs/plan/tasks/T21c-make-packaging-builds-and-ci-reproducible.md` CI acceptance, eventual T21c-owned CI/toolchain declarations. | Reason: meaningful tests execute the shipped browser script, requiring Node.js; current environment is `/opt/homebrew/bin/node`, v26.5.0. | Proposed change: document Node test-runner prerequisite and require reproducible provision/version verification for embedded-page tests in T21c. No camera product/package dependency. | Acceptance: current actual-JS tests run and fail clearly when Node is missing, never skip; T21c provisions the documented runner with its packaging/CI work. | Dependency impact: integrator documentation/acceptance amendment only; no new card or camera implementation block per parent authorization. | Resolution SHA: 1d4894ebacb3e5daacb0819722717658b4e590be (integrator documented AGENTS prerequisite and T21c reproducible CI acceptance).

Optional follow-up for QUESTIONS: automatically fence local frame IDs across an actual device reboot when a truthful boot identity becomes available. Current standalone headers deliberately contain no invented boot/session identity; Play explicitly resets the page freshness window. This is separate from ordinary same-boot link/sensor recovery, which now resumes automatically through cooldown probes.

## Handoff Notes

- Done: Implemented independent 1/2fps delivery/admission, metadata/deadlines, bounded stale discard, single-buffer/on-demand evaluation and complete-body browser recovery. Early integrator review corrected permanent five-failure stop: four short delays at1/2/4/4s, then one automatic probe every30s with saturated counter5 until success or Pause/page exit. Actual-page tests prove30s/5min recovery,64 sustained probes, pause cancellation and one response reader. New suite61 passed in4.01s. Exact full suite817 passed,16 warnings,3 expected shared-fake setup errors in115.44s (REQ2 only); prior camera lifecycle/lease tests pass unchanged. All12 builds pass32.111s, coordination30 pass20.740s, ownership/plan/diff pass.
- Next: Integrator lands independently passing T21b provider, rebases this quiescent branch and records REQ2 resolution. Rerun exact full host suite and final all12/coordination/ownership gates; submit review only when all pass. T12a remains separately QUIESCENT at b94f9db and must not be edited until serialized reassignment.
- Gotchas: SDK calls cannot be preempted; complete late sends count served plus deadline overrun, partial failures do not. Headers borrow six distinct live values. Firmware validates bounded framing, not full JPEG semantics. Default PSRAM count stays2; no thermal claim. Node `/opt/homebrew/bin/node` v26.5.0 runs the shipped-script tests; missing runner fails clearly (REQ3 resolved on main). Rate/memory-bounded automatic probes now survive lifecycle cooldowns; reboot identity is the explicit optional follow-up above. No shared fixture was edited or assertion weakened.
- Branch state: `task/T20a`, `/Users/gbernal/dev/RRV2-T20a`, base main `2b5126ffdfa6edbd8f65224fff646907e0053bbc`; latest implementation `a7abeaae4d002d9305f43642ca01ffe8f049d939`, following original core4f71430 and edge checkpoint1e2d60f. Intended clean tree and no author processes after this handoff commit. Outstanding REQ2 only. Author QUIESCENT for provider rebase; blocked, not review.

Commands/evidence: isolated uv Python3.12.13 environment with both repository requirement files installed. Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`:817 passed/16 warnings/3 setup errors; log `/tmp/rrv2-t20a-probe-pytest.log`. All errors are enabled actual-camera success/sensor-fail/server-fail shared fixtures missing the three SDK additions already requested in REQ2. Same flags for `host/tests/camera/test_capture_delivery.py`:61 passed. Private-header absence confirmed; exact dummy AGENTS credentials with `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`:12 SUCCESS, `/tmp/rrv2-t20a-probe-build.log`. `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`:30 pass, `/tmp/rrv2-t20a-probe-coordination.log`. `scripts/agent/check-ownership.sh T20a`, `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py`, `git diff --check`:pass. No uploads, hardware use or physical measurements.

## Provider resolution and resume

REQ-T20a-2 is resolved by independently verified T21b merge c32478e195de7fb4cda435ebf146d08635930c08. Its shared SDK additions passed independently before camera activation, and its final931 tests/all12+2opt-in builds passed. Clean rebase onto main ea188df completed; repeat full author gates and submit review. REQ1 ownership and REQ3 Node prerequisite remain resolved as recorded above. Automatic cooldown-probe fix remains in source; whole-device-boot freshness limitation is collected in QUESTIONS Q007.
