# T10a – Prepare radio settings and conference diagnostic tooling

Status: ready | Lane: network | Branch: task/T10a
Depends on: T09b
Original task: 10

Owns (may edit):
- `host/tests/network/test_firmware_diagnostics.py`
- `host/tests/network/test_firmware_liveness.py`
- `host/tests/network/test_host_diagnostics.py`
- `host/tests/network/test_host_heartbeat_native.py`
- `host/tests/network/test_reconnect_policy.py`
- `src/network/**`
- `include/network/**`
- `scripts/radio/**`
- `docs/network/**`
- `host/tests/network/test_radio_settings.py`
- `docs/plan/tasks/T10a-prepare-radio-settings-and-conference-diagnostic-tooling.md`
- `docs/plan/decisions/T10a/DECISIONS.md`

Reads (context only):
- `STATUS.md`
- `platformio.ini`
- `contracts/config/`
- `src/network/`
- `docs/plan/DECISIONS.md`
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

Goal: Implement validated radio-setting application and read-only measurement tooling for controlled experiments. Supply procedures for power save, HT20, TX power, addressing, antenna verification, and host uplink isolation; do not run physical experiments.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Current fleet_network.h defaults sleep off, TX 11 dBm and 25 ms batching; some robots lack that firmware. NODELAY is already enabled both sides; static addresses and fixed BSSID are not proven cures.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add mocked API tests for valid settings, driver return codes, fallback scan, and unsupported configurations.
- Provide a matrix isolating camera load, host uplink, AP distance, congestion, and supply conditions with raw-data fields.
- Mark every physical outcome unvalidated; do not change router settings or flash robots.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T10a` succeeds; handoff and task-scoped decision notes are committed.

Tags: human-in-loop behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T10a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

### REQ-T10a-1 — actual active radio projection and additive SDK adapter

- Target owner: existing contracts owner, after the current M16 acceptance; no expansion of M16 or new card. Resolution: pending.
- Exact product paths: `include/protocol/features.h`, `include/control/configuration.h`, `src/control/config_validation.cpp`, `src/control/service.cpp`.
- Exact documentation/test paths: `contracts/interfaces/types.md`, `contracts/interfaces/gate-adapters.md`, `contracts/interfaces/transport.md`, new `host/tests/contracts/test_radio_config_provider.py`; additive fake definition/header emission in `host/tests/foundation/test_native_network_binding.py`, header emission only in `host/tests/contracts/test_native_negotiated_callers.py` and `host/tests/control/test_config_activation.py`.
- Evidence: `PolicyConfig` currently has only robot ID, Revision, readiness and connect timeout. `DocumentValidation::validate` validates radio schema/static subnet but discards its values. `readPolicyConfig` exports only those four fields. Existing app FeatureHooks already bind this function, including default mode 0. The actual radio JSON therefore cannot be applied from network-owned code without a public detached projection; no extra app hook is required.
- Proposed frozen interface: append `Optional<RadioConfig> radio` to `PolicyConfig` and retain C++11 four-field aggregate compatibility (omitted trailing value is absent). `RadioConfig` is copied and bounded, containing a power-save enum (`none`, `min_modem`, `max_modem`), `uint8_t bandwidth_mhz` (20 only), requested binary64 `tx_power_dbm` (finite 0..20), address-mode enum (`dhcp`, `static_ipv4`), fixed IPv4 address/gateway/netmask octets, `uint8_t channel` (0..14), optional fixed six-byte BSSID, and fallback enum (`dynamic_scan` only). No credentials, dynamic strings, pointers or SDK types. DHCP has canonical zero static fields; absent BSSID has canonical zero bytes. Static subnet semantics match the existing native/host validator. `valid(PolicyConfig)` validates a present projection; absence retains old behavior. The provider may choose named enum/IPv4 wrapper spellings, but must freeze exact names in its contract before handoff.
- Active publication: append detached radio data to control Values, filled only after complete canonical validation, then copied by the existing `readPolicyConfig` from the committed active Snapshot. Missing active configuration returns false without changing output. Pending/staged/rejected documents do not leak requested values. Persisted fallback/recovery revalidates canonical bytes and republishes the corresponding radio/revision together. A successful read is requested configuration, never driver acceptance/readback or physical evidence. Preserve full existing control memory assertions and configuration transaction behavior.
- SDK evidence: pinned espressif32 7.0.1 / Arduino 2.0.17 framework `3.20017.241212+sha.dcc1105b`, ESP-IDF 4.4.7. Read-only installed `WiFiSTA.h` supplies five-argument begin and IP config; `esp_wifi.h` declares PS/bandwidth/max-TX get/set (WiFi headers expose types, not these function declarations). Existing fake has only void two-argument begin, no IPAddress/config and no esp_wifi header. Native network must include proper `<esp_wifi.h>`, not a private test fallback.
- Minimal SDK adapter: add an `ESP_WIFI` header string to the existing shared fake module; emit it as `esp_wifi.h` in the three listed provider-owned builders. Model exact public signatures/constants/types for `esp_wifi_set_ps/get_ps`, `esp_wifi_set_bandwidth/get_bandwidth` on `WIFI_IF_STA`/HT20, `esp_wifi_set_max_tx_power/get_max_tx_power`, and ESP return codes used in tests. Add bounded `IPAddress` four-octet construction, `WiFi.config` bool return, and explicit five-argument `WiFi.begin(ssid,password,channel,bssid,connect)` status return. Preserve the old two-argument begin and its exact instrumentation string; new overload delegates to it so accepted reconnect counters remain meaningful. Preserve old setSleep/setTxPower behavior. Default adapters are inert success; fake-only state enables deterministic failures/readbacks and copies BSSID bytes rather than retaining a caller pointer. No hardware behavior is inferred.
- Independent provider acceptance: old four-field aggregates and absent hooks still compile/pass without T10a consumer; full valid-radio field parity including max_modem, fractional TX, static/DHCP, optional BSSID and channel; invalid enums/NaN/ranges/subnet/canonical absence rejected; actual active commit/read and persisted recovery export correct immutable revision/values; failed/staged operations leave active output unchanged; memory bounds remain. SDK signature/default/failure/readback and five-argument delegation tests compile public calls using the emitted header. Existing assertions unchanged. Provider passes its full suite/all12 independently before network consumption.
- Dependency impact: affected native application/tests remain stopped until accepted provider SHA is recorded. General Q008 write/idle/heartbeat projections are optional follow-up and explicitly excluded. No schema, wire, retry owner, motion or app change requested.
- Compatibility clarification: preserve old four-argument brace call sites and `{}` under actual C++11 `-Wall -Wextra -Werror`, including `-Wmissing-field-initializers`. A minimal compatible constructor is permitted if needed; document zero/absent defaults and layout semantics. Literal aggregate type status is not required by this request. Do not suppress warnings globally or migrate unrelated callers; a default member initializer alone can break C++11 aggregate brace compatibility.

### REQ-T10a-2 — serialized network harness header emission

- Target owner: integrator amendment to this existing network card; resolution pending. Do not reverse the accepted network→contracts dependency.
- Exact requested Owns additions, emission-only: `host/tests/network/test_firmware_diagnostics.py`, `host/tests/network/test_firmware_liveness.py`, `host/tests/network/test_host_diagnostics.py`, `host/tests/network/test_host_heartbeat_native.py`, `host/tests/network/test_reconnect_policy.py`.
- Change after REQ1 acceptance only: each actual network harness dictionary emits the shared accepted `SDK.ESP_WIFI` (or module alias equivalent) as `esp_wifi.h` when real fleet_network.cpp includes it. No scenario/assertion/timing migration, no copied private API declarations and no production test fallback. The already-owned new `test_radio_settings.py` uses that same provider.
- Acceptance: each unchanged prior scenario still passes; legacy begin instrumentation and cancellation/backoff/bootstrap ownership are retained. This precise additive setup is required to compile the real network source with the public SDK header. No additional source translation unit or source-link expansion requested.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Physical outcomes remain unvalidated; tooling and procedures only.
- Branch state: Created `task/T10a` from main `1b78ff442be289a7d7dca3f772a1c370ea661fe8` at `/Users/gbernal/dev/RRV2-T10a`. Start commit contains coordination only; no implementation yet.

### 2026-10-01 request and independent tooling checkpoint

- Done: Audited schema→native validation→active PolicyConfig→real app/network binding and pinned SDK header declarations. Recorded precise REQ1/REQ2 above; no native/protocol/control code changed and no unmerged interface consumed. Implemented offline reproducible six-condition blocked experiment matrix, bounded closed numeric observation CSV/report, redacted errors and conference procedure with all physical outcomes unvalidated. The CLI opens only its explicit offline numeric input; no live collection/configuration/control is provided.
- Next: Integrator routes REQ1 through the existing contracts owner and grants REQ2 after explicit author quiescence. After accepted provider/rebase/resumption implement actual validated radio application and return-code/readback diagnostics; constrained hint→dynamic-scan fallback must use the existing bounded radio attempt schedule, never a second scheduler. Add actual-source mocked driver tests, then exact full host/all12 and actual Plus mode1/CAM mode2, coordination and ownership before review.
- Gotchas: The offline summary does not prove RF loss/cause, acquisition freshness or physical safety. Missing boot remains unknown and identities remain separate. Static/channel/BSSID failure must never report requested values applied. Preserve one SDK bootstrap inside the existing fixed association window and false/false cancellation before a new attempt. Existing Q008 send/idle/heartbeat native defaults remain unchanged/unprojected. No secrets read, copied or output; no robot/router operation performed.
- Checks: isolated environment installed with `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` (success, Python3.12.13). `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/network/test_radio_settings.py`: Initial 22 passed in0.16s; final numeric-overflow boundary regression added, 23 passed in0.77s. Coordination suite: 30 passed in19.956s; ownership: 5 paths pass; git diff --check clean. Plan validator reports only expected task-local T10a ROADMAP/card status mismatch. Full host/all12/native opt-ins intentionally pending provider/native implementation, not claimed passed.
- Branch state: base main `1b78ff442be289a7d7dca3f772a1c370ea661fe8`, startup `91cd4084adc2dfe061957df22ec6a87d1e264082`; checkpoint commit recorded in final reply. Intended changes only owned script/procedure/test/card/inbox. REQ1 and REQ2 unresolved; task blocked, not review. No background processes. Author explicitly QUIESCENT after committed checkpoint/checks; no further commands or edits until reassigned.

## Integrator routing and exact harness permission

Quiescent checkpoint1f68a3f04cda61baa7155f8a2325fb432bea9cd5 is mirrored completely. REQ1 is assigned existing T21d M17 with the exact proposed provider paths and compatibility clarification; it remains unresolved until accepted provider SHA. REQ2 is approved by this amendment: the five added network fixture paths are header-emission-only after provider acceptance, all assertions/scenarios unchanged. Record this amendment SHA for REQ2 on resumption. No native caller or future ABI use before provider acceptance; independent owned offline tooling can continue only on root resumption. No other network task runs; no new card.

## M17 provider resolution and serialized network hold

REQ-T10a-1 resolved by accepted M17 merge c7ee78cb66596199b047a8c53ef7320f505f1504; root2867/all12/+2opt-ins/ownership14. REQ2 exact five header-emission permission remains grant242f39ec8bd99d545815b2bbcbf696f5f112177f. Do not resume yet: Q017 requires a narrow shared-owner transport-retirement adapter in the same network source before T11c disconnected autonomy; root will reserve the network file serially for M18. This is scheduling/ownership hold, not a new card or failed check. Native radio implementation resumes after that provider, preserving its retirement boundary. Worker explicitly quiescent at c82d27e.

## M18 accepted provider resolution

Accepted M18 merge **6ae61f7e2f890b40858d9eaa9ace0bf12326376b** supplies the actual optional app/USB/local-loop and distinct transport-retirement provider, with root2949/all12/+2/ownership12. REQ-T11c-1 / Q017 composition is resolved; actual safety remains T11c. The serialized T10a network hold is released; its M17 radio projection and existing exact header-emission grant remain accepted. Work only this card's Owns after explicit assignment/rebase; use contracts/interfaces/control.md and transport.md for exact APIs. No automatic local start or replay implementation is granted. Physical outcomes remain pending.
