# T10a – Prepare radio settings and conference diagnostic tooling

Status: done | Lane: network | Branch: task/T10a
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

### REQ-T10a-3 — exact M19 ownership-boundary fixture exception

- Target owner: existing contracts T21d maintenance M19, integrator-serialized assignment; no T10a shared edit or production radio change.
- Exact required path: `host/tests/foundation/test_phase0_boundaries.py`. Its ownership characterization must recognize only the main-approved T21d contracts exceptions for `host/rrv2/api/client.py` and `host/rrv2/transport/diagnostics.py`; all other ownership assertions remain intact. The two product paths themselves need no change for this request.
- Evidence: root independently rebased all14 submitted files byte-identically to `f217008c7da3e4a2a87cb57a243d258488742273` on main `a503b3b5d7d896ecd731d1123db33a49955b7783`. Root's exact full host gate returned **2995 passed, 1 failed in469.52s**: `test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims` reaches line229 and rejects root-added M19 `api/client.py` as control-owned. After that first assertion, the newly granted `transport/diagnostics.py` likewise requires its exact network-to-contracts exception. This is metadata/fixture compatibility, not a demonstrated radio defect.
- Proposed compatibility interface: match the exact T21d card identity, contracts lane and those two literal paths only, validating the approved existing predecessor/successor serialization through the task graph. Do not authorize directory globs, sibling paths, arbitrary cards/lanes, or missing/broken serialization. Do not rewrite task dependencies or widen T10a Owns. Preserve historical API/network owner identity and all existing boundary checks.
- Acceptance: independent strict tests in the same owned foundation file admit each exact approved path on current main and reject wrong card/lane, adjacent path/glob and missing/broken prerequisite/successor serialization. Existing full boundary tests pass independently before T10a is rebased; no skipped or weakened assertion, no radio workaround. M19 then runs its required full checks; integrator reruns the returned T10a gate on the accepted provider/main rebase.
- Gate provenance: `/var/folders/5q/z3z38sss3bz0bkf_l3jdl8qh0000gn/T/rrv2-integration/T10a/f217008c7da3e4a2a87cb57a243d258488742273/pytest.log` and sibling `results.json`. Root reports stable=true, fourteen check rows: pytest exit1, all other checks exit0 (all12 firmware builds and ownership14). Tool session47967 exited1 and was collected. This is the one returned correction cycle; author green evidence below remains historical exact-source evidence, not a pass of this rebased metadata gate.
- Dependency impact: T10a stays blocked/quiescent; no repeat full gate before accepted provider/main rebase. REQ1/REQ2 remain resolved. Resolution SHA: pending.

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

## Root rebase and REQ2 resolution

REQ-T10a-2 approved by main 242f39ec8bd99d545815b2bbcbf696f5f112177f. Root inspected two card-only conflicts preserving complete approved history; all four non-card tooling/test/inbox files remain byte-identical to1f68a3f. REQ1 remains blocked pending accepted M17. Retained branch remains blocked/quiescent, no native implementation or acceptance claim.

## M17 provider resolution and serialized network hold

REQ-T10a-1 resolved by accepted M17 merge c7ee78cb66596199b047a8c53ef7320f505f1504; root2867/all12/+2opt-ins/ownership14. REQ2 exact five header-emission permission remains grant242f39ec8bd99d545815b2bbcbf696f5f112177f. Do not resume yet: Q017 requires a narrow shared-owner transport-retirement adapter in the same network source before T11c disconnected autonomy; root will reserve the network file serially for M18. This is scheduling/ownership hold, not a new card or failed check. Native radio implementation resumes after that provider, preserving its retirement boundary. Worker explicitly quiescent at c82d27e.

## M18 accepted provider resolution

Accepted M18 merge **6ae61f7e2f890b40858d9eaa9ace0bf12326376b** supplies the actual optional app/USB/local-loop and distinct transport-retirement provider, with root2949/all12/+2/ownership12. REQ-T11c-1 / Q017 composition is resolved; actual safety remains T11c. The serialized T10a network hold is released; its M17 radio projection and existing exact header-emission grant remain accepted. Work only this card's Owns after explicit assignment/rebase; use contracts/interfaces/control.md and transport.md for exact APIs. No automatic local start or replay implementation is granted. Physical outcomes remain pending.

## Root native implementation resumption

Rebased on main ef58c9f after accepted M17/M18. Inspected card-only conflict preserves original REQ2 note and latest accepted provider resolutions; all four tooling/test/inbox files remain byte-identical to c82d27e. REQ1 resolved c7ee78cb66596199b047a8c53ef7320f505f1504, REQ2 grant242f39ec8bd99d545815b2bbcbf696f5f112177f; M18 hold released6ae61f7e2f890b40858d9eaa9ace0bf12326376b. Resume actual native radio application/tests and five exact header emissions within existing Owns. Preserve new retirement vs hard STOP distinction, ordinary reconnect schedule, and no physical proof. T11c now runs separately in control-owned paths. Full host/all12/+2/coordination/ownership still required.


