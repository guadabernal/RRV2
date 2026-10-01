# T06a – Add firmware link diagnostic events

Status: done | Lane: network | Branch: task/T06a
Depends on: T02g
Original task: 6

Owns (may edit):
- `src/network/**`
- `include/network/**`
- `host/tests/network/test_firmware_diagnostics.py`
- `host/tests/network/diagnostics_harness.cpp`
- `docs/network/**`
- `docs/plan/tasks/T06a-add-firmware-link-diagnostic-events.md`
- `docs/plan/decisions/T06a/DECISIONS.md`

Reads (context only):
- `src/network/`
- `contracts/interfaces/diagnostics.md`
- `src/app/runtime.cpp`
- `src/network/fleet_network.cpp`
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

Goal: Add nonblocking Wi-Fi/IP/TCP diagnostic records and a bounded offline event ring. Keep connection policy unchanged in this card.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original logWifiChanges polls status once per second and logs only a status number. fleet_network.cpp:31 has a reasonless disconnect function; send/recv errno and disconnect reasons are discarded.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add event-sequence tests for association loss, IP loss, TCP error, and ring overflow/replay.
- Record last-valid RSSI, boot/session IDs, queue counters, reset reason, and SDK symbolic/numeric reason.
- Callbacks enqueue only; verify bounded memory and redaction of credentials.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T06a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T06a-1 | target owner: contracts (integrator-coordinated existing owner amendment) | exact path: `host/tests/foundation/test_native_network_binding.py` | reason: actual-network tests compile production `fleet_network.cpp` against a minimal fake SDK and currently do not link the new required `src/network/diagnostics.cpp`. SDK event capture cannot be implemented while keeping the full suite compiling without extending these test-only adapters. | proposed interface: extend fake `Esp` with `getMinFreeHeap()`; fake `WiFi.h` with `WiFiEvent_t`/`WiFiEventInfo_t`, station START/STOP/CONNECTED/DISCONNECTED/GOT_IP/LOST_IP enum constants, `wifi_sta_disconnected.reason`, and a storing or no-op `onEvent(void (*)(WiFiEvent_t, WiFiEventInfo_t))`; supply `esp_system.h` with `esp_reset_reason()` and numeric reset enum values; supply `freertos/FreeRTOS.h` with `xPortInIsrContext()` false in task context. Link `src/network/diagnostics.cpp` into both existing native harness executable builds. Keep separate network object stack/no-allocation checks and every existing assertion unchanged. | acceptance: all 22 existing native-network scenarios compile/pass with actual diagnostic object linked; full host suite remains passing. Network-owned new tests will exercise callbacks, overflow/replay, credentials and ISR rejection, not merely no-op adapter behavior. | dependency impact: no new card/dependency; blocks T06a integration implementation until owner change lands on main. | resolution: main merge `5cd0f24029b7e2b97daa4d58dd94d00b2c68d52c` supplies the requested independently passing shared adapter.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Implemented local fixed 16-event numeric diagnostic ring, 16-slot SPSC Wi-Fi/IP callback ingress, detached health/replay with precise evicted-ID intervals, ingress overflow accounting, reset/SDK symbolic and numeric reasons, original boot/session attribution, last-good RSSI and age, queue high-water/drop counters, and explicit TCP attempt/error/timeout/auth/framing/policy causes. Every legacy connection/retry/deadline/queue decision remains unchanged. Implementation and task decisions committed as `90b8e51a899d924ae4328c33a69cdd3b5a54ad45`; owned actual-source tests exercise 27 scenarios under ASan/UBSan and allocation/stack bounds. Production ESP32-S3 object sizes: ring5888B, ingress384B, health136B.
- Next: Integrator independently reviews, rebases, runs its gates, merges and marks done. No author implementation remains. Operator observation is local C++ snapshot/replay only in this card; bounded retained-event/loss delivery is explicitly assigned to existing T09a by main `0c6f05e` (D100/Q004), with original identity preserved, no current-session HEALTH relabeling, recursive logs or control starvation. Negotiated serialization remains T21b.
- Gotchas: All non-callback APIs require the single network owner loop; callback ingress relies on Arduino's single Wi-Fi event task. Callback timestamps/session are captured at handler invocation; other metrics are sampled at owner drain. Ingress drops are separate from ring event-ID eviction intervals. ISR emits/replay/callbacks reject without blocking. Unknown SDK reasons retain their numeric code and yield UNKNOWN symbol. Existing unrelated app Wi-Fi logging is outside the new ring's redaction guarantee. No hardware/radio/motion/deployment validation or uploads were performed.
- Validation: Created isolated Python3.12.13 `host/.venv` with `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv` and `uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`. Final exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **624 passed,16 warnings,98.03s**. Focused same command targeting `host/tests/network/test_firmware_diagnostics.py host/tests/foundation/test_native_network_binding.py`: **49 passed** (27new/22unchanged foundation).
- Validation: Confirmed `test ! -e include/robot_local.h`; no private content read/copied. Ran `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest` with exactly AGENTS dummy `RRV2_OTA_PASSWORD=rrv2-build-check-only` and SSID `rrv2-build-check`, zero32 token and dummy OTA build flags: **all12 SUCCESS,31.418s**, no upload target. Final transient logs `/tmp/rrv2-t06a-final-pytest.log` and `/tmp/rrv2-t06a-final-build.log` are supplemental; results are committed here.
- Validation: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **30 passed**,29.193s. `scripts/agent/check-ownership.sh T06a` passed8owned paths; `git diff --check` passed. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py` reports only expected `ROADMAP/card metadata mismatch: T06a` because branch-local progress/review is ahead of its inherited ROADMAP. This is not reported as a passing synchronized validation; integrator must rerun on synchronized tree. No other validation error or environmental blocker remains.
- Validation history: The first deadline-edge test incorrectly assumed sub25ms flushing and failed its send-stall assertion. Corrected the test to queue >1400 bytes, using the existing flush bypass, without changing firmware scheduling; final focused and full checks pass. Earlier complete run621passed/all12builds also passed before the final three RSSI/ISR/counter tests and saturating diagnostic-counter addition; final results above supersede those checks.
- Branch state: `task/T06a` in `/Users/gbernal/dev/RRV2-T06a`, initial base `d85e145e7c52eb70992a456e9bf5549447f83295`, current rebased base main `728010dc2346aca3f51cedd950d17124874e0b34`; last implementation `90b8e51a899d924ae4328c33a69cdd3b5a54ad45`. This handoff commit contains final review status/evidence; all intended files committed, no dirty/untracked intended changes. REQ-T06a-1 resolved by main `5cd0f24029b7e2b97daa4d58dd94d00b2c68d52c`; no outstanding requests. Author explicitly QUIESCENT for integration.

## Integrator request resolution

- Shared compatibility request resolved on main `5cd0f24029b7e2b97daa4d58dd94d00b2c68d52c` (T03b). Author was explicitly quiescent; branch rebased onto coordination `728010d`. Resume assigned implementation, exercise the new feature-specific adapter paths, and replace stale handoff next/state notes before review.

## Integrator acceptance

- Accepted source `264d2a1a13bc7267ca7ddcd9f7b4e168f8f972bc`; tested main `874888640d9f0331baf9ff36de1ed5b7ff2965c7`; merge `9c0ceac14519f30a43c5ef52cad74f8645e7e6e0`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T06a.json`. Physical evidence remains pending where applicable.
