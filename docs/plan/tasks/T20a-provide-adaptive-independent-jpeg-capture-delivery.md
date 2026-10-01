# T20a – Provide adaptive independent JPEG capture delivery

Status: done | Lane: camera | Branch: task/T20a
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

- REQ-T20a-1 | target owner: integrator | exact additional Owns: `host/tests/camera/test_lifecycle.py` only. | Reason: T20a delivery will use actual SDK send timeouts, explicit rate-admission HTTP status and optional single-buffer/WHEN_EMPTY evaluation, absent from prior camera SDK fakes. | Proposed change: additive `httpd_config_t.send_wait_timeout` (integer seconds), `CAMERA_GRAB_WHEN_EMPTY=0`, and `httpd_resp_set_status(httpd_req_t*, const char*)` stub returning ESP_OK while asserting no mutex is held. Preserve every existing fake assertion, frame byte, scenario and default `fb_count==(psram?2:1)` expectation. No `lifecycle_harness.cpp` or prior buffer test ownership requested. | Acceptance: main baseline still passes unchanged; T20a actual-source tests exercise configured send timeout/status and optional single-buffer behavior in their own fakes, while old defaults and lease tests stay enabled. | Dependency impact: same existing card continues after exact amendment; no new card. | Resolution SHA: 2b5126ffdfa6edbd8f65224fff646907e0053bbc (exact prior fake path granted; shared REQ2 subsequently resolved below).
- REQ-T20a-2 | target owner: contracts (existing T21b by integrator-approved exact amendment) | exact path: `host/tests/foundation/test_firmware_lifecycle_seams.py`. | Reason: shared actual-camera boot compile needs the same real SDK additions before T20a activation. | Proposed change: add `httpd_config_t.send_wait_timeout`, `CAMERA_GRAB_WHEN_EMPTY=0`, and `httpd_resp_set_status(httpd_req_t*, const char*)` fake (assert false when called, matching other unused HTTP response functions; return ESP_FAIL). Preserve exact legacy/v1 startup events, route order, detection return, sleep ordering and all existing assertions. No feature marker, shared schema, or app wiring change. | Acceptance: migration compiles and passes current main before T20a exists; future actual T20a source compiles against it, retaining every baseline assertion. | Dependency impact: independent compatibility must land on main before T20a review; no scaffold/prerequisite split. | Resolution SHA: c32478e195de7fb4cda435ebf146d08635930c08 (independently verified T21b provider merge; additive SDK support preserves all prior assertions).

- REQ-T20a-3 | target owner: integrator and unstarted contracts T21c | exact paths: `AGENTS.md` test prerequisites and `docs/plan/tasks/T21c-make-packaging-builds-and-ci-reproducible.md` CI acceptance, eventual T21c-owned CI/toolchain declarations. | Reason: meaningful tests execute the shipped browser script, requiring Node.js; current environment is `/opt/homebrew/bin/node`, v26.5.0. | Proposed change: document Node test-runner prerequisite and require reproducible provision/version verification for embedded-page tests in T21c. No camera product/package dependency. | Acceptance: current actual-JS tests run and fail clearly when Node is missing, never skip; T21c provisions the documented runner with its packaging/CI work. | Dependency impact: integrator documentation/acceptance amendment only; no new card or camera implementation block per parent authorization. | Resolution SHA: 1d4894ebacb3e5daacb0819722717658b4e590be (integrator documented AGENTS prerequisite and T21c reproducible CI acceptance).

Optional follow-up for QUESTIONS: automatically fence local frame IDs across an actual device reboot when a truthful boot identity becomes available. Current standalone headers deliberately contain no invented boot/session identity; Play explicitly resets the page freshness window. This is separate from ordinary same-boot link/sensor recovery, which now resumes automatically through cooldown probes.

## Handoff Notes

- Done: Minimum complete adaptive independent JPEG delivery is implemented and passes final author gates after the provider rebase. One bounded frame/send, absolute deadline metadata, 1–2 fps adaptation, fresh-frame recovery, optional single-buffer/on-demand evaluation and complete-body browser publication preserve T19b lease safety. Automatic bounded cooldown probes recover after 30-second/five-minute same-boot outages without Play. Exact full suite: **992 passed, 16 warnings, 147.83s**, including all61 delivery/native/page cases and unchanged prior lifecycle/lease assertions. All12 firmware builds: **SUCCESS, 77.714s**. Coordination: **30 passed, 32.138s**. Ownership (7 paths) and diff checks pass. All requests resolved.
- Next: Integrator independently reviews/rebases/retests and merges T20a, then marks done and releases camera ownership. Author submits review only. T12a remains separately QUIESCENT at b94f9db until explicitly reassigned for its final provider rebase/gates.
- Gotchas: SDK calls cannot be preempted; complete late sends count served plus deadline overrun, partial failures do not. Six custom metadata values retain caller-owned storage through send. Firmware checks bounded JPEG framing, not full semantic decode. Default PSRAM buffer count stays2; physical capture/thermal results remain unmeasured. Node `/opt/homebrew/bin/node` v26.5.0 executes the actual page tests; missing runner fails clearly. Whole-device reboot freshness reset remains explicit Play and is tracked as optional QUESTIONS Q007; no boot identity is invented. Local plan validator reports only the expected T20a ROADMAP/card status mismatch (base ledger blocked, branch review); synchronized ledger validation belongs to integrator.
- Branch state: `task/T20a`, `/Users/gbernal/dev/RRV2-T20a`, rebased base main `ea188dfa9d8c2cf7a140241f12691d81650fc37d`. Latest implementation `00a68f716887ad833e38d4a282e2f2e8a06fdafd` (rebased cooldown fix), with provider resolution `b84b7cbe473a8866f9404712650aaf6e1c2c3679` and this final review handoff. Intended clean tree after commit; no dirty/untracked intended files, unresolved requests or author processes. Author **QUIESCENT** for integration.

Final commands/evidence: isolated uv Python3.12.13 environment; reinstalled/verified both current declared requirements with `uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`. Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`:992 passed/16 warnings, `/tmp/rrv2-t20a-final-pytest.log`. Private-header absence confirmed before builds; exact AGENTS non-operational credentials with `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`:12 SUCCESS, `/tmp/rrv2-t20a-final-build.log`. `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`:30 passed, `/tmp/rrv2-t20a-final-coordination.log`. `scripts/agent/check-ownership.sh T20a` and `git diff --check`:pass. Earlier pre-provider817/3-error run is superseded by this all-green full run; no shared assertion was edited or waived. No uploads, hardware use, secrets access or physical measurements.

## Provider resolution

REQ-T20a-2 resolved by independently verified T21b merge `c32478e195de7fb4cda435ebf146d08635930c08`; additive shared SDK compatibility was accepted before camera activation. REQ1 ownership and REQ3 Node prerequisite are resolved with main SHAs above. Integrator rebased onto `ea188dfa9d8c2cf7a140241f12691d81650fc37d`; all author checks above were repeated on that source. Automatic cooldown-probe fix retained. Whole-device-boot freshness limitation collected in QUESTIONS Q007.

## Integrator acceptance

- Accepted source `662ffe6219bd9eea5498a3a3cf8ceb34b004db07`; tested main `782fcd89c08ea44d7a87dfff3a2aef530dc76cb5`; merge `54efcba622266b510d8931ffdb13ef689e1374c9`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T20a.json`. Physical evidence remains pending where applicable.
