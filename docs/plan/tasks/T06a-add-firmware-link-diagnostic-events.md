# T06a – Add firmware link diagnostic events

Status: in-progress | Lane: network | Branch: task/T06a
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

- Done: Read assigned contract/current production network/SDK and shared fake caller; identified required fake SDK compatibility update without any connection-policy change. No production implementation yet.
- Next: Integrator routes REQ-T06a-1 to contracts owner; after resolution on main, rebase and implement the bounded local ring and SDK/TCP hooks with owned actual-source tests.
- Gotchas: No Wi-Fi SDK credentials or packet contents belong in events. Existing bootId is reused. Foundation test ownership is contracts; no permission inferred from request.
- Branch state: Base main `d85e145e7c52eb70992a456e9bf5549447f83295`, branch `task/T06a`, worktree `/Users/gbernal/dev/RRV2-T06a`. This request commit contains only the owned card; no implementation/test commands run and no intended untracked files. Request REQ-T06a-1 pending. Author QUIESCENT pending integrator resolution.

## Integrator request resolution

- Shared compatibility request resolved on main `5cd0f24029b7e2b97daa4d58dd94d00b2c68d52c` (T03b). Author was explicitly quiescent; branch rebased onto coordination `728010d`. Resume assigned implementation, exercise the new feature-specific adapter paths, and replace stale handoff next/state notes before review.