## Final author handoff — 2026-10-01

- Done: Implemented active radio request application at bounded association boundaries using accepted M17 projection and real pinned SDK calls/readbacks. Requested and applied revisions remain distinct; unsupported/failed/mismatched operations fail closed. Hint timeout selects dynamic scan without changing static addressing, extending the attempt window or creating another retry owner. Preserved M18 retirement versus hard STOP behavior. Added detached bounded status, redacted latest RRR1 reporting and retained RRD1 outcome details. Added reproducible offline six-condition conference matrix, numeric bounded report and human procedure; all physical outcomes remain unvalidated. Only the five granted prior test builders emit the shared SDK header; their assertions/scenarios are unchanged.
- Next: Integrator reviews/rebases and independently gates this REVIEW branch, then merges if accepted. No further author implementation is pending. Optional Q008 general timeout projection remains outside this card; physical conference, antenna, power and supply experiments require later human evidence.
- Gotchas: Verified TX is a safe configured upper bound/readback under pinned IDF quantization, not exact RF output. Config changes apply at the next radio association boundary, not a TCP-only reconnect. Failed partial SDK changes are not claimed rolled back. RRR1 is best-effort latest status, not complete historical delivery; retained failure/loss events remain RRD1. DHCP zero-address behavior is verified against pinned WiFiGeneric.cpp's actual DHCP restart semantics. No robot/router operation, upload, secret access/copy or physical validation occurred.
- Branch state: `task/T10a` in `/Users/gbernal/dev/RRV2-T10a`, rebased base main `ef58c9f2fa41c086aa7ac63ed7e067428da79b85`, resume start `d84345eddf09e7f1343c081f1a191a854313b8c2`, last implementation `12a4079bf1cc13007c4f6e49813ae6bd0117183d`. This final handoff commit contains documentation/status only; its exact SHA is returned to the integrator. All intended owned files committed; no dirty/untracked intended files. All launched test/build processes exited; author explicitly QUIESCENT after final commit/ownership/status checks, with no further commands or edits until reassigned.
- Requests: REQ1 resolved by accepted M17 `c7ee78cb66596199b047a8c53ef7320f505f1504`; REQ2 exact header-emission grant `242f39ec8bd99d545815b2bbcbf696f5f112177f`; M18 serial hold released by `6ae61f7e2f890b40858d9eaa9ace0bf12326376b`. Historical pending request/checkpoint prose above is superseded by these resolutions. No outstanding blocker.

### Final author verification

- Environment: isolated locked Python 3.12.13 environment installed with `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`.
- Exact full command: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` — **2996 passed, 16 warnings in 544.26s**, exit0, `/tmp/T10a-full-host.log`.
- Stable-source evidence: final production edit (including reconnect report rearming) has filesystem mtime `1790902949052035998` ns (21:02:29.052035998 EDT); full-suite log was created at `1790902949.1480644` seconds (21:02:29.1480644 EDT). The full command began after that edit; source/tests were unchanged throughout. The implementation commit at21:07 recorded this frozen source during the run. Only resource/handoff documentation changed afterward.
- Focused evidence: new offline/native radio tests **47 passed in3.07s** (`/tmp/T10a-radio-native.log`); post-correction liveness+radio **91 passed in6.02s** (`/tmp/T10a-targeted-correction.log`). Actual-source fake cases cover valid settings, each driver operation/error/readback mismatch, unsupported TX/config, quantized power, static/DHCP, hints/fallback/cancel boundaries, revision deferral, missing projection and report redaction.
- Honest development history: broad focused run `/tmp/T10a-focused-all-network.log` had **2 failed, 415 passed**: invalid/wrong-robot configuration correctly refused association but omitted the existing `policy_rejected` diagnostic. Owned implementation now emits that existing event alongside the new radio rejection; the focused correction and final full suite pass. Initial `/tmp/T10a-builds.log` overlapped the final report edit and is superseded, not stable-source gate evidence.
- Final firmware command: confirmed private `include/robot_local.h` absent, then `host/.venv/bin/pio run -e <environment>` with AGENTS dummy `RRV2_OTA_PASSWORD` and `PLATFORMIO_BUILD_FLAGS`. All12 environments passed: rrv2, rrv2_wt901, rrv2_cam, rrv2_cam_nocam, all four corresponding OTA builds, bringup, conntest, tofinit, camtest. Actual Plus `rrv2` mode1 and CAM `rrv2_cam` mode2 builds also passed with the respective added `-DRRV2_PROTOCOL_MODE=1/2`. Final-source log `/tmp/T10a-final-builds.log` ran21:04:46–21:06:27 after the last production edit. No upload target used.
- Resources: final Plus default RAM195992/flash1000913; CAM default RAM195704/flash1078849; Plus mode1 RAM203080/flash1001629; CAM mode2 RAM202792/flash1079581 bytes. CAM mode2 actual object has152B radio status+40B revision+three1B flags (195B named new static state, linker alignment additional). `reportRadio` is inlined in `fleetPoll`'s1008B own frame, including512B text+65B hash and call/local storage; `beginRadio`352B and detached query32B. SDK/newlib callee frames are extra; no whole-task high-water/hardware claim. Existing1536B per-function test budget remains unchanged. Full table remains in final build log; procedure/inbox record these limits.
- Coordination: exact `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'` — **30 tests OK in34.722s**, `/tmp/T10a-coordination.log`. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py` reports only expected local T10a ROADMAP/card metadata mismatch (`/tmp/T10a-plan.log`); integrator synchronizes status. `scripts/agent/check-ownership.sh T10a` passes all14 changed paths; `git diff --check` clean. Final post-commit ownership/status is reported with the handoff SHA.


## Returned independent-gate handoff — 2026-10-01

- Done: Recorded the one returned independent gate and exact REQ-T10a-3 for root-added M19 ownership metadata compatibility. Radio source, tooling and all tests remain unchanged. Preserved prior author2996/16 warnings and all12/+2 evidence above; root rebased gate is separately2995/1 failed, all12/ownership14 passed, stable=true with exact logs in REQ3.
- Next: Integrator routes the exact foundation fixture correction through contracts M19. Await accepted resolution SHA and root-controlled rebase/resumption before another full gate. No native implementation correction is requested or made.
- Gotchas: Do not mistake historical author green checks for current rebased gate acceptance. The assertion is not waived and no ownership exception is self-granted. Physical outcomes remain unvalidated. REQ3 is the sole outstanding blocker.
- Branch state: `task/T10a`, base main `a503b3b5d7d896ecd731d1123db33a49955b7783`, incoming reviewed/rebased HEAD `f217008c7da3e4a2a87cb57a243d258488742273`; original production source `12a4079bf1cc13007c4f6e49813ae6bd0117183d` was byte-preserved across root rebase. This request checkpoint changes only owned card/inbox; exact resulting SHA is reported to root. No dirty/untracked intended files after commit. No tests/builds launched or left running. After request commit and ownership/diff/status checks, author explicitly QUIESCENT until reassigned.

## REQ-T10a-3 accepted provider resolution

Resolved by accepted M19 merge c468a542a692303afe306b204c4032a005741e3e; independent3028/all12/ownership12 pass. The exact shared ownership fixture now recognizes only approved serialized api/client.py and diagnostics.py exceptions. Radio implementation is unchanged. Root will rebase this quiescent retained branch and run the complete corrected gate plus actual Plus1/CAM2; first failed report remains T10a-failed-1.json. No acceptance claim until that correction passes.

## Corrected independent gate resumption

Root inspected three card-only conflicts during rebase on main1400b6c; all thirteen non-card submitted files byte-identical to b3718ca. Complete author/failed-gate history and accepted M19 REQ3 resolution retained. Provider accepted c468a542a692303afe306b204c4032a005741e3e. No radio changes. Root now repeats exact fullhost/all12/ownership plus actual Plus1/CAM2; this is the one corrected submission, not waiver of failed first gate. Author remains quiescent, task clean after this notes-only commit.

## Integrator acceptance

- Accepted source `45fea4db81024b1d13a7f45e09d3db42feb80b29`; tested main `f58cacb676dc24c93578ed2876ec1ba3f49b9e37`; merge `5a5e4fc86aad5b8f7a1deaae6a813d32676b2fcc`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T10a.json`. Physical evidence remains pending where applicable.

### Corrected independent acceptance details

Accepted merge 5a5e4fc86aad5b8f7a1deaae6a813d32676b2fcc; exact3075 tests/16warnings454.53s, all12 and ownership14 passed (session87918 exit0 collected), actual Plus1/CAM2 passed7.73s/7.66s (session38197 exit0 collected). Stable source45fea4db81024b1d13a7f45e09d3db42feb80b29 on mainf58cacb676dc24c93578ed2876ec1ba3f49b9e37. Reports T10a.json and T10a-opt-in.json; failed first gate remains T10a-failed-1.json. All requests resolved, author quiescent; physical radio outcomes pending.
