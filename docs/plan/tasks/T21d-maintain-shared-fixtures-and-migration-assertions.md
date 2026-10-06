# T21d – Maintain shared fixtures and migration assertions

Status: done | Lane: contracts | Branch: task/T21d
Depends on: T21c, T04b, T12a, T07a
Original task: 21

Owns (may edit):
- `src/network/diagnostics.cpp`
- `include/network/diagnostics.h`
- `include/network/tx_queue.h`
- `src/control/local.cpp`
- `src/control/local_safety.cpp`
- `include/control/local_safety.h`
- `src/estimation/service.cpp`
- `include/estimation/service.h`
- `include/sensors/snapshot.h`
- `include/sensors/service.h`
- `include/sensors/payload_limits.h`
- `host/tests/network/test_firmware_diagnostics.py`
- `host/tests/network/diagnostics_harness.cpp`
- `host/tests/network/test_tx_queue.py`
- `host/tests/network/queue_harness.cpp`
- `host/tests/control/test_local_safety.py`
- `host/tests/control/safety_harness.cpp`
- `docs/control/firmware-performance.md`
- `host/tests/control/test_sensor_policy.py`
- `src/estimation/local_grid.cpp`
- `host/tests/mapping/grid_harness.cpp`
- `host/tests/mapping/test_local_grid.py`
- `host/tests/control/config_harness.cpp`
- `host/tests/control/test_acquisition_configuration.py`
- `host/tests/control/authority_harness.cpp`
- `host/rrv2/api/client.py`
- `host/rrv2/transport/diagnostics.py`
- `include/network/fleet_network.h`
- `src/network/fleet_network.cpp`
- `PROTOCOL.md`
- `include/control/configuration.h`
- `src/control/config_validation.cpp`
- `src/sensors/service.cpp`
- `include/control/service.h`
- `src/control/service.cpp`
- `host/rrv2/runtime/launcher.py`
- `host/rrv2/runtime/services.py`
- `host/rrv2/mapping/state.py`
- `host/rrv2/mapping/live_map.py`
- `host/tests/mapping/test_deferred_mapping.py`
- `host/tests/control/acquisition_harness.cpp`
- `host/tests/control/test_acquisition_scheduling.py`
- `include/protocol/usb.h`
- `src/protocol/usb.cpp`
- `host/tests/control/test_authority.py`
- `host/tests/control/test_config_activation.py`
- `include/protocol/features.h`
- `host/rrv2/protocol/contracts.py`
- `host/rrv2/protocol/session.py`
- `include/protocol/contracts.h`
- `include/protocol/session.h`
- `include/protocol/device_policy.h`
- `src/app/runtime.cpp`
- `host/rrv2/transport/server.py`
- `host/rrv2/runtime/server.py`
- `host/rrv2/protocol/types.py`
- `host/rrv2/protocol/features.py`
- `include/protocol/types.h`
- `host/rrv2/protocol/negotiation.py`
- `include/protocol/policy_options.h`
- `contracts/protocol/fleet-v2.md`
- `host/tests/test_fleet.py`
- `host/tests/fixtures/**`
- `host/tests/foundation/**`
- `host/tests/contracts/**`
- `host/tests/fleet_wire_test.cpp`
- `contracts/interfaces/**`
- `docs/FLEET_PROTOCOL.md`
- `docs/plan/tasks/T21d-maintain-shared-fixtures-and-migration-assertions.md`
- `docs/plan/decisions/T21d/DECISIONS.md`

Reads (context only):
- `host/tests/test_fleet.py`
- `contracts/interfaces/`
- `docs/plan/tasks/`
- `docs/plan/INTEGRATION.md`
- `docs/plan/BOUNDARIES.md` (Phase 0 interface checklist).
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
- Anything not explicitly listed in Owns, including parents' `__init__.py` files outside the owned subtree.

Goal: Provide shared, capability-aware fixtures for downstream behavior changes and record approved interface clarifications. Retain meaningful v1 regression coverage; do not weaken assertions to make a migration pass.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- test_fleet.py:278 asserts reconnect carry-over; :606 asserts duplicate rejection; :537 covers raw PWM fallback. These legacy assumptions must be explicit in any compatibility fixture.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Maintenance M1: resolve REQ-T07b-1/-2 and REQ-T05a-3 and REQ-T12b-2 recorded in the authoritative blocked T07b card. Its exact request, mandatory tests and approved direction below are additional acceptance, not permission to weaken original tests.
- Resolve REQ-T12b-1 (requesta127725) from the main T12b card: frozen inert shared ResetBarrier and Record with exact identity/Stamp/revision/payload validation; snapshot returns None before observations or after reset. No timestamp/carry hook or fabricated boot continuity. Existing no-proof configured-origin reset must fail before map/query/odom mutation; preserve unconfigured legacy reset and staging configuration cancellation assertions.
- Document trusted owner-supplied synchronous validate_reset callback (absent fails NOT_READY), current revision/barrier issuance validation and single-use consumption by estimator. Structural ResetBarrier grants no authority; T05a owns proof/issuance and stopped transition, T12b owns atomic reset/activation state. Clarify reset without a fresh sample cannot return an invented Estimate; Result[Estimate | None] is truthful. No speculative runtime success hook or private control proof.
- Provide optional bind_record_sink callback through existing session construction, current captured identity/connection fences and stable immutable envelope serialization to existing synchronous JSONL Recorder.write. Success means successful write/flush only, not fsync durability or nonblocking delivery. Preserve original unknown Stamp fields and bytes as hex; redact decoded data at owner. Existing owners without binding method remain unchanged. Actual fake-owner/current/stale/disconnected/malformed/failed-writer JSONL tests must pass independently; T12b actual caller coverage follows its merge.
- Resolve REQ-T05a-1 in the main T05a card (requestadd3fe3) using only the exact added implementation paths: optional synchronous pre-write assigned RequestMeta receipt through existing runtime/transport, inert shared Grant, and authority bit2 dependency on bits0|1|3. Preserve omitted-callback/default-mode/mask3 behavior and all frozen wire payload bytes. No app edit/new feature macro or authority behavior implementation in this provider.
- Test actual assigned wire sequence, callback-before-drain/early receipt, pre-assignment rejection/cancellation, callback Error/exception/awaitable, consumed sequences, failed/cancelled assigned sends, concurrent uniqueness and captured replacement isolation including reused wire IDs. Assignment never proves delivery or authority. Grant validation is structural only, with no claim of connection liveness; cross-language boundary/immutability and capability matrices cover required/optional HEALTH and transitive dependencies.
- Document existing control feature declaration may expand truthfully only after its owner implements the features. Preserve mode-less AUTHORITY bytes: host modes require stopped/reacquired epochs, remote device grant remains conservative manual/remote; local autonomy is later T11c. The temporary transport exception is receipt/correlation only; T07b depends on T21d to prevent any concurrent host transport edits. New tests remain contracts/fixtures owned; shared characterizations retain meaningful legacy assertions.
- Test fixtures against both negotiated and legacy peers and add assertions that the intended mode is actually selected.
- Shared fixture changes must run all existing suites and preserve golden captures.
- Audit foundation characterizations added by T02a–T02g for intentional downstream behavior changes. Keep legacy assertions meaningful and make any approved replacement policy explicit; never simply delete a failing assertion. Requests affecting these shared tests belong to this contracts card or a later contracts follow-up.
- Record unresolved requests; do not edit other lane-owned implementation or test files beyond the exact assigned-sequence transport exception above. Runtime may additionally provide only the approved recording/reset guard seams; estimation and control algorithms remain with their owners.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T21d` succeeds; handoff and task-scoped decision notes are committed.

Tags: protocol-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- M17 REQ-T21d-M17-1 resolved by main3e7d115bc87d225817e57b0a8362118a92fbeb0d; exact approved160→168 context assertion applied, all other assertions unchanged.

- None at setup. Format new requests as `REQ-T21d-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Implemented REQ-T05a-1 provider: actual sealed wire-sequence receipt before writer handoff, callback rejection/failure/cancellation semantics and captured replacement fencing; inert Python/native Grant; authority bit2 now requires HEALTH bits0|1|3. Optional declaration fixtures exercise absent/config-only/synthetic-authority masks0/3/15 through actual native app/network/policy in modes0/1/2, without production authority advertisement or an app macro change.
- Done: Implemented REQ-T12b-1 provider: frozen Python Record and Python/native ResetBarrier; documented trusted current stopped-proof validation and atomic single-use consumption, truthful None initial/reset snapshots; active configured runtime reset fails before map/odom/query mutation. Optional captured-session owner recording preserves original identity, unknown Stamp fields, revision and payload hex through real synchronous JSONL write/flush. Legacy/unconfigured and staged configuration reset/cancellation assertions remain unchanged.
- Done: Audited shared foundation characterizations: reconnect carry-over, duplicate rejection, raw PWM fallback, legacy control reset and query fencing retain their original assertions. Only authority-support fixture masks intentionally migrated7→15; no golden bytes/captures changed. New native and actual negotiated/legacy runtime tests exercise request sequencing, early HEALTH during drain, pre-reservation cancellation, cancellation during asynchronous sealing, consumed sequence rejection, concurrent uniqueness, delayed old failure/reused-ID replacement, valid/malformed/stale/failed-writer records and configured reset guard. Targeted provider tests30 passed, final authority tests17 passed; final exact-source full suite1213 passed/16 warnings in166.23s.
- Next: All author gates finished. Integrator review/rebase/independent gate/merge is next. After merge T05a supplies real authority and trusted barrier issuer; T12b supplies estimator reset/activation and actual Record callers using this contract. No unmerged owner behavior is implemented or claimed here.
- Gotchas: For callers opting into assigned receipts, cancellation after transport sequence reservation closes only the captured connection even before assignment, because asynchronous sealing can otherwise leave transport/policy sequence positions divergent. No receipt or late write occurs. Before reservation cancellation is inert; omitted-callback cancellation retains legacy behavior. Optional broader legacy cleanup is deferred for T07b consideration, not required here. Structural Grant/ResetBarrier proves no live authority or stopped transition. Record success means current synchronous write/flush, not fsync durability/nonblocking delivery. No reconnect carry or fabricated boot/acquisition time hook. Native compile/fake results are not physical motion, flash, calibration or robot evidence.
- Branch state: `task/T21d` in `/Users/gbernal/dev/RRV2-T21d`, base main `4e8483aa6265d93ff9076876d181425be50a860a`, startup `f3e9ea6bc3e1adc1a312c0c5c796b957fad1afed`, provider `35eeb694e6851aa068eda16f8a3ab9b26f97d5be`, native barrier `a3708b75a3fb5ab7f5cdcf32f29b21ed89e48f75`, last implementation `c8ad1979cd1541578920e8e1999a54fff6d87e43`. This review handoff is the final intended commit; worktree is clean after commit with no intended untracked files. No outgoing requests/blockers. Incoming REQ-T05a-1/REQ-T12b-1 are implemented here and await integrator resolution SHA on main; requester cards remain untouched.

### Verification

- Isolated Python3.12.13 environment created using `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv`; installed declared `host/requirements.txt` and `host/requirements-fleet.txt` with uv pip. Nodev26.5.0 present. No other worktree environment or private files copied.
- Exact full command: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`. First full run1212 passed/16 warnings in212.93s; native-barrier follow-up1212 passed/16 warnings in160.65s. Final exact-source run after cancellation compatibility refinement:1213 passed/16 warnings in166.23s; log `/tmp/rrv2-t21d-pytest-review.log`.
- Confirmed `include/robot_local.h` absent. All twelve AGENTS environments passed with `RRV2_OTA_PASSWORD=rrv2-build-check-only` and exact dummy `PLATFORMIO_BUILD_FLAGS` from AGENTS: `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`. Initial run12 succeeded107.875s; final native-source rebuild12 succeeded74.156s at `/tmp/rrv2-t21d-pio-final.log`. No upload. Real production opt-in builds with same dummy flags plus `-DRRV2_PROTOCOL_MODE=1` for `rrv2` and `-DRRV2_PROTOCOL_MODE=2` for `rrv2_cam` passed; final-source rechecks passed (Plusmode1 in7.437s, CAMmode2 in7.660s); logs `/tmp/rrv2-t21d-pio-plus-mode1-final.log` and `/tmp/rrv2-t21d-pio-cam-mode2-final.log`.
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`:30 passed. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py`: only expected `ROADMAP/card metadata mismatch: T21d` (branch-local review ahead of unsynchronized ROADMAP). No other validation error.
- `scripts/agent/check-ownership.sh T21d`:22 paths within main Owns, base4e8483a. `git diff 4e8483aa6265d93ff9076876d181425be50a860a --check`: passed. All task test/build sessions exited; author is QUIESCENT for integration.

## Integrator acceptance

- Accepted source `d5e070fb05fdb19be7b192d24bd1a564ca72ffcd`; tested main `2430c7c01dbb883954e8261741b3c1f0bfd92b78`; merge `65a9718cbc29fd110d01ffa2d062f8aed0f48138`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

## Maintenance M1 — REQ-T07b-1/-2

Maintenance status: done (initial accepted baseline remains archived).

- Scope: independently passing capability-aware deadline fixture and shared transport-only keepalive. The accepted dependency baseline65a9718 remains valid; T07b is blocked until this supplemental gate lands. T05a and T12b may continue using only the earlier accepted contracts. No new card or prerequisite split.
- Approved direction: feature bit9 for v2, legacy HELLO bit5, canonical existing COMMAND/WELCOME framing with zero ancillary/authority/config/state/lease fields after capability establishment and completed startup. First legacy WELCOME and peers without support retain existing semantics; never probe unsupported requests. Native v2 policy must consume the admitted keepalive without calling control or STOP; host policy consumes only its own correlated ACK and cannot start welcome/config behavior. Policy API heartbeat(context, command_seq) returns a sealed public Frame/typed failure via normal transport authentication/sequence ownership; bound one outstanding exchange and fence connection/generation. Define cancellation/late/lost ACK semantics explicitly. The heartbeat capability is independent of control mask3/15 and advertised only by implemented native provider. Runtime app change is only that declaration, with mode0 unchanged.
- Source ownership is the exact Owns list. Existing host transport/server.py exception may be used only if a minimal provider adapter is essential; T07b remains explicitly quiescent throughout. Host/native codecs and shared foundation/contract fixtures may add only required capability/API/semantic compatibility changes. Native legacy network behavior belongs to the granted T07b consumer, not this provider. Current host transport should pass unchanged before new defaults/scheduler land.
- Test default characterization absent/0 versus marker1 (HELLO5s, drain5s) and unknown marker rejection; retain every identity/replay/teardown assertion. Shared policy tests cover legacy/v2 capability-off and on, malformed/replayed/wrong identity, empty canonical fields, late/lost ACK, reused-ID connection, held-authority no mutation, config-only peers and supported/required selection. Do not require unmerged T05a/T07b behavior for provider checks.
- Explicitly resolve old-host/new-native idle expiry: an old host cannot emit this heartbeat. Document/test actual10s T07a expiry compatibility instead of claiming sustained idle interoperability. Do not silently weaken peer/motion deadlines, invent proof of host activity from outbound telemetry, or change legacy first-WELCOME behavior. Consumer actual native integration after this provider must remain an explicit unresolved acceptance of T07b until implemented.
- Full author suite/all12/ownership plus actual opt-in Plusmode1/CAMmode2 builds; integrator independently repeats gates. Append handoff and decisions with M1 provenance, never overwrite initial acceptance. No physical evidence claim.

### M1 amendment — REQ-T05a-3 selected control reply context

Approved after provider quiescence1dd6f20 and requester quiescence4713dce; request3f95df1 is copied to the main T05a card. Exact additional implementation permission is include/protocol/features.h; device_policy.h and requested contract/test paths were already owned.

- Append default-zero native-only uint64_t selected_features to FeatureRequest. Decoded/direct requests carry zero absent trusted policy dispatch. No RequestMeta/wire payload/callback signature change; make no binary-layout ABI claim. Existing size/ownership bounds remain tested.
- After active/current-identity/permission/freshness checks, native NegotiatedState::dispatch copies the request and overwrites selected_features from its own selected_.supported before the existing control callback. Never trust caller-supplied context or mutate input. Rejected/stale calls do not leak a previous request's context. Context is not authority, freshness, readiness or stopped proof.
- Document in contracts/interfaces/control.md and types.md that zero context permits only non-optional replies; an owner may emit HEALTH only when bit3 is selected. Keep STOP admission independent of optional features. No private control lookalike, guessed mask from previous grant, global session state or unconditional HEALTH is acceptable.
- Provider tests in existing test_native_negotiated_callers.py/native_callers.cpp must pass independently with synthetic owner: actual masks0/3/15 STOP before any grant gives ACK only for0/3 and correlated ACK+HEALTH for15, keeps each connection alive and retains STOP effects. Test forged input mask overwritten, direct decoded zero, denied calls, separate policy instances/session replacement, unchanged frozen payload bytes/default/legacy paths. T05a later supplies real owner tests; do not import unmerged control source.
- Incorporate this into M1's full host/all12/ownership/real opt-in gates, then submit review. Original accepted provider baseline and current heartbeat acceptance remain required. No new card or broader app change.

### M1 amendment — REQ-T12b-2 sample receipt and estimator lifecycle

Approved after requester quiescence0f8e173 (request5c2757c) and provider quiescence4924e57. The exact request in main T12b is additional acceptance; independently complete it before review. Runtime and interface/foundation fixture paths already belong to this card. The only new exception is host/tests/control/test_config_activation.py for the six post-activation inert-estimator assertions; T04b is now an explicit completed dependency, and T05a remains quiescent until provider integration.

- Narrowly classify estimator/mapping Sample Error(NOT_READY) as nonfatal transport receipt in runtime/server.py. Preserve domain semantics: no Estimate fabrication, no mapping call without an Estimate from estimation, no readiness/projection success claim. Existing ToF snapshot=None still lets mapping truthfully report NOT_READY. Do not swallow control's own NOT_READY/error or modify raw STATE admission, authentication, captured identity/current-session before/after-await fences, malformed/stale/failed results or existing UNSUPPORTED behavior.
- Document receipt versus estimation/projection acceptance in interfaces/estimation.md and mapping.md. Add independent fake-owner real runtime/transport tests in foundation/test_estimation_record_ports.py: initial IMU, staged STATE, ToF before/outside history followed by valid STATE/ToF on the same connection; preserve exact raw-control behavior and rejection/fence tests. Do not import unmerged T12b.
- In test_actual_runtime_configuration_transaction, preserve absent/0 ESTIMATION_LIFECYCLE_VERSION→exact None; version1 requires a real frozen current STATE Estimate with current V.identity, active revision/hash, exact final acquisition ID/time, current publication, uncertain first anchor, zero initial local pose/velocity and nonzero odom epoch. Unknown markers fail. Test the compatibility branches independently with public value fixtures. No broad assertion removal, skips, source-list edits or other prior control-test change. T05a's pending additive source-link change remains with its author.
- Only the named runtime classification and fixture lifecycle migration are granted. Keep earlier heartbeat/selected-context/source ownership acceptance and run fresh full host/all12/ownership/opt-in gates after the amendment. T12b and T05a requests resolve only with an accepted main SHA.

### M1 startup handoff

- Done: Integrator resumed the fully merged retained branch by fast-forward to main `83212df1cdbe08bc370e97ffeb1b0aff68470612`; initial acceptance remains archived.
- Next: Implement only approved REQ-T07b-1/-2 supplemental provider acceptance.
- Gotchas: T07b is blocked/quiescent, exact shared transport exception serialized. No native network consumer ownership. Earlier source is accepted; maintenance requires fresh gates.
- Branch state: task/T21d at /Users/gbernal/dev/RRV2-T21d; base `83212df1cdbe08bc370e97ffeb1b0aff68470612`; startup commit is coordination only.

### M1 checkpoint — quiescent for REQ-T05a-3 amendment

- Done: Implemented the bounded shared heartbeat provider and precise default-deadline fixture adapter in `6c62803492f3aee1fe9dc44395eeb0ba42f15940`. Native v2 bit9 is independent of control declarations, admits only authenticated canonical post-startup WELCOME and ACKs without owner/STOP/authority effects. Host legacy/v2 API reserves one pending5s correlation and eight retired sequences; normal encode/seal supplies credentials. Native legacy bit5 consumption/advertisement and transport scheduling remain T07b. Actual native callers cover modes1/2 and masks0/3/15; old-host10s expiry remains explicitly tested and documented.
- Done: Fresh isolated Python3.12.13 environment via `uv venv --python 3.12 host/.venv` and `uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`. Latest focused command: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/contracts/test_transport_heartbeat.py host/tests/contracts/test_negotiation.py host/tests/contracts/test_native_negotiated_callers.py host/tests/contracts/test_authority_provider.py host/tests/foundation/test_host_transport_extraction.py`: **107 passed in29.48s**. Initial new native fixture compile failed for missing `<initializer_list>`; fixed and included in final focused pass. Documentation diff inspection caught and repaired an accidental prefix replacement before commit; accepted transport text and decision inbox history are preserved.
- Next: Integrator amends exact ownership/acceptance for incoming REQ-T05a-3 (`3f95df12233d91f9acd7fe5d66a8fb01cdeec319`), then resumes this same M1 assignment. Add native-only default-zero `FeatureRequest.selected_features`, overwritten from the current policy after all admission gates; prove masks0/3/15, forged metadata, rejected/stale inputs and parallel policy isolation. `include/protocol/features.h` is not yet granted and has not been edited. Then run full exact host suite, all12 dummy firmware environments, real opt-in Plusmode1/CAMmode2 builds, coordination and ownership before review.
- Gotchas: This is a coherent **in-progress checkpoint, not review or final acceptance**. Full host/build/coordination gates have not yet run for M1; initial accepted baseline results above are historical, not M1 evidence. No current scheduler/default timeout activation, unsupported HEALTH/STOP heartbeat, authority renewal, sustained old-host idle interoperability or physical evidence is claimed. Heartbeat frame construction reserves correlation but is not a delivery receipt; captured connection fencing remains mandatory at the consumer.
- Branch state: `task/T21d`, `/Users/gbernal/dev/RRV2-T21d`; base main `83212df1cdbe08bc370e97ffeb1b0aff68470612`, startup `2f98acf`, last implementation `6c62803492f3aee1fe9dc44395eeb0ba42f15940`. This handoff commit is the checkpoint HEAD. Ownership passes18 changed paths within authoritative main Owns; `git diff --check` passes. Worktree clean after handoff commit, no intended untracked files, no running task test/build processes. Author is explicitly **QUIESCENT** for the metadata amendment; T07b remains untouched/quiescent.

### M1 selected-context checkpoint — pending Sample classification amendment

- Done: Resumed on main `c731a4fe9fe8ccf0515d3d6cbb7ae60409d9e92b`, which grants the exact REQ-T05a-3 field and acceptance. Implemented `FeatureRequest.selected_features` default zero and policy-owned overwrite on a bounded immutable-input copy after existing admission gates. Real native app/network/policy tests select masks0/3/15 before first grant, retain STOP and live connections, emit ACK only for0/3 and correlated ACK+HEALTH for15, reject stale/denied/replayed calls without owner invocation, preserve wire bytes, and isolate parallel/reused-ID policy selections. Callback signature and RequestMeta remain unchanged. Source `7a23f12e9ed7fe90704f0caad95a818030baf107`; rebased heartbeat source `950d156` retains REQ-T07b-1/-2 provider acceptance.
- Done: Actual native caller suite31 passed in18.98s. Development runs exposed fixture-only missing second-reply drain turns and a missing synthetic seal callback; corrected without weakening assertions. First full exact AGENTS command:1466 passed,1 failed,16 warnings in235.97s; `test_cli_import_help_and_partial_report_failure` failed because the fresh requirements-only environment did not install the local rrv2 package. Installed the declared project with `uv pip install --python host/.venv/bin/python --no-deps -e .`; no source/test alteration. Full corrected-environment rerun evidence follows below.
- Done: Confirmed private `include/robot_local.h` absent before builds. All12 AGENTS dummy environments passed in78.113s; log `/tmp/rrv2-t21d-m1-pio.log`. Exact environments: `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`, using AGENTS non-operational OTA/password/build flags. Actual opt-in Plusmode1 (`rrv2`,13.856s) and CAMmode2 (`rrv2_cam`,15.221s) passed with the same dummy flags plus `-DRRV2_PROTOCOL_MODE=1`/`2`; logs `/tmp/rrv2-t21d-m1-plus-mode1.log` and `/tmp/rrv2-t21d-m1-cam-mode2.log`. No upload or physical evidence.
- Done: Python3.12.13 and Nodev26.5.0; isolated declared dependencies retained. Coordination unittest command30 passed in30.611s; task-local plan validation reports only `Prematurely runnable task: T12b` because the maintenance branch's local T21d status is ahead of synchronized main. Ownership21 paths and full-base diff check pass. The integrator alone validates synchronized plan state.
- Next: Remain in-progress pending the exact incoming REQ-T12b-2 acceptance amendment identified by the integrator: legitimate Sample-only NOT_READY observation handling must not imply fabricated Estimate/projection success or peer death. No runtime classification implementation is included in this checkpoint. After amendment/resume, implement only its approved scope and repeat required final exact-source gates before review.
- Gotchas: Initial accepted results above are historical; the M1 evidence is this section and its continuation. The camera CLI failure was author environment setup, not hidden or waived. Initial WELCOME and legacy behavior remain unchanged; old hosts still cannot send new keepalive and can hit native10s idle expiry. No grant, readiness, freshness, stopped proof, radio reliability or thermal outcome follows from capability metadata or heartbeat success.
- Done: Corrected-environment exact full command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **1467 passed,16 warnings in160.30s**; log `/tmp/rrv2-t21d-m1-pytest-installed.log`. Earlier environment failure remains recorded at `/tmp/rrv2-t21d-m1-pytest.log`. All gates executed against unchanged implementation `7a23f12e9ed7fe90704f0caad95a818030baf107`.
- Branch state: `task/T21d` in `/Users/gbernal/dev/RRV2-T21d`; base main `c731a4fe9fe8ccf0515d3d6cbb7ae60409d9e92b`, resumed checkpoint `246c7233190a8f6097ef7cb44c9d09afc33f3a3e`, last implementation `7a23f12e9ed7fe90704f0caad95a818030baf107`. This handoff is the checkpoint HEAD, remains **in-progress**, and is explicitly **not a review submission** pending the incoming Sample classification amendment. Worktree clean after handoff commit; no intended untracked files and all task tests/builds exited. Author is explicitly **QUIESCENT** for integrator amendment/rebase. T05a/T07b and other worktrees remain untouched.

### M1 final author handoff

- Done: Implemented every assigned M1 provider amendment. REQ-T07b-1/-2: exact old/new deadline fixture adapter, bounded authenticated capability-gated heartbeat with one pending5s/eight retired correlations, native v2 ACK-only/no-authority path, actual caller tests and explicit old-host10s idle limitation. REQ-T05a-3: native-only default-zero selected_features overwritten from admitted policy context, masks0/3/15 STOP-before-grant reply selection and independent policy/reused-ID tests. REQ-T12b-2: Sample-only estimator/mapping NOT_READY becomes nonfatal transport receipt without fabrication or control-error suppression; staged/initial/out-of-history observations recover on the same real runtime connection. All current-session fences remain intact.
- Done: The six control activation cases now use exact absent/0 inert versus version1 frozen current STATE Estimate expectations via the shared fixture; all transaction, readiness, motion, source-link and identity assertions remain. Independent public-value tests reject wrong identity/revision/acquisition/time/epoch/status/pose/velocity/publication and unknown markers. The full existing estimation-record/config-activation suites pass141 tests in10.84s. First final full run found two contracts-owned direct routing assertions still expecting old propagated NOT_READY:1493 passed,2 failed,16 warnings in198.97s. Only those two expected receipt values migrated to Ok(None), retaining domain Error returns, exact callback routes and all control/fence assertions; direct routing suite21 passed in0.44s. No failures were hidden or waived.
- Done: Final production source `0d495898722013384f00d38963f23e85860b4ea9`; final test expectation commit `8aa69ff81aa7a31800cf725bc345647662c49c2f`. Full exact-suite rerun evidence follows below. Fresh isolated Python3.12.13 declared requirements plus editable local project remain installed; Nodev26.5.0 available. The earlier CLI import environment correction and native fixture development failures remain recorded in prior checkpoints.
- Done: Private header absent; all12 exact AGENTS dummy firmware environments passed in85.675s (`/tmp/rrv2-t21d-m1-final-pio.log`). Real opt-in Plusmode1 passed7.431s and CAMmode2 passed7.750s with the same dummy flags and their explicit protocol-mode definitions (`/tmp/rrv2-t21d-m1-final-plus-mode1.log`, `/tmp/rrv2-t21d-m1-final-cam-mode2.log`). Later changes are test expectations/documentation only; production source remains byte-identical to those builds. Coordination30 passed in34.189s (`/tmp/rrv2-t21d-m1-final-coordination.log`); full-base diff check and ownership28 paths pass. Plan validator has only expected task-local `ROADMAP/card metadata mismatch: T21d`; integrator validates synchronized main.
- Next: Integrator review, rebase and independent full gates, then supplemental merge/resolution SHAs for T07b/T05a/T12b. Their actual legacy heartbeat scheduler, control stopped proof/subset consumption, and estimator lifecycle implementations remain with their owners. No remaining outgoing request or environmental blocker on this provider.
- Gotchas: Ok(None) from the Sample adapter is delivery receipt only, never domain readiness, successful projection or manufactured Estimate. Selected capabilities prove no authority or stopped state; construction of a heartbeat is not delivery. Legacy native heartbeat admission/advertisement remains T07b, and old hosts still face native10s idle expiry. No physical motion, radio, thermal, calibration or stopping evidence is claimed. Initial accepted T21d gate/history remains unchanged and archived separately from this M1 gate.

- Done: Final exact AGENTS host command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` passed **1495 tests,16 warnings in159.33s**, log `/tmp/rrv2-t21d-m1-review-pytest.log`. All assigned acceptance and author gates pass; branch-local M1 status is **review**.
- Branch state: `task/T21d`, `/Users/gbernal/dev/RRV2-T21d`; base main `d0cbb43e0dac84767ed347bdcb2ad37e796d2a34`, resumed checkpoint `07876ab0b7f99774674ace639006fc8cd8b8e40e`, last production implementation `0d495898722013384f00d38963f23e85860b4ea9`, final test correction `8aa69ff81aa7a31800cf725bc345647662c49c2f`. This handoff commit is the final intended review HEAD. Clean after commit, no intended untracked files; no running task tests/builds. Explicitly **QUIESCENT** for integrator review/rebase/independent gate/merge. No further provider blockers; incoming requesters receive their resolution SHA only after accepted main integration.

## Integrator acceptance

- Accepted source `1d1fe08f7c391b7f68f84fdbbcb703a08dbe508a`; tested main `3fd2ca1df370779f0db356a2ad05f725ad768a8c`; merge `ef55489b4c1b3e677031f4752ea5b5318df9b4ff`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

### M1 integrator acceptance

- Supplemental merge `ef55489b4c1b3e677031f4752ea5b5318df9b4ff` independently passed1495 tests/16warnings168.58s, all12 firmware builds/ownership28 and real Plusmode1/CAMmode2 builds6.92s/7.07s. Initial proofs remain T21d-initial.json/T21d-opt-in-initial.json; current M1 proofs are T21d.json/T21d-opt-in.json. Incoming provider requests resolve at this merge; real owner consumption remains required.

## Maintenance M2 — REQ-T05a-4 ACK-timeout characterization

M2 status: done; initial and M1 accepted baselines remain archived.

- Scope is only `host/tests/foundation/test_host_control_extraction.py`, its exact `test_controller_legacy_period_freshness_and_ack_deadlines` pending_age1.501 connection/fault expectations, and a small independently tested assertion adapter within existing contracts/foundation test ownership. Card/inbox handoff also owned. Do not edit production, wire/schema/runtime, other deadlines, controller behavior, or unrelated tests.
- Preserve the original closed-link assertion when the real ControlState dataclass lacks acknowledgment_fault. Presence of that actual production field selects the implemented behavior, never its current value: require writer remains open, boolean latch true, control/goal fault status and exact command acknowledgment timeout reason. Validate declaration/default expectations rather than a permissive getattr fallback. No production test-only marker, environment switch, skip/xfail or exception waiver.
- Keep exact .05s cadence, .35/.351s freshness,1.5/1.501s ACK edges, exactly one expected STOP and every other extraction assertion. Independently exercise old/new adapter branches with local fake values, including failures for closed new link, missing/false latch or missing fault/reason. Provider must pass against real current main legacy controller; T05a then proves the new branch with its real owned behavior. No importing unmerged source.
- Full host suite/all12 builds/ownership/coordination and committed review handoff. Root independently rebases/retests/merges before resolving REQ-T05a-4. No firmware product changes, so no additional protocol opt-in acceptance is claimed or required beyond the all12 matrix. M1 opt-in proof retains its own exact source provenance.

### M2 serialized resumption

- Root reattached fully merged retained branch, fast-forwarded to main `9252fcda88f526a7d1fb266e60d55afa63ae9479` and reserved contracts; T05a/T07b explicitly quiescent. Worktree `/Users/gbernal/dev/RRV2-T21d`. Fresh environment required; only assigned M2 fixture scope may change. No implementation yet.


### M2 final author handoff

- Done: Implemented only REQ-T05a-4's exact pending_age1.501 outcome characterization and a local assertion helper/17 independent synthetic cases in `test_host_control_extraction.py`. The real ControlState dataclass field declaration selects the branch, never the latch value. Legacy absence preserves the exact closed-link/timeout-reason assertion. New declaration requires bool/False/no-factory, open writer, actual boolean true latch, fault control/session/goal statuses and identical reason. Tests reject closed new links, missing/false/nonboolean latch, fallback-by-value, bad/missing fault/reason and unsupported declaration defaults/types. All .05s cadence, .35/.351 freshness,1.5/1.501 ACK edges, exact one STOP and other original assertions remain unchanged. No production source, marker, wire or shared policy change; no unmerged T05a import.
- Done: Fresh isolated environment created by `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`, installing50 locked packages including this worktree's editable rrv2 project. Python3.12.13 and Nodev26.5.0. Focused exact fixture suite **39 passed in0.42s**. Full exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **1646 passed,16 warnings in185.34s**, log `/tmp/T21d-M2-pytest.log`. No skipped/waived failure or environment correction in this M2 gate.
- Done: Private `include/robot_local.h` confirmed absent without reading/copying secrets. All12 exact AGENTS dummy firmware environments passed in76.859s, log `/tmp/T21d-M2-builds.log`. Command: `host/.venv/bin/pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest` with the exact AGENTS non-operational OTA password/build flags. No upload or hardware operation. No additional opt-in builds required or claimed for this fixture-only M2; earlier M1 proofs retain their own source provenance.
- Done: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m unittest discover -s scripts/agent -p 'test_*.py'`: **30 passed in32.513s**. Ownership and diff checks pass. Author-tree plan validation reports only `Done task has unfinished dependency: T12b`, caused by already-accepted T21d's supplemental local in-progress/review status; integrator validates synchronized main. No assignment metadata or dependency edits made by author.
- Next: Integrator independent gate and supplemental merge, then record the accepted main resolution SHA for requester REQ-T05a-4 and resume its real implementation. The provider passes independently against the real legacy main; T05a must still demonstrate the new branch with its real field/behavior. No remaining outgoing provider request or author blocker.
- Gotchas: Field presence is migration evidence only, not motion permission or link-health proof. The helper never selects old behavior because the new latch is false. Physical outcomes, actual requester behavior and transport liveness remain their owners' responsibilities; M2 changes tests only. Initial/M1 accepted work is archived and untouched.
- Branch state: `task/T21d`, `/Users/gbernal/dev/RRV2-T21d`; base main `9252fcda88f526a7d1fb266e60d55afa63ae9479`; startup `5d2c5af5b972cb7124bdc5d16a19ea3ce00be52e`; last implementation `cfa08931757ea1ea7e0241b54c541fa218761c5e`. This final handoff-only commit follows it. Clean after commit, no intended untracked files and all task-owned test/build processes have exited. **M2 REVIEW / QUIESCENT**, ready for independent gate. No further author writes until reassignment.

## Integrator acceptance

- Accepted source `3e2d4cbadfe24eb585515205a79be27e72683df4`; tested main `da8674bfb368e170a86b39bbadc74776477b49f1`; merge `244f8fb31bce00596f2bbeba49317b8f993035f0`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

### M2 integrator acceptance

- Accepted merge `244f8fb31bce00596f2bbeba49317b8f993035f0`, source `3e2d4cbadfe24eb585515205a79be27e72683df4`, tested main `da8674bfb368e170a86b39bbadc74776477b49f1`. Independent1646 tests/16warnings158.72s, all12 firmware builds and ownership3 passed. Exact fixture-only change; no product or additional opt-in claim. Initial and M1 archives retain their earlier provenance; current T21d.json records M2.

## Maintenance M3 — congestion and acquisition providers

M3 status: done; initial/M1/M2 accepted baselines remain archived. T07b request9aac6513 and T05b request85f12c8b authors are explicitly QUIESCENT. No requester implementation exists.

Implement only the following existing-request providers, independently passing on current main. No wire/schema expansion, new cards or feature behavior owned by consumers.

1. REQ-T07b-4: public transport `command_slot(s)` async context manager and actual runtime `_send` scope before begin_command through pending/record/packet construction and awaited write. The initial provider may be inert to preserve current scheduling; T07b supplies bounded captured-session serialization. Preserve existing signatures and exact actual assigned sequence. Tests instrument the real caller for entry/exit/order/failure/cancellation before reservation, never rewrite sequences or inspect private policy state.
2. REQ-T05b-1: migrate only the three named historical control tests in the request with independently tested exact old/new expectations selected by actual asynchronous MissionControl.set_demand declaration. Absence preserves old assertions, malformed presence rejects. New default heterogeneous configs must not reuse first profile; missing required center rejects boundedly; explicit supplied config compatibility remains. Moving/in-flight origin reset rejects without mutation/hidden continuation. Preserve every unrelated assertion, including STOP/sensor-off with no independent demand, explicit reconnect config and all ACK/freshness edges.
3. REQ-T05b-2: document exact existing SENSORS bool/U16TTL projection, <=8 host consumers aggregated into one captured-session wire demand, zero unrelated fields, TTL1..5000ms/on and0/off, no consumer/kind/rate wire encoding, independent bounded native local/remote/USB demand and explicit idle. Document native current-session query semantics; implementation stays T07b. Add only deterministic esp_timer and false/unchanged current-session SDK stubs needed in test_sensor_extraction.py and exact prior control test_config_activation.py/test_authority.py. Preserve source-link/behavior assertions. No public query implementation or demand table in this provider.
4. REQ-T07b-5 composition only: optional public estimator legacy observation/quality/reset and mapping reset preparation ports, with absent-owner compatibility. Adopt precise docs in estimation/control/mapping contracts. Expected ports: observe_legacy_state(profile,encoders,data,uptime_ms,now)->Result[None], read-only legacy_motion_unknown:bool, inherit_legacy_gap(bool)->None (sticky OR), prepare_legacy_reset(profile)->commit, mapping.prepare_reset(calibrated)->commit. Real algorithms and control consumers belong T12b M1. Runtime must normalize only declared observation NOT_READY; preserve all other failures. Admit original raw STATE/uptime/arrival separately from localization. While unknown, skip pose/history/trajectory and ToF projection, expose exact quality through control reader, record pose=None and explicit unknown status. Preserve raw telemetry availability and Session.ready. Carry unknown across reconnect before any legacy mission carry; fail closed on unsupported necessary quality carry. Reset prepares both owners before any publication/mutation, leaves all old pointers/quality/generation on preparation failure, and commits only through existing control-mediated callback. Active configured reset remains rejected. No fabricated gap/time/pose/frame or implicit resume.

- Add independent actual runtime tests in owned contracts/foundation paths with exact fake owner ports covering old absent behavior, gap raw-admission/no-projection/quality reader/record/carry, malformed/error outcomes and atomic reset preparation failure. No import of unmerged T12b/T05b code; actual owner tests remain mandatory after provider acceptance. Do not loosen generic ValueError handling or old strict Odometry tests.
- All other historical T21d Owns entries are read-only for M3 unless specifically listed above. No firmware production source change planned; native stubs/docs only. Full host/all12/ownership/coordination required; root independently rebases/retests/merges before request resolution. No extra protocol opt-in claim required absent native product changes.

### M3 serialized resumption

- Root reattached fully merged branch and fast-forwarded to main `bedb687b8369e044f942797239fe59d0510ef0cc`; contracts lease reserved, T07b/T05b quiescent. Only the M3 scope is assigned. No implementation yet; fresh locked environment required.

### M3 clarification request

- REQ-T21d-M3-1: exact runtime snapshot quality clarification, resolved by integrator decision D224 at main `9be2d83881742b5cbf643d44d3211f598f2eb498`. With owner legacy_motion_unknown=True only, snapshot emits pose=None, goal_error_m=None and odometry_status='unknown-displacement'; absent/false retains existing shape. This is within existing runtime composition ownership; no extra consumer behavior or path grant.


### M3 required boundary characterization request

- REQ-T21d-M3-2 | target: integrator/existing contracts T21d M3 | exact additional maintenance scope: `host/tests/foundation/test_phase0_boundaries.py`, its `test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims` and narrow synthetic tests only. The historical Owns glob includes this file, but M3 explicitly limits it to read-only until assigned. No edit made.
- Evidence: full author gate on implementation b066ddafa51807eb82dd6f39b655c91b13864f10 produced1743 passed/1 failed/16warnings217.71s. The only failure is line189 rejecting authoritative main's T12b mapping-lane ownership of host/rrv2/control/mission.py; its adjacent exact handles.py/state.py grants need the same precise exception. Log `/tmp/T21d-M3-pytest.log`. Product/providers pass; no failed review submission or waived assertion.
- Proposed change: recognize only exact card T12b-implement-time-domains-odometry-gaps-and-frames.md, lane mapping, paths host/rrv2/control/mission.py, handles.py and state.py. Require T12b's explicit T05a dependency and exactly one done control-lane T05a provider; exactly one network-lane T07b with explicit T12b dependency; exactly one control-lane T05b with explicit T07b dependency. Planned/pending T12b and downstream cards need not already be done to validate serialized metadata. Retain all existing T21b/T21d exceptions, generic cross-lane, broad-directory, other-file and compatibility-shim rejection. Synthetic positive/planned and negative missing/wrong/duplicate provider/successor/dependency/path/lane cases must independently prove exactness.
- Dependency impact: only author gate metadata characterization is blocked; no product/interface change, new card, new owner or dependency rewrite. Requires integrator main acceptance amendment and recorded resolution SHA before this shared fixture is edited. Then rerun exact full suite/all12/coordination/ownership and submit review only after all pass.

### M3 provider checkpoint handoff

- Done: Implemented all four assigned providers in b066ddafa51807eb82dd6f39b655c91b13864f10. Actual runtime enters inert command_slot before reservation and retains it through pending/record/packet/write. Exact three async-set_demand-selected control characterizations preserve old behavior and independently test replacement expectations. Demand docs and additive deterministic sensor timer/false-unchanged SDK current-session stubs preserve all old assertions; four valid aggregate projections round-trip identical native/Python wire bytes. Optional legacy observation/quality/reset/inheritance ports admit truthful raw telemetry without located pose/projection, expose separate quality, preserve unknown across reconnect and require both reset preparations before synchronous publication. Reset rechecks captured session and required stopped proof after preparation and rejects async callable objects before either commit. Snapshot clarification resolved at9be2d83881742b5cbf643d44d3211f598f2eb498.
- Done: Fresh isolated Python3.12.13 installed50 locked packages including editable local project using `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`; Nodev26.5.0 present. Focused native/config/authority/provider201 passed38.70s; updated caller/characterization93 passed0.50s; projection/sensor82 passed7.25s. Final full exact AGENTS command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`:1743 passed,1 failed,16warnings217.71s; sole authoritative metadata characterization failure described in REQ-T21d-M3-2. Full pass is not claimed.
- Done: Confirmed private include/robot_local.h absent without reading/copying private files. All12 exact AGENTS dummy environments passed78.613s (`/tmp/T21d-M3-builds.log`): `host/.venv/bin/pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`, with exact non-operational AGENTS OTA/build flags. No upload, hardware operation or extra protocol opt-in claim. Coordination command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m unittest discover -s scripts/agent -p 'test_*.py'`:30 passed31.719s (`/tmp/T21d-M3-coordination.log`). Ownership15 paths and base diff check passed. Task-local plan validator reports only supplemental-status `Done task has unfinished dependency: T05a`; integrator validates synchronized main.
- Next: Integrator grants only REQ-T21d-M3-2 characterization scope, records authoritative resolution and resumes this same card/tree. Implement exact serialized exception and negative tests, rerun complete gates, then review handoff. T12b actual sticky gap/control restoration and T07b/T05b real consumer behavior remain unimplemented here and require their owners after accepted provider merge.
- Gotchas: Compatibility provider is not bounded transport serialization itself. SENSORS structural codec does not enforce owner admission/rate/TTL policy. Unknown raw receipt grants no navigation readiness or world alignment. Reset preparation is non-mutating and commit callbacks trusted synchronous/non-failing; no rollback guarantee for contract-violating mutation. Absent owner APIs preserve original reset behavior, including its historical generation rotation; broader moving/in-flight reset restriction remains T05b. Complete old-surface fake wrappers delegate owner-internal calls normally so later reset→prepare_reset implementation is not constrained. No skipped/waived test or physical evidence claim.
- Branch state: `/Users/gbernal/dev/RRV2-T21d`, `task/T21d`; base main bedb687b8369e044f942797239fe59d0510ef0cc, startup85755f9, last implementation b066ddafa51807eb82dd6f39b655c91b13864f10. This checkpoint commit contains only card/inbox additions. Clean after commit, no intended untracked files, all test/build sessions exited. Status **BLOCKED**, not review, pending exact REQ-T21d-M3-2. Explicitly **QUIESCENT** for amendment; no other worktree edits.


### M3 boundary amendment approval

REQ-T21d-M3-2 is approved exactly as proposed above: only test_phase0_boundaries.py's cross-lane ownership characterization plus narrow positive/negative synthetic cases. This extends the explicit M3 scope exception; every unrelated assertion remains required. Require exact T12b mapping card/three control files and serialized T05a(done control)→T12b→T07b(network)→T05b(control), reject missing/duplicate/wrong lane/path/dependency and directory/shim grants. No production changes or acceptance waiver. Resume after rebase; author records this main approval SHA in request resolution and reruns full gates. This development failure does not consume a submitted independent-gate correction.

- REQ-T21d-M3-2 resolution: main approval `17ad98834f3b4f2d257397b1b53999f93fbbb086`; resumed clean HEAD `73d694e4723177a5925acb943b9c3ff92e480eff`. Exact characterization implementation and complete new gates now authorized; no other scope changes.


### M3 final author handoff

- Done: All four M3 providers and approved boundary correction are complete. Whole-command slot entry precedes actual reservation/record/pending construction; serialization implementation stays T07b. The three exact set_demand-selected fixture migrations retain absent-API behavior and independently enforce new per-profile/default layout, missing-center and reset expectations. Demand bool/TTL documentation, native/Python byte checks, deterministic timer and false/unchanged current-session SDK fakes pass without unmerged acquisition code. Optional legacy observation/quality/inheritance/reset ports preserve raw telemetry while omitting located pose/projection, expose quality separately from readiness, and prepare both owners before atomic publication. Real gap detection/control consumption remains T12b M1.
- Done: REQ-T21d-M3-1 is resolved at main9be2d83881742b5cbf643d44d3211f598f2eb498; REQ-T21d-M3-2 is resolved at main17ad98834f3b4f2d257397b1b53999f93fbbb086. Exact ownership characterization now permits only T12b mapping's mission.py/handles.py/state.py with unique done-control T05a and explicit T12b→T05a, network T07b→T12b, control T05b→T07b dependencies. Twenty-five new synthetic positive/planned/reviewed and strict negative cases retain every earlier exception and generic lane/shim rejection. Focused boundary suite91 passed1.80s.
- Done: After rebase, locked isolated environment rechecked with `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` (50 packages, local editable project; Python3.12.13, Nodev26.5.0). Final exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **1769 passed,16 warnings in187.22s**, log `/tmp/T21d-M3-review-pytest.log`. The earlier1743pass/1metadatafailure remains documented; no waiver or skipped test. Last implementation b3a67d9735dc227f9e364db666890f52da69e029 was tested unchanged.
- Done: Private include/robot_local.h remained absent; all12 exact AGENTS dummy firmware environments passed again in13.800s (`/tmp/T21d-M3-review-builds.log`). Command: `host/.venv/bin/pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`, exact non-operational AGENTS OTA/build flags. Earlier complete unchanged-firmware build78.613s is preserved. No firmware production change, additional opt-in claim, upload, hardware use or secret copying.
- Done: Final coordination `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m unittest discover -s scripts/agent -p 'test_*.py'`:30 passed20.500s (`/tmp/T21d-M3-review-coordination.log`). Ownership16 paths and `git diff 17ad98834f3b4f2d257397b1b53999f93fbbb086 --check` pass. Plan validator reports only supplemental task-local `Done task has unfinished dependency: T05a`; the integrator validates synchronized main. All author test/build tool sessions exited successfully.
- Next: Integrator review/rebase/independent full gate and supplemental merge; then record accepted provider resolution for requester T07b/T05b and resume the serialized T12b M1 real gap/control owner. No outgoing request or author blocker remains. Incoming request completion on main is the integrator's responsibility; requester trees were not edited.
- Gotchas: Provider hooks and fake-owner tests prove composition, not bounded network scheduling, sensor-demand implementation, actual sticky-gap detection or physical safety. Unknown quality never fabricates local/world alignment or acquisition age. Reset preparation is non-mutating; prepared commits are trusted synchronous/non-failing/non-reentrant. Absent APIs retain legacy behavior; broader moving/in-flight reset rejection remains T05b. No permanent readiness suppression or automatic mission replay is introduced. Simulation/build results are not physical robot evidence.
- Branch state: `task/T21d` at `/Users/gbernal/dev/RRV2-T21d`; original M3 base bedb687b8369e044f942797239fe59d0510ef0cc, final rebase base **17ad98834f3b4f2d257397b1b53999f93fbbb086**, resumed implementation73d694e4723177a5925acb943b9c3ff92e480eff, last implementation **b3a67d9735dc227f9e364db666890f52da69e029**. This final handoff-only commit follows the tested source. Clean after commit, no intended untracked files, no active task test/build processes. **M3 REVIEW / QUIESCENT**, no further author writes until reassigned.

## Integrator acceptance

- Accepted source `7617822a9909c3077ac690cb15ba0a33518792cc`; tested main `3a3ac5fcf4d60834d35b1951251114d5a84802c0`; merge `a368dc59bf6d1c9ab6f3a6becaaf1251169cd076`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

### M3 integrator acceptance

- Accepted merge `a368dc59bf6d1c9ab6f3a6becaaf1251169cd076`, source `7617822a9909c3077ac690cb15ba0a33518792cc`, tested main `3a3ac5fcf4d60834d35b1951251114d5a84802c0`. Independent1769 tests/16warnings184.98s, all12 firmware builds and ownership16 passed. Current T21d.json is M3; initial/M1/M2 proof archives retain exact provenance. No native product changes or additional opt-in claim. REQ4 command caller and T05b fixtures/docs resolved; real legacy gap and native session-query consumers remain required.

## Maintenance M4 — REQ-T07b-6 exact transport expectation migration

M4 status: done; original and M1/M2/M3 accepted baselines remain done.

- Exact M4 editable scope is only `host/tests/contracts/test_authority_provider.py` (concurrent assigned-request case), `host/tests/contracts/test_negotiated_runtime.py` (stalled upgrade-write case), `host/tests/contracts/test_host_transport_migration.py` (independent migration selectors/negative tests), this card and its decision inbox. No production, protocol, runtime, shared global helper or other fixture changes are assigned. Broad historical Owns entries do not expand this maintenance scope.
- Consume REQ-T07b-6 checkpoint c541b09a2989c240686e6fae080122855b628685 exactly. Already-approved public HOST_DEADLINES_VERSION absent/0 keeps precise old expectations;1 checks whole-command serialization through drain and5s default write budget; unknown/non-int rejects. Test both branches and invalid declarations independently on current main, without importing unmerged source.
- Concurrent version1 case: first blocked drain permits only first assignment/write, other calls remain pending before reservation. Release, complete all three under a bound, verify exact distinct increasing receipt/wire sequences and identities. Retain version0 concurrent-before-drain assertions. No permissive timing fallback or token exposure.
- Stalled upgrade version1 case: at measured3s still open, identity/ready absent and barrier held; without drain release, close within a bounded margin past5s (up to7s total) with barrier never released. Version0 preserves existing short-close assertion. Do not extend shared until or negotiation/motion deadlines.
- Full host/all12/coordination/ownership and explicit REVIEW/QUIESCENT required, then independent root rebase/gate. Existing T07b implementation remains BLOCKED/QUIESCENT during this owner work; root resolves REQ6 with accepted main SHA before resumption. No new card and no physical validation claim.

### M4 serialized assignment

- Root verified prior branch fully merged and no worktree/lease, reattached task/T21d and fast-forwarded to main `efb537b31fdcbfa61b953ed70ea92a624b48f952` without reset. Contracts lease reserved; T07b/T05b authors QUIESCENT. Only M4 exact fixture scope is assigned. Fresh isolated locked environment required; current T21d-M3.json archives preceding acceptance.


### M4 final author handoff

- Done: Implemented only REQ-T07b-6's two named shared characterizations and independent selector/assertion tests. Exact integer HOST_DEADLINES_VERSION absent/0 preserves the original concurrent-before-drain and short-close expectations;1 requires only the first receipt/write/transport sequence while all contenders remain unfinished, then exactly three consecutive actual wire sequences and identities after release. Stalled upgrade checks measured3s open/disarmed/deferred, then captured closure after5s within7s total without releasing the drain or barrier. Unknown/non-int declarations reject. Shared until, all negotiation/motion bounds, production and unrelated fixtures are untouched. Independent synthetic cases reject early receipts/writes/reservations, completed contenders, wrong identity/sequence, premature/late close and readiness/barrier release; no unmerged network source imported.
- Done: Fresh isolated Python3.12.13 environment created with `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`;50 locked packages including this worktree's editable project installed, Nodev26.5.0 present. Focused three-file suite90 passed2.44s. Final exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **1833 passed,16 warnings in216.87s**, `/tmp/T21d-M4-pytest.log`. No failed/skipped/waived check or environment correction in this maintenance.
- Done: Private include/robot_local.h confirmed absent without reading/copying secrets. All12 exact AGENTS dummy firmware environments passed77.774s (`/tmp/T21d-M4-builds.log`), using `host/.venv/bin/pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest` and exact non-operational AGENTS OTA/build flags. No native product change, additional opt-in claim, upload or hardware operation.
- Done: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m unittest discover -s scripts/agent -p 'test_*.py'`:30 passed31.621s (`/tmp/T21d-M4-coordination.log`). Ownership5 paths and full-base diff check pass. Task-local plan validator reports only expected supplemental-status `Done task has unfinished dependency: T05a`; integrator validates synchronized main. All author test/build processes have exited.
- Next: Integrator review/rebase/independent complete gate and M4 merge, then resolve incoming REQ-T07b-6 at the accepted main SHA and resume T07b's actual serialized/deadline implementation. No outgoing request or author blocker. Prior accepted T21d work and proof archives remain unchanged.
- Gotchas: Synthetic version1 fixtures prove expectation correctness, not the unmerged network consumer's behavior. Current main independently passes the absent/0 branch; T07b must prove actual version1 callers after integration. Bounded fixture timing is local only, never a motion freshness/authority extension or physical reliability claim. Both requesters remained quiescent; no other worktree edited.
- Branch state: `task/T21d`, `/Users/gbernal/dev/RRV2-T21d`; base main **efb537b31fdcbfa61b953ed70ea92a624b48f952**, startup **70cd26c6202c3a8b8cff81d7fd9f15405c7995c6**, last implementation **b137064ba7639f1dd1a4daf54f3cd0f9e88fbed1**. This final handoff-only commit follows the tested source. Tree clean after commit, no intended untracked files and no active task test/build processes. **M4 REVIEW / QUIESCENT**; no further author writes until reassignment.

## Integrator acceptance

- Accepted source `08c87c9c9e2ee468dc1f9b613394d03185c99194`; tested main `c9a61a8fd2a6a97448837b8c533a36c1f81f33a4`; merge `f96dbea4d0f596c4474b4e77d0cf59d8f7725c52`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

### M4 acceptance summary

- Accepted merge `f96dbea4d0f596c4474b4e77d0cf59d8f7725c52`, source `08c87c9c9e2ee468dc1f9b613394d03185c99194`, tested main `c9a61a8fd2a6a97448837b8c533a36c1f81f33a4`:1833 tests/16warnings189.07s, all12 builds, ownership5, stable clean refs. Current T21d.json is M4; T21d-M3.json retains preceding acceptance. Exact fixture-only change, no new native opt-in result required/claimed. REQ-T07b-6 resolved.

## Maintenance M5 — REQ-T07b-7 capability and legacy ACK expectations

M5 status: done; original and M1–M4 accepted baselines remain done.

- Exact editable scope: `host/tests/foundation/native_network_binding.cpp` legacy HELLO equality only; `host/tests/fixtures/wire/native_callers.cpp` two HELLO equalities only; `host/tests/control/test_authority.py` only test_actual_legacy_ack_fault_does_not_kill_live_transport; `host/tests/contracts/test_transport_heartbeat.py` and `host/tests/contracts/test_host_transport_migration.py` only independent selector/assertion tests; optional new test-only `host/tests/fixtures/wire/heartbeat_expectations.h`; this card and inbox. Historical broad Owns entries grant no additional maintenance edits. No production, protocol, global helper or other fixture changes.
- Consume exact REQ-T07b-7 committed23f71aceed3627898bf3d01b5f9f656b67b34b25 and mirrored in authoritative main T07b card, including every preservation and negative-test requirement. Native absent/0 RRV2_NETWORK_KEEPALIVE_VERSION means exact old HELLO mask;1 adds only shared KEEPALIVE_CAPABILITY; unknown fails. Test absent/0/1/invalid independently, preserving upgrade/camera bits and identity/token/length/receive-capacity/STOP/mode assertions. T07b supplies truthful marker1 after provider acceptance; do not import unmerged source.
- Exact-int HOST_DEADLINES_VERSION absent/0 retains old control assertions;1 requires no pre-drain STOP reservation/write and only original CONFIG pending at3s while ACK fault/live STATE/IMU remain independent. Use responsive fake drain for1; release then exactly one correlated STOP, original sent timestamp unchanged, late ACKs retire only their own entries, fault remains/no motion resume and exactly original three frames. After final ACK require survival at3s and bounded10s idle expiry within12s. Unknown/non-int declarations reject. Independently test early reservation/write, duplicate STOP, fault reset, early close and unbounded survival failures. No global until, motion/negotiation limits or invented timestamps changed.
- Both old/new expectation branches must pass independent tests on current main. Full host/all12/coordination/ownership and explicit REVIEW/QUIESCENT required; root independently rebases/retests before merge. T07b/T05b remain BLOCKED/QUIESCENT throughout; initial T21d completion does not resolve this request. No new card, hardware claim or product workaround.

### M5 serialized startup

- Root reattached fully merged task/T21d, fast-forwarded to main `ec943f9de739806ad5834bbce46d688a9400086d`, reserved contracts with all overlapping authors QUIESCENT. Only exact M5 scope assigned; fresh isolated locked environment required. No implementation in this startup commit.


### M5 final author handoff

- Done: Implemented only REQ-T07b-7's three exact fixture families and independent selector/assertion tests. Native HELLO masks preserve absent/0 legacy bytes and add only the shared keepalive bit for1, retaining upgrade/camera bits and every other assertion. Invalid marker values fail independent compilation. The optional test-only capability header is included locally within HELLO assertions, preserving diagnostics harnesses that copy only pre-main declarations. No production marker/source or unmerged T07b implementation imported.
- Done: The single legacy ACK fixture selects the existing exact-int deadline declaration; absent/0 retains its cancellation shim and short idle bound. Version1 uses responsive drain, requires only original CONFIG pending/frame/sequence at measured3s with live STATE/IMU, captured session and sticky fault, then one correlated STOP after release. Both late ACKs retire only their own operation; original sent timestamp stays unchanged, fault/no-resume/no-speed-mode persist, exactly three frames remain before idle expiry. Its local final-ACK check requires survival at3s and closure after10s within12s. Independent cases reject early writes/reservations, duplicate STOP, changed timestamp, cleared fault, resumed motion, early close and unbounded survival. Shared waits and all production/motion/negotiation bounds are unchanged.
- Done: Created fresh isolated Python3.12.13 environment with `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`;50 locked packages including this worktree's editable project installed. Initial focused130 passed7.96s. First exact full author run yielded1862 passed/1 failed/4 setup errors/16warnings217.83s (`/tmp/T21d-M5-pytest.log`): the global relative helper include broke copied-prefix harness compilation, and an added post-disconnect frame-count assertion wrongly prohibited the legacy disconnect's separate safety STOP. Localizing the helper include and removing only that added post-disconnect prohibition corrected both; the original strict three-frame pre-idle assertion remains. Correction-focused87 passed13.38s (`/tmp/T21d-M5-correction-focused.log`). No assertion from the original fixture was waived.
- Done: Final exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **1867 passed,16 warnings in191.30s**, `/tmp/T21d-M5-pytest-final.log`. Private include/robot_local.h confirmed absent without reading/copying it. All12 AGENTS dummy firmware environments passed on corrected source13.814s (`/tmp/T21d-M5-builds-final.log`); first build matrix also passed77.305s. Command: `host/.venv/bin/pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`, with exact non-operational AGENTS OTA/build flags. No product firmware change, additional opt-in result, hardware/upload or physical reliability claim.
- Done: Final `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m unittest discover -s scripts/agent -p 'test_*.py'`:30 passed20.195s (`/tmp/T21d-M5-coordination-final.log`). Ownership8 exact paths and base diff check passed. Task-local plan validator reports only expected supplemental-status `Done task has unfinished dependency: T05a` (`/tmp/T21d-M5-plan-final.log`); integrator validates synchronized main. Full host/build/focused/coordination processes have exited; no active task process remains.
- Next: Integrator review/rebase/independent complete gate and M5 merge, then resolve incoming REQ-T07b-7 at accepted main SHA and resume consumer. No outgoing request or author blocker. Prior accepted T21d baselines/proofs remain unchanged; both overlapping requesters stayed quiescent and no other worktree was edited.
- Gotchas: Independent version1 expectation tests prove strict migration branches, not the still-unmerged real consumer. T07b must add its truthful native marker and prove actual version1 callers after provider integration. Pre-idle ACK-fault STOP is distinct from later disconnect cleanup; the latter may issue its own safety STOP. All failed initial author checks and corrections are recorded above; final complete rerun passed.
- Branch state: `task/T21d`, `/Users/gbernal/dev/RRV2-T21d`; base main **ec943f9de739806ad5834bbce46d688a9400086d**, startup **e888b9fe204bdcb623f71dcfa99d62cdbf772d46**, last implementation **dde8b8a6dedb59fbdf786d96fe3b85e546252e3f** (initial fixture commit8118f562b995383565bbac9cb5d9dee1c0591531). This final handoff-only commit follows the tested source. Clean after commit with no intended untracked files and no active test/build processes. **M5 REVIEW / QUIESCENT**; no further author writes until reassigned.

## Integrator acceptance

- Accepted source `f95199f9e1867664ea51e63c902df0c26005fe79`; tested main `62b553912e9d9fa38b316b4c50a2a354158a6bee`; merge `72270ec9bd961fec08e4cd2f2bb974c5296afa93`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

### M5 acceptance summary

- Accepted merge `72270ec9bd961fec08e4cd2f2bb974c5296afa93`, source `f95199f9e1867664ea51e63c902df0c26005fe79`, tested main `62b553912e9d9fa38b316b4c50a2a354158a6bee`: independent1867 tests/16warnings189.85s, all12 builds, ownership8, stable clean refs. Current T21d.json is M5; T21d-M4.json archives preceding proof. Exact fixture-only migration, no new product/native opt-in claim. REQ-T07b-7 resolved.

## Maintenance M6 — REQ-T08a-1 additive SDK disconnect adapter

M6 status: done; original and M1–M5 acceptance remain done.

- Exact editable scope is only `host/tests/foundation/test_native_network_binding.py`, its shared WIFI string addition of public `bool disconnect(bool wifioff=false, bool eraseap=false)` compatible with pinned Arduino2.0.17, and an independent compile/signature/unchanged-fake characterization in `host/tests/contracts/test_reconnect_sdk.py`; this card and inbox. No other historical Owns path is assigned. No production, protocol, native_network_binding.cpp assertion, timeout, existing behavior expectation, or unrelated fake API change.
- Consume exact REQ-T08a-1 checkpointd7ceb341ff2b1bc652b4d0295d23dd9a6159afcc mirrored to main. Add public fake method returning bool and permitting owner-local instrumentation of false/false cancellation. Keep all prior consumers unchanged. Independently compile both explicit false/false and default-argument signature; fake supports software checks only, never claims actual driver cancellation. T08a supplies actual-source cancellation/order/no-erase/no-radio-off and retry ownership regressions.
- Pinned real SDK source package3.20017.241212+sha.dcc1105b: WiFiSTA.cpp:347–367 disconnect supports false/false via esp_wifi_disconnect, begin223–281 cannot prove matching-config old attempt cancellation. One-time SDK bootstrap interpretation belongs T08a; provider does not implement radio retries.
- Full host/all12/coordination/ownership, clean committed handoff/decisions and explicit REVIEW/QUIESCENT before root independent rebase/gate. No new card or native opt-in product claim. T08a remains blocked until merge; T05b may continue because neither exact nor historical Owns intersects its assigned source/test paths. Root verified retained previous T21d branch fully merged and no active contracts lease/tree before startup.

### M6 serialized startup

- Retained fully merged branch reattached/fast-forwarded to main `2a2f286f5f3fe769cc0826f31d2a919ebf3633c6`; contracts lease reserved. Root mechanically verified both historical Owns sets have no intersection with active T05b or quiescent T08a. Only M6 exact SDK/test/card/inbox scope assigned. Fresh isolated locked environment required.

### M6 final author handoff

- Done: Added exactly one public `bool disconnect(bool wifioff=false, bool eraseap=false)` method to the shared WIFI fake. It returns true without changing state/RSSI/callbacks. Independent native tests pin the bool member signature, compile/exercise default, one-argument and explicit false/false calls, and verify unchanged connected/offline fake state with no implicit callback. A locally instrumented copy observes all false/false flags and returns failure, without altering the shared baseline. No production, unrelated SDK, previous assertion or other fixture changed.
- Done: Fresh isolated Python3.12.13 environment created with `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`;50 locked packages including the editable project installed. Focused `host/tests/contracts/test_reconnect_sdk.py host/tests/foundation/test_native_network_binding.py`:24 passed5.59s (`/tmp/T21d-M6-focused.log`). Exact full `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **1904 passed,16 warnings in325.11s**, `/tmp/T21d-M6-pytest.log`. No test/build failure or waived test in M6.
- Done: Confirmed private include/robot_local.h absent without reading/copying secrets. All12 AGENTS dummy environments passed75.512s (`/tmp/T21d-M6-builds.log`) using `host/.venv/bin/pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest` with exact non-operational AGENTS OTA/build flags. No upload, hardware or new opt-in firmware claim.
- Done: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m unittest discover -s scripts/agent -p 'test_*.py'`:30 passed31.094s (`/tmp/T21d-M6-coordination.log`). Ownership4 exact paths and base diff check pass. Task-local plan validator reports only expected supplemental-status `Done task has unfinished dependency: T05a` (`/tmp/T21d-M6-plan.log`); integrator validates synchronized main. All focused/full/build/coordination processes have exited.
- Next: Integrator review/rebase/independent full gate and M6 merge, then resolve incoming REQ-T08a-1 at accepted main SHA before explicit consumer resumption. No outgoing request or author blocker; earlier accepted baselines and proof archives remain unchanged.
- Gotchas: This inert fake establishes source/signature compatibility only. It does not prove actual SDK cancellation, physical radio behavior or retry ordering. T08a owns real-source cancel-before-retry, flag safety and bounded single-owner lifecycle tests. T05b stayed independent in disjoint files; no other worktree was edited.
- Branch state: `task/T21d`, `/Users/gbernal/dev/RRV2-T21d`; base main **2a2f286f5f3fe769cc0826f31d2a919ebf3633c6**, startup **f618d5978f930e68a95b688995e87af56fa50407**, last implementation **a01fccaf754b570d996c26d437b88bd812ebbc91**. This handoff-only commit follows the tested source. Clean after commit, no intended untracked files or active task test/build processes. **M6 REVIEW / QUIESCENT**; no further author writes until reassigned.

## Integrator acceptance

- Accepted source `34718377ccf2b2f4fb8b075857e5895cbf9cf10b`; tested main `1ca6d004fdd3457395e7c3c486decaa308aff767`; merge `5d1d9bd5e52043e348e1bd978ffa8bbda16ac36f`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

### M6 acceptance summary

- Accepted merge `5d1d9bd5e52043e348e1bd978ffa8bbda16ac36f`, source34718377ccf2b2f4fb8b075857e5895cbf9cf10b, testedmain1ca6d004fdd3457395e7c3c486decaa308aff767. Independent1904 tests/16warnings301.67s/all12/ownership4 stableclean. Prior gate52911 on0f63851b was terminated143 after a handoff-only author amendment changed HEAD; no result from it is accepted. Author explicitly quiesced again and replacement gate4129 completed0 on stable final refs. No product/ownership failure or submitted correction quota consumed. T21d.json=M6, preceding proofT21d-M5.json.

## Supplemental M7 — candidate-safe recovery composition (review)

Resolve REQ-T08b-1 and the integrator clarification in its main card (requestfd8c318b8abd54f482a553ed7a2c1c491620b67d). T08b author explicitly quiescent; T11a remains concurrent in disjoint control paths. Initial/M1–M6 accepted baselines remain done. No new card or control/mapping implementation grant.

Exact maintenance scope only:
- host/rrv2/runtime/server.py: append/bind synchronous prepare_recovery/recovered optional hook implementations, strict frozen bounded evidence validation, fresh candidate/negative-quality-only preparation, captured optional owner ServiceEvent notification, and current retained-generation offline-publication fence. Existing three-argument legacy prepare_session compatibility remains untouched. No positive carry or controller/second-WELCOME activation.
- host/rrv2/transport/server.py: append optional TransportHooks.prepare_recovery/recovered declarations defaultNone; add only public synchronous connection_generation(session)->Result[int] retained-current-object/link/binding query per approved request. No candidate admission, negotiated replacement, retry/queue/deadline change, or implementation version marker.
- contracts/interfaces/transport.md: exact envelope/ports/query/retirement-order semantics, absent-consumer behavior, trust limits and no positive continuity claims.
- host/tests/contracts/test_session_recovery_provider.py: independent actual-runtime/provider/query and old/new strict-selector tests.
- host/tests/test_fleet.py: only test_exploration_and_map_survive_a_quick_reconnect expectation selection plus narrow strict helper. SESSION_REPLACEMENT_VERSION absent/0 retains exact old carry/resume;1 requires fresh owners/noautomaticdrive; reject bool/unknown/malformed. Provider must not declare1; consumer belongs T08b. Preserve existing simulator/readiness/STOP/cleanup checks and global timeouts.
- Own card and decision inbox. All other historical Owns paths are outside M7 scope.

Mandatory acceptance:
- Provider passes baseline independently while old transport ignores optional hooks; no dependency on unmerged T08b. Test actual fresh adapters, same/different/absent boot, uptime wrap, unchanged predecessor objects, no pose/map/trajectory/config-active/intent carry, and actual sticky negative-gap inheritance. Evidence shape/identity/generation validation is bounded and immutable; metadata/receipt never becomes acquisition or localization proof.
- Optional synchronous MissionControl.recovered(ServiceEvent) and captured EstimationState.recovered(ServiceEvent) may be absent; absent means no consumer. Present ports accept only documented typed outcomes; reject exceptions/malformed/awaitable, close rejected coroutine objects, recheck current object/public generation before/after every callback. Callback replacement prevents later delivery/publication. Test genuine runtime dispatch with public collaborators; no control/mapping source edits.
- Public generation query returns only exact registry-current retained-object ownership, including normal connected=False/closing/failed cleanup. Stale/replaced/unregistered/retired cannot see successor/old evidence. Test normal offline event once and old awaited cleanup suppressed after replacement without suppressing legitimate current disconnect. Runtime reads no private transport state.
- Document the approved irreversible retirement phase: predecessor cleanup runs once and finishes before successor publication, to prevent wire-identity-keyed authority retirement from affecting successor. Network T08b alone implements bounded task/admission serialization and races; provider cannot claim it implemented. Proof/preparation failures leave old intact; later retirement failure never resurrects or publishes around unfinished cleanup.
- Strict fixture migration independently exercises old/new/rejected selectors and rejects alias carry/automatic re-drive under1; preserve all unrelated shared assertions. Full host suite/all12/coordination/ownership and clean final review handoff required. No hardware claim or new scaffolding card.

## M7 integrator start

- Existing fully merged branch reattached and fast-forwarded to main `3b7f58d071405e5884d58bb2ea85fc0ab5710ee0`; contracts lease reserved. M6 evidence archived. Only exact M7 supplemental scope authorized; requester T08b quiescent, T11a independent. Implement required provider minimum, full host/all12/coordination/ownership and committed review; no worker commands after final QUIESCENCE.


## M7 final author handoff

- Done: Implemented only the five exact provider/fixture paths plus own notes. Optional synchronous recovery hooks use an exact frozen1024-byte envelope, validate public predecessor full identity/generation, preserve actual negative legacy-gap quality and reject positive owner/state carry. Captured optional typed owner callbacks are fenced before/after delivery, with no implicit readiness/controller/drive or second WELCOME. Retained generation permits legitimate terminal cleanup while obsolete/duplicate offline publication is suppressed. Strict old/new/invalid reconnect expectations preserve all legacy assertions; no consumer marker or replacement algorithm was introduced. Root reviewed source92036ab and reported no remaining blocker.
- Done: Fresh locked Python3.12 project environment via `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`; Nodev26.5.0. Provider plus exact legacy reconnect76 passed8.30s; broader provider/negotiated-runtime/all fleet119 passed122.29s (`/tmp/T21d-M7-focused.log`, `/tmp/T21d-M7-focused2.log`). One exploratory focused command named a nonexistent legacy-gap test path and collected no tests; corrected selection passed and the complete suite below ran unchanged.
- Done: Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` passed **2062 tests,16 warnings in267.02s**, exit0 (`/tmp/T21d-M7-pytest.log`). Confirmed private include/robot_local.h absent without reading/copying secrets; dummy-only prescribed flags and OTA password built all12 environments successfully70.521s (`/tmp/T21d-M7-builds.log`): rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam and all four OTA variants, bringup,conntest,tofinit,camtest. No upload/hardware/opt-in claim.
- Done: Coordination unittest30 passed31.254s (`/tmp/T21d-M7-coordination.log`); ownership7 paths against authoritative main and diff whitespace passed (`/tmp/T21d-M7-ownership.log`, `/tmp/T21d-M7-diff.log`). Task-local validate-plan reports only `Done task has unfinished dependency: T05a` because accepted earlier T21d work is now supplemental review; this is not reported as a passed local validator. Integrator validates synchronized statuses on main (`/tmp/T21d-M7-plan.log`).
- Next: Integrator rebase/review/independent fullhost/all12/ownership gate, merge if accepted, then resolve requester REQ-T08b-1 with accepted merge SHA and resume T08b. T08b alone must implement bounded candidate admission and irreversible once-only predecessor cleanup before successor publication; failed/unfinished cleanup must retain its bounded slot and never resurrect/publish around it. No dependent consumer behavior is claimed here.
- Gotchas: Candidate/historical identity is explicitly network-attested where current public evidence is unavailable; received_ns remains host receipt only. Same boot/uptime wrap does not prove localization or carry. Optional absent recovery ports mean no consumer. The generation query is retained cleanup ownership, not authentication/liveness/readiness. Current legacy carry/resume remains selected by absent/0; provider declares no version1. All required processes have exited; no pending provider request, product failure or skipped gate. Earlier M1–M6 history is unchanged.
- Branch state: `/Users/gbernal/dev/RRV2-T21d`, `task/T21d`; base main `3b7f58d071405e5884d58bb2ea85fc0ab5710ee0`; root startup `482b344846f7cf6704faa6446bd7356c210441fb`; last implementation `92036abae27824541f25121ef158f9ca609beced`. This final handoff commit contains only own card/inbox; all intended work committed, no dirty/untracked intended files, no active author test/build process. **REVIEW / QUIESCENT** after final commit; no further author commands, amendments or edits until reassigned.

## Integrator acceptance

- Accepted source `aa60d3ca5dc12f9bec950b0de257cf432d88e0c5`; tested main `1cbf7c94aca3cbc409a353249e368962017aa105`; merge `a98967ebd51fae8b85f3c8acb2ac0785b33b1828`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

### M7 acceptance summary

Accepted merge `a98967ebd51fae8b85f3c8acb2ac0785b33b1828`, sourceaa60d3ca5dc12f9bec950b0de257cf432d88e0c5, testedmain1cbf7c94aca3cbc409a353249e368962017aa105. Independent2093passed/16warnings321.39s, all12 builds, ownership7, clean stable refs. Clean rebase preserved all7 submitted files byte-identical authorreview934d084bc940e243cde6a9e89708f6b8c2ab531a. No changed native production source; no new opt-in proof required or claimed. Prior M6 proof archivedT21d-M6.json; currentT21d.json=M7. REQ-T08b-1 provider resolved; network consumer must implement actual candidate/once-only cleanup races.

## Supplemental M8 — bounded USB acquisition-owner adapter (review)

Resolve exact REQ-T11b-1/-2 checkpointee09b245a80cc47c2f78c44cfb9aaf6c374585dd and root clarification in authoritative T11b card. T11b BLOCKED/QUIESCENT. T08b may continue concurrently in host transport/registry; none of those paths is granted by M8, regardless of historical Owns. Initial/M1–M7 remain accepted. No new card/schema/protocol redesign or sensor/control production grant.

Exact scope only:
- contracts/interfaces/sensors.md: concrete native snapshot backing/capacity/local acquisition identity/time/applied-generation and optional proof rules; exact worker command/reply and LED boundary contracts from requests1/2. Keep host/wire Sample/Stamp semantics unchanged.
- include/protocol/usb.h and src/protocol/usb.cpp: optional bounded SensorCommandAdapter submit/takeReply and reply value, bind API, exact ten requested commands routing, bounded deferred readback ACK/error path and worker-safe tiny LED capture synchronization/deferred logging. Unbound baseline stays exact; no direct driver fallback once bound. Keep other commands unchanged.
- src/app/runtime.cpp: only bind actual sensor submitUsbCommand/takeUsbReply when the real public RRV2_SENSOR_COMMAND_QUEUE_API declaration equals1. Absent/0 legacy, malformed/unknown rejects. No runtime source lists, mode advertisement, network/control/camera activation or new scheduling here.
- host/tests/foundation/test_firmware_adapters.py and test_sensor_extraction.py: exact public adapter/task/queue/critical-section/clock support and strict old/new acquisition expectation selection; preserve payload/command/clamp/readback/ACK/topology/demand/power assertions. Old recovery/upload_timeout exact branch remains; worker branch forbids forced kill/reinit around live bus calls. SDK fakes must record actual calls, never hide a second owner.
- host/tests/contracts/test_acquisition_provider.py (new): independent actual USB/app/provider/strict selector tests, including absent/0/1/malformed declaration; explicit synthetic owner is not proof of future real sensor behavior.
- Own card/inbox only. All other historical Owns paths are outside M8 scope, especially host transport/runtime-server/control and actual sensor implementation/tests owned T11b.

Mandatory acceptance:
- Snapshot document fixes four slots (threeToF/oneIMU), per-payload4096/aggregate16384 caller capacity, kind+slot health identity, detached bytes and failure-no-partial-publication. Local nonreused acquisition IDs/monotonic driver-observation time and owner-applied generation remain truthful offline; optional full Stamp/calibratedRevision only with genuine captured proof. No fake active hash/UTC/hardware exposure claim, no timer-stack large buffer.
- Bound USB path queues copied at-most96-byte input, preserves TAG case and serial applied-state validation, total4 outstanding commands/replies with reserved completion capacity, at most4 completed reply drains/poll. Admission is not success; ACK/count occurs only real successful readback completion. Full/busy/closed/malformed outcomes fail without direct-driver fallback. Verify bounded terminated replies and no unsolicited/duplicate/unadmitted success. Owner callback contracts must explicitly define FIFO lifetime; no unbounded IDs or queue introduced.
- Test actual production adapter/app with synthetic owner: no direct sensor calls after binding, delayed applied-state ACK, full/failure, four-outstanding boundary, bounded drains, source-input lifetime, non-sensor commands and unbound legacy exact behavior. Actual real worker queue/bus/snapshot proof remains T11b. Never import unmerged sensor source or claim fake-call proof is physical evidence.
- LED capture remains acquisition-before-blink; synchronization protects tiny shared LED state only, never driver/network/Serial calls; loop receives deferred failure reporting. Preserve frame field meaning and existing hardware-absent behavior.
- Shared migration independently preserves old branch and tests strict declaration selection/new expectation failure cases. Do not relax existing safety/byte/debounce assertions or global timing. Requests for additional shared paths must be exact and justified. Full host/all12/coordination/ownership plus actual Plusmode1/CAMmode2 builds required for changed native provider; commit complete handoff and explicit no-process QUIESCENCE. Author must not issue commands/edits after that handoff.

### M8 serialized startup

Root reattached fully merged task/T21d and fast-forwarded to main `c38255ae36f123c1f8f33850adc03d72c3b98f37`; contracts lease reserved after M7 cleanup. T11b explicitly blocked/quiescent; T08b active only in disjoint host transport. Only exact M8 scope assigned, historical broad Owns is not a grant. This startup is coordination only; no implementation yet.

### M8 amendment checkpoint handoff (in-progress, not review)

- Done: Read current AGENTS/ROADMAP/card, authoritative T11b REQ1/2/root clarification, sensors/USB/app interfaces, decisions/integration. Fresh locked isolated Python3.12 environment installed via `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` (`/tmp/T21d-M8-setup.log`). Draft optional USB boot-lifetime adapter accepts four outstanding copied-owner commands and validates nonreused FIFO ordinal replies before ACK/count. Strict app macro declaration binds actual owner callbacks only for1. Bound acquisition LED capture uses tiny synchronized confirmed-drive cache and bounded coalesced deferred main-loop blink; unbound path remains immediate. SDK fake synchronization support is additive.
- Done: Root approved reply ordinal and deferred LED semantics as D273/D274 on main9e459e9, exact paths unchanged. Header documents signature/lifetime/correlation. Source draft commit `175c3c761ee5f109c04431980922a4ef8ad3f5d2`. Baseline exact two shared fixtures64 passed5.40s (`/tmp/T21d-M8-checkpoint2.log`). Initial run26passed/38setup errors came from new bind's invalid default Result construction; corrected explicit Code::ok and reran all64. No final/full acceptance claimed.
- Next: Root requested checkpoint/quiescence to amend M8 with exact M7 optional-map alias correction in runtime/server.py and existing test_session_recovery_provider.py after T08b reproduction/request. Do not edit those paths until authoritative grant/resolution. After resume, complete that correction plus original M8 acceptance: concrete sensors.md snapshot/adapter/LED contracts, new independent test_acquisition_provider.py actual USB/app synthetic owner tests, strict legacy/worker fixture branches and deterministic task/queue/clock support. Then full host/all12/actual Plusmode1/CAMmode2/coordination/ownership gates and final review handoff. No new card/split.
- Gotchas: Draft not complete/reviewable acceptance. No actual sensor owner implementation imported; T11b owns queue/copy/readback/snapshot/bus lifecycle proof. Need verify no unsolicited/duplicate/malformed success, invalid Result permanent fault, input lifetime, FIFO/full/partial/failed results, non-sensor commands, no driver fallback and bounded4 reply drains. LED capture metadata is last confirmed drive at capture, deferred requests coalesce and do not claim one physical toggle/acquisition. No sends/driver operation under synchronization. Native service fixture's legacy synchronous task/recovery/upload_timeout body is not migrated yet; preserve exact old branch and make new branch prohibit forced kill/reinit around live bus calls. Snapshot typed proof remains unavailable rather than fabricated. No host transport/registry/runtime changes made in this checkpoint.
- Branch state: `/Users/gbernal/dev/RRV2-T21d`, `task/T21d`; base `c38255ae36f123c1f8f33850adc03d72c3b98f37`, startup `4a609e84d4356b1421c4d9114be897d405219697`, draft source `175c3c761ee5f109c04431980922a4ef8ad3f5d2`. This card-only checkpoint is committed with all intended files; no active author processes or intended dirty/untracked files remain. In-progress acceptance, **QUIESCENT for integrator scope amendment**, not review. No author commands/amends/edits after explicit handoff until reassigned.

## M8 exact supplemental repair — REQ-T08b-2

Author explicitly QUIESCENT at4c62ea9d165367499387c5b1a3e9a2e15865d7a7; unfinished M8 draft/source175c3c7 preserved. Two exact additional editable paths are now assigned within M8: host/rrv2/runtime/server.py only _prepare_recovery optional-map alias predicate, and host/tests/contracts/test_session_recovery_provider.py only independently exercising this correction. No transport/registry/control/map production edits or other runtime behavior grant.

Actual default uncalibrated predecessor/candidate both map=None with distinct mapping owner adapters currently fail INVALID because None is None. Permit absence without fabricating a map/calibration/readiness; retain rejection for same actual mutable map and all required owner aliases. Add actual runtime tests for both maps absent allowed, distinct present maps allowed, actual shared map rejected, required owner alias rejected even when maps absent; preserve full existing identity/generation/negative-gap/no-positive-carry/no-redrive fences and byte fixtures. Root independently reproduced on main. Consumer has one explicit failing regression among11passes; no waiver or submitted gate failure. Author's final full M8 gate must include repaired provider and all requested USB/snapshot work before submission. This does not create another card.

T08b BLOCKED/QUIESCENTc690460 pending this accepted provider. T11b remains blocked/quiescent. M8 now exact9 provider paths plus owncard/inbox; every historical unrelated Owns entry remains unassigned. D273–274 correlation/LED clarifications in canonical log and T11b card apply. Rebase after this serialized root amendment, then continue same M8 implementation; no second startup.


### M8 final author handoff

- Done: Completed original M8 and exact supplemental REQ-T08b-2 repair, only eleven authorized provider/fixture/card/inbox paths. USB optionally binds once per boot, routes the ten sensor verbs without fallback, bounds four admitted commands/replies and validates FIFO/nonreused U64 correlation, terminated replies and valid typed admission before success count. Exhaustion rejects new admission while preserving final reserved completion. Main-loop readback completion alone ACKs success. App binds only the real strict integer declaration1; absent/0 preserves legacy. Concrete native snapshot contract specifies four slots,4096-byte per payload/16384 aggregate caller backing, detached atomic publication and truthful local identity/time/generation with optional genuine Stamp/calibration proof. No schema or actual sensor implementation changed.
- Done: Worker-safe three-output LED capture atomically returns last confirmed state/transition and commanded duty, distinct from applied duty; old two-output ABI remains. Main performs coalesced deferred blink/failure logging outside the tiny cache lock. Actual USB tests cover OFF+DUTY255, repeated captures, retained fields after later commands and real concurrent cache reads. Shared SDK scheduler advances actual parked task stacks and bounded copied FIFO queues; strict legacy/worker selectors preserve legacy bytes/topology/power/debounce and reject forced worker kill/reinit. Worker IMU expectation describes latest-per-stream coalescing. Synthetic proof is explicitly separate from T11b's future actual worker/driver/publication tests.
- Done: REQ-T08b-2 scope granted main `31c31268aebf772283384bbe7a8ae923a2e9dbe5`; actual default/calibrated Session regressions permit two absent maps and distinct present maps while rejecting required-owner aliases and a shared present map. All existing identity/generation/negative-quality/readiness checks remain. Accepted ordinal/LED clarifications D273/D274/D276 are reflected in the owned header/contract/inbox; provider merge resolution for requesters remains integrator-owned.
- Done: Fresh isolated CPython3.12.13/project installed with `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` (`/tmp/T21d-M8-setup.log`). Corrected focused five-file set **240 passed36.01s** (`/tmp/T21d-M8-corrected-focused.log`). Exact final `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` on source `0eeb9a5b0f9e19b720568f04e07a582245ec942e`: **2158 passed,16 warnings in286.15s**, exit0 (`/tmp/T21d-M8-corrected-pytest.log`).
- Done: Build evidence is explicitly on production source `d27636cc64766165cabab9ee4b563689d3968434`, before fixture-only correction: all12 prescribed default dummy environments passed77.561s (`/tmp/T21d-M8-builds.log`); actual production Plus `rrv2` with additional `-DRRV2_PROTOCOL_MODE=1` passed6.685s and CAM `rrv2_cam` with mode2 passed6.852s (`/tmp/T21d-M8-plus-mode1.log`, `/tmp/T21d-M8-cam-mode2.log`). Used exact AGENTS non-operational SSID/token/OTA flags, first confirmed private include/robot_local.h absent without reading/copying secrets; no upload/hardware. These builds were not rerun on0eeb9a5: root explicitly accepted retained all14 author evidence because src/include/build inputs remain byte-identical (empty `/tmp/T21d-M8-build-input-comparison.log`); root will independently build final rebased source.
- Done: Coordination30 passed31.876s (`/tmp/T21d-M8-coordination.log`) on d27636c; coordination inputs unchanged by fixture-only correction, no repeated claim. Final ownership11/diff passed (`/tmp/T21d-M8-corrected-ownership.log`, `/tmp/T21d-M8-corrected-diff.log`). Task-local validate-plan still reports only `Done task has unfinished dependency: T05a` from supplemental T21d status (`/tmp/T21d-M8-plan.log`), not represented as a local pass; root validates synchronized metadata.
- Gotchas: Development compile failures were corrected and rerun: explicit Result construction, the old fake function named usb colliding with the new namespace include, and overload comparison requiring the preserved two-output function cast (the latter run6failed/176passed/52setup errors in `/tmp/T21d-M8-focused2.log`, followed by234passed31.40s). Initial frozen full d27636c independently passed2152tests/16warnings361.93s (`/tmp/T21d-M8-pytest.log`), but pre-submission review still found three future-consumer fixture gaps. Correction0eeb9a5 explicitly masks inherited real declarations for synthetic cases while separately testing the actual header, adds shared integration-time setter/removes duplicate injections, and sets not-ready before worker START can advance acquisition. Six independent regressions plus corrected full suite passed; no assertions waived or unmerged consumer source imported.
- Next: Integrator review/rebase/independent fullhost/all12/twooptin/ownership gate and merge if accepted; then resolve T11b REQ1/2 and T08b REQ2 with accepted merge SHA and resume consumers. T11b supplies real bounded worker/queue/bus/snapshot proof and its separately granted prior demand fixture adaptation. Configured sensor projection/stopped proof remains explicitly unavailable/NOT_READY and tracked by canonical Q013; no fabricated calibration/hash/boot/acquisition/physical evidence or private owner workaround.
- Branch state: `/Users/gbernal/dev/RRV2-T21d`, `task/T21d`. Initial base `c38255ae36f123c1f8f33850adc03d72c3b98f37`, root startup `4a609e84d4356b1421c4d9114be897d405219697`; current amended base `31c31268aebf772283384bbe7a8ae923a2e9dbe5`, root resume checkpoint `c9db205a192d9a754cae9bb903e5369b0e8b6d82`. Production implementation `d27636cc64766165cabab9ee4b563689d3968434`; last fixture implementation `0eeb9a5b0f9e19b720568f04e07a582245ec942e`. This final card/inbox-only handoff commits all intended work; clean afterward, no intended untracked files, all author test/build/coordination processes exited. **M8 REVIEW / QUIESCENT** after final commit. No further commands, amendments or edits until reassigned.

## Integrator acceptance

- Accepted source `ae63fe22ee2f57e7afc08dd88df45433591c1fbb`; tested main `413efb3fcf2f935600bb4b89fda3bef104c2f519`; merge `230ec364523f0816a40a5f973f86c886813d03d3`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

### M8 independent acceptance

Accepted merge `230ec364523f0816a40a5f973f86c886813d03d3`; source `ae63fe22ee2f57e7afc08dd88df45433591c1fbb`; tested main `413efb3fcf2f935600bb4b89fda3bef104c2f519`. Independent exact2158 tests/16warnings340.43s, all12 firmware builds, ownership11 and clean stable refs. Actual Plusmode1/CAMmode2 builds7.32s/7.21s passed on the same source/main. Clean rebase preserved all11 submitted files byte-identical author6663b164685132dbda0a653c34a49ec937e053d6. Prior M7 gate and M1 opt-in proofs archived; current T21d.json and T21d-opt-in.json are M8. No submitted correction quota consumed. REQ-T08b-2 and REQ-T11b-1/-2 provider work resolved; actual consumer acceptance remains required. Physical evidence and Q013 configured acquisition proof remain pending.

## Supplemental M9 — existing IMURST SDK collaborators (review)

Resolve exact REQ-T11b-4 from authoritative T11b card/checkpoint328945508090437dae6b577c5f88950217a3c219. T11b blocked/quiescent; T08b may continue in disjoint network files. Initial/M1–M8 remain done. This is a narrow existing-card fixture correction, no new card or production behavior.

Exact scope: host/tests/foundation/test_sensor_extraction.py only additive HARNESS imu::hold(int) and imu::intLevel() collaborators plus minimal observable fake state; host/tests/contracts/test_acquisition_provider.py only independent compile/link/public-signature/call tests for these methods; own card/inbox. No other historical Owns path is granted.

Mandatory acceptance: match existing public header signatures, record hold0/1/-1 observably and return configurable deterministic INT level default1 without GPIO/reset/task/sample/time effects. No generic worker-only restriction: legacy callers remain valid; actual bus ownership is consumer acceptance. Preserve source lists and every existing byte/topology/power/demand/recovery assertion. Provider must pass independently on accepted main, with no unmerged sensor source or fabricated acquisition proof. Run focused tests, exact full host/all12/coordination/ownership; commit complete handoff and explicit no-process QUIESCENCE. Actual T11b IMURST/readback/thread behavior remains unvalidated until that card's acceptance.

### M9 serialized startup

Root reattached fullymerged retained task/T21d and fast-forwarded to main `c28ab2ab50bb4e87eb95a6215bfd344e38cffc25`; contracts lease reserved. Exact two fixture paths+card/inbox only; historical broad Owns is not a grant. T11b quiescent, T08b disjoint. No implementation in this startup.

### M9 final author handoff

- Done: Added only the two existing public IMU collaborators and one configurable observation variable to the shared sensor HARNESS. `hold(int)` records exact hold:0/hold:1/hold:-1 events; `intLevel()` returns configurable default1. Independent actual-header signature/link tests exercise both direct main-loop and parked fake-task callers, checking unchanged sample/time/task/queue/critical-section state. No source lists, prior assertions, production code or unmerged consumer source changed. Root read-only source review found no remaining blocker.
- Done: Fresh isolated CPython3.12.13/project setup via `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` succeeded (`/tmp/T21d-M9-setup.log`); Nodev26.5.0. Focused acquisition-provider plus sensor-extraction tests: **79 passed24.31s** (`/tmp/T21d-M9-focused.log`). Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **2160 passed,16 warnings in367.53s**, exit0 (`/tmp/T21d-M9-pytest.log`). All evidence is on implementation60ce39514ebe0e64f048f791073c84100877155a; final changes are own card/inbox only.
- Done: Confirmed private include/robot_local.h absent without reading/copying secrets. Exact prescribed non-operational SSID/token/OTA flags built all12 environments successfully76.312s (`/tmp/T21d-M9-builds.log`): rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam, their four OTA variants, bringup,conntest,tofinit,camtest. No upload/hardware or new opt-in proof required/claimed for this fixture-only correction.
- Done: Coordination unittest **30 passed31.979s** (`/tmp/T21d-M9-coordination.log`); ownership4 paths and diff whitespace passed (`/tmp/T21d-M9-ownership.log`, `/tmp/T21d-M9-diff.log`). Task-local plan validator reports only `Done task has unfinished dependency: T05a` from supplemental T21d status (`/tmp/T21d-M9-plan.log`), not represented as a local pass; integrator validates synchronized statuses on main. Final ownership/diff checks repeated after this handoff edit.
- Next: Integrator review/rebase/independent fullhost/all12/ownership gate, merge if accepted, then resolve T11b REQ-T11b-4 with accepted provider SHA and resume its actual implementation. No outstanding author request or skipped required product check.
- Gotchas: These inert collaborators do not reset hardware, impose worker-only calling rules, or prove real IMURST/readback/GPIO/driver ownership. Actual T11b acceptance remains pending; all physical evidence remains unclaimed. Original and M1–M8 accepted behavior stays unchanged. All author setup/test/build/coordination processes have exited.
- Branch state: `/Users/gbernal/dev/RRV2-T21d`, `task/T21d`; base main `c28ab2ab50bb4e87eb95a6215bfd344e38cffc25`; root startup `3ac89082259a13a3f1604cb0217b2029dca7c721`; last implementation `60ce39514ebe0e64f048f791073c84100877155a`. This final own-card/inbox commit contains all intended remaining changes; no intended dirty/untracked files or active author processes remain. **M9 REVIEW / QUIESCENT** after final commit. No further commands, amendments or edits until reassigned.

## Integrator acceptance

- Accepted source `ee831f0eccb30bdec077ba56fc359c741387ebbe`; tested main `5e16f620eebb59cddc079799e8c574dfc0ffbec6`; merge `d8d67cc4452aea4a7cc3f5a6125f855c092fe93d`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

### M9 independent acceptance

Accepted merge `d8d67cc4452aea4a7cc3f5a6125f855c092fe93d`, source `ee831f0eccb30bdec077ba56fc359c741387ebbe`, tested main `5e16f620eebb59cddc079799e8c574dfc0ffbec6`. Rootgate10884 exact2160 tests/16warnings344.66s, all12 builds/ownership4 passed with stable clean refs. Rebase preserved all4 submitted files byte-identical authoredreviewed042751cb32519ee5808ed40374b01b52d195a4. CurrentT21d.json=M9; T21d-M8.json and T21d-opt-in-M8.json preserve previousproof. No native production change or new opt-in claim. REQ-T11b-4 provider resolved; real acquisition/IMURST/physical acceptance remains T11b. No submitted correction quota used.

## Supplemental M10 — read-only LED duty observation (review)

Resolve exact REQ-T11b-5 in the authoritative T11b card, checkpoint4add8bc441a9f42d7118769c62b373d984a272ab. T11b is blocked/quiescent; T09a runs in disjoint network paths. Initial/M1–M9 remain accepted. This is existing-card provider maintenance, not a new prerequisite card.

Exact scope: include/protocol/usb.h and src/protocol/usb.cpp only additive uint8_t usb::commandedLedDuty() reading synchronized ledCache.commandedDuty without side effects; contracts/interfaces/sensors.md only this accessor and A-only capture versus auxiliary observation semantics; host/tests/foundation/test_sensor_extraction.py only the matching existing synthetic USB namespace definition; host/tests/contracts/test_acquisition_provider.py only independent accessor/capture regressions; own card/inbox. No other historical Owns path is granted.

Mandatory acceptance: preserve default255, changed commanded duty and OFF+DUTY255 meaning; repeated bound/unbound reads neither consume transition nor request/clear blink, mutate mirror, invoke hardware/log/send nor wait on driver locks. Test auxiliary-only repeated observations then A capture, unchanged pending transition and independent deferred blink, later duty changes and retained captured bytes. A still uses the existing coherent three-output capture at its successful acquisition boundary. Keep all legacy signatures/bytes/fixtures/source lists. Add matching deterministic fake support without importing unmerged sensor source. Full host/all12/actual Plusmode1/CAMmode2/coordination/ownership and complete committed handoff with no-process QUIESCENCE are required. Actual sensor consumption and physical behavior remain T11b acceptance, not provider claims.

### M10 serialized startup

Root reattached fully merged task/T21d and fast-forwarded to main `3f6c55a34709638b429992b8cd1d2f889374841b`; contracts lease reserved. Exact five provider paths plus card/inbox only; no other historical Owns permission. T11b remains quiescent and T09a is disjoint. This startup contains no implementation.

### M10 final author handoff

- Done: Exact REQ-T11b-5 provider implemented in five authorized paths plus own card/inbox. `uint8_t usb::commandedLedDuty()` reads only the existing commanded-duty cache under its tiny synchronization, in bound and unbound mode. It neither consumes transition nor requests/clears blink, changes the mirror, or invokes drivers/log/send. Existing capture APIs/bytes and source lists remain intact. Contract distinguishes successful primary A coherent capture from auxiliary B/C duty-only observation with zero state/transition fields; actual sensor adoption remains T11b.
- Done: Actual USB tests cover default255 before initialization/binding, repeated auxiliary observations on a caller thread, preserved A transition and pending deferred request, absence of unsolicited blink, normal later A capture, OFF+DUTY255, changed duty17, retained prior bytes, and concurrent loop commands/cache reads. Independent public-signature tests exercise the matching deterministic sensor fake from both loop and parked-task callers without acquisition/time/task/queue effects. Root read-only source review found no blocker. Canonical D290/requester clarification preserved; no unmerged consumer import or physical proof.
- Done: Fresh isolated CPython3.12.13/project setup via `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` passed (`/tmp/T21d-M10-setup.log`); Nodev26.5.0. Initial focused83 passed27.84s (`/tmp/T21d-M10-focused.log`); after adding concurrent getter coverage final focused83 passed27.69s (`/tmp/T21d-M10-focused-final.log`). Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` on frozen implementation58eb5c395ad0eb330ecaaace78d72e7588667825: **2201 passed,16 warnings in380.70s**, exit0 (`/tmp/T21d-M10-pytest.log`). No failed development or waived required assertion.
- Done: Confirmed private include/robot_local.h absent without reading/copying secrets. Exact prescribed non-operational SSID/token/OTA flags built all12 defaults successfully81.459s (`/tmp/T21d-M10-builds.log`): rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam, their four OTA variants, bringup,conntest,tofinit,camtest. Same frozen source actual Plus rrv2 with added `-DRRV2_PROTOCOL_MODE=1` passed7.502s and CAM rrv2_cam with mode2 passed7.999s (`/tmp/T21d-M10-plus-mode1.log`, `/tmp/T21d-M10-cam-mode2.log`). Build only, no upload/hardware.
- Done: Coordination unittest30 passed31.494s (`/tmp/T21d-M10-coordination.log`); ownership7 and diff whitespace passed (`/tmp/T21d-M10-ownership.log`, `/tmp/T21d-M10-diff.log`), repeated after final handoff edit. Task-local plan validator reports only `Done task has unfinished dependency: T05a` from supplemental T21d status (`/tmp/T21d-M10-plan.log`); not represented as a local pass. Integrator validates synchronized main statuses.
- Next: Integrator review/rebase/independent fullhost/all12/actual Plusmode1/CAMmode2/ownership gate and merge if accepted, then resolve T11b REQ-T11b-5 with accepted provider SHA and resume actual consumer implementation. No outstanding author request or additional scope needed.
- Gotchas: Provider tests use synthetic owner/driver collaborators and do not prove actual T11b A/B/C acquisition scheduling or physical LED timing. A capture remains side-effecting by contract; the separate getter cannot substitute for its coherent triple. No fabricated calibration/boot/time or real sensor-worker proof. Initial/M1–M9 accepted work is unchanged. All author test/build/setup/coordination processes have exited.
- Branch state: `/Users/gbernal/dev/RRV2-T21d`, `task/T21d`; base main `3f6c55a34709638b429992b8cd1d2f889374841b`; root startup `779285144244ad705471cf93d73462a4b60991a9`; last implementation `58eb5c395ad0eb330ecaaace78d72e7588667825`. This final own-card/inbox handoff commits all intended remaining changes; no intended dirty/untracked files or active author processes remain. **M10 REVIEW / QUIESCENT** after final commit. No further commands, amendments or edits until reassigned.

## Integrator acceptance

- Accepted source `331e8183363828a79fd8618391ca68e6a04da6f8`; tested main `c0146ea0977f98d111c0ff967bd4a115bd3a3f77`; merge `8fd0d4411345293d59f20d7f38c4263f7ae026d1`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

### M10 independent acceptance

Accepted merge `8fd0d4411345293d59f20d7f38c4263f7ae026d1`, source `331e8183363828a79fd8618391ca68e6a04da6f8`, tested main `c0146ea0977f98d111c0ff967bd4a115bd3a3f77`. Rootgate39723 passed2201 tests/16warnings346.66s, all12 builds/ownership7 plus actual Plusmode1 8.24s/CAMmode2 7.27s with stable clean refs. All7 submitted files remained byte-identical after rebase from author reviewe515bb207e5232d739e86404236ddea794eb0625. Current T21d.json/opt-in.json record M10; prior M9/M8 proofs archived. REQ-T11b-5 resolved; consumer and physical acceptance remain pending. No submitted correction quota used.

## Supplemental M11 — priority-aware network completion fixture (review)

Resolve REQ-T09a-1 from quiescent checkpointe1c2d973f641b09108bbc638a41cd22f27802910 in the authoritative T09a card. Existing T21d owner only; no new card, production import, wire/schema change or task split. T11b resumes concurrently in disjoint sensor/owned control tests. Initial/M1–M10 acceptance remains valid.

Exact scope: host/tests/foundation/native_network_binding.cpp only strict RRV2_NETWORK_TX_QUEUE_VERSION selection and completion-scenario assertions/helper; host/tests/contracts/test_network_queue_provider.py only independent selector/assertion regression; own card/inbox. No other historical Owns grant, no native network policy/compiler/SDK/source-list edits. Absent (and explicit0 if needed) preserves the exact old final-position assertion. Only exact integer1 selects queue semantics; malformed/unsupported declaration fails compile, never silently chooses legacy.

Mandatory acceptance: under actual version1 declaration locate only newly emitted command ACK correlation10 and reservation completion, require each exactly once in original control order, exact ACK payload/status and kind12/size4/path bytes, current robot/boot/session/version identity and contiguous wire sequence. Allow only independently valid trailing telemetry/diagnostic LOG; keep producer mutation and stale-completion rejection unchanged. Preserve every other scenario/assertion. Independent positive legacy and version1 trailing-telemetry cases and negative missing/duplicate/mutated/reordered completion/correlation/identity/sequence cases must exercise the actual shared assertion helper, not a mirrored oracle. Test absent/0/1/malformed/unsupported selection without importing unfinished T09a source. Full current-main host/all12/coordination/ownership/diff and committed handoff/no-processQUIESCENCE before review. Fixture-only amendment has no new production/opt-in claim; root independently rebases/gates. Actual queue behavior remains T09a acceptance.

### M11 serialized startup

Root reattached fully merged branch and fast-forwarded to main `1f196cd6bd86601f02fd4c6a759f36071cce8fb0`; contracts lease reserved. Exact two fixture/test paths plus card/inbox only. T09a remains quiescent; T11b active in disjoint owned files. Startup contains no implementation.

### M11 final author handoff

- Done: Resolved the assigned fixture portion of REQ-T09a-1 in exactly two shared test paths plus own card/inbox. The actual native fixture helper keeps the exact absent/0 final-position assertion and accepts only the exact integer1 selector for queue behavior. New-window ACK correlation10/status0 and copied kind12/size4/path completion must each occur once in control order with current v2 robot/boot/session identity and contiguous full transmission sequence. Producer mutation and stale-completion rejection remain unchanged; no other scenarios, source lists or production code changed.
- Done: Only independently validated trailing STATE/LOG is permitted: STATE matches the existing fixture's capture/policy stamp and payload bytes; LOG is nonempty, at most1024 UTF-8 bytes, and excludes the synthetic fixture token. Reuses shared Text validation for complete codepoints without defining a private RRD1 codec. Independent tests extract the exact helper rather than a mirrored oracle, exercising legacy/new positives, malformed/unsupported declarations and missing/duplicate/mutated/reordered control, correlation/status, identity, sequence, STATE and LOG errors. Structure-negative cases renumber sequences to avoid masking their intended failure. No unfinished T09a source imported or queue behavior inferred from synthetic tests.
- Done: Fresh isolated CPython3.12.13/project setup via `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` succeeded (`/tmp/T21d-M11-setup.log`); Nodev26.5.0. Initial focused65 passed9.26s (`/tmp/T21d-M11-focused.log`); root review identified the narrower existing LOG contract, refined before submission. Final focused provider/native binding **72 passed9.03s** (`/tmp/T21d-M11-focused-final.log`). Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` on frozen implementationd5f98f334c2ea4d661cff75358df259e68ecf1cb: **2251 passed,16 warnings in426.44s**, exit0 (`/tmp/T21d-M11-pytest.log`). Root source review found no remaining blocker; no failing assertion waived.
- Done: Confirmed private include/robot_local.h absent without reading/copying secrets. Exact prescribed non-operational SSID/token/OTA flags built all12 defaults successfully79.053s (`/tmp/T21d-M11-builds.log`): rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam, their four OTA variants, bringup,conntest,tofinit,camtest. No product firmware change, so no new opt-in proof required/claimed. Build only, no upload/hardware.
- Done: Coordination unittest30 passed33.013s (`/tmp/T21d-M11-coordination.log`); ownership4 and diff whitespace passed (`/tmp/T21d-M11-ownership.log`, `/tmp/T21d-M11-diff.log`), repeated after handoff edits. Task-local plan validator reports only `Done task has unfinished dependency: T05a` from supplemental T21d status (`/tmp/T21d-M11-plan.log`); not represented as a local pass. Integrator validates synchronized main metadata.
- Next: Integrator review/rebase/independent fullhost/all12/ownership gate, merge if accepted, then resolve T09a REQ-T09a-1 with accepted provider SHA and resume actual queue implementation. No outstanding author request or skipped product check.
- Gotchas: No version1 production marker introduced; actual queue ordering, scheduling, pressure, copied ownership and diagnostic delivery remain T09a acceptance. LOG is checked against its existing public wire contract, not an invented diagnostic schema. Earlier initial/M1–M10 acceptance remains unchanged. All author setup/test/build/coordination processes have exited; physical evidence remains unclaimed.
- Branch state: `/Users/gbernal/dev/RRV2-T21d`, `task/T21d`; base main `1f196cd6bd86601f02fd4c6a759f36071cce8fb0`; root startup `abae306ce778690eeb59aad903b8758daaf02c19`; last implementation `d5f98f334c2ea4d661cff75358df259e68ecf1cb`. This final own-card/inbox handoff commits all intended remaining changes; no intended dirty/untracked files or active author processes remain. **M11 REVIEW / QUIESCENT** after final commit. No further commands, amendments or edits until reassigned.

## Integrator acceptance

- Accepted source `8e74e3adcd5629d00ebd3a84647f92bb831f816e`; tested main `7d5ad54b4a33e6a66a16d7b5ab30223e5108bf22`; merge `f1858adf1be860215305c5fddcc2db520ec3f9ef`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

### M11 independent acceptance

Accepted merge `f1858adf1be860215305c5fddcc2db520ec3f9ef`, source `8e74e3adcd5629d00ebd3a84647f92bb831f816e`, tested main `7d5ad54b4a33e6a66a16d7b5ab30223e5108bf22`. Rootgate15898 passed2251host/16warnings413.27s, all12/ownership4 with stable clean refs. All4 submitted files byte-identical after clean rebase from author review098447a41e87319b07d40c1ad9cfeb93f7fcbb36. Fixture-only change; no new opt-in/production claim. CurrentT21d.json=M11, archivedM10andM10opt-in preserve priorproof. REQ-T09a-1 provider resolved; actual queue acceptance remains pending. No submitted correction quota used.

## Supplemental M12 — priority-aware heartbeat fixture (done)

Resolve REQ-T09a-2 checkpoint48f223147290618fb686cce13c6f51a64af61c30. Initial/M1–M11 acceptance retained. T09a remains blocked/quiescent; T13a owns disjoint estimation paths.

Exact editable scope: host/tests/fixtures/wire/native_callers.cpp heartbeat scenario only, strict queue-version selector and assertion helper; host/tests/contracts/test_network_queue_provider.py only independent helper/selector regressions; this card/inbox. No other historical Owns grant, production changes or unfinished queue imports. Preserve absent/0 exact final-frame assertion; only exact integer1 selects new-window semantics, malformed/unsupported values compile-fail.

Acceptance: capture emitted-frame window before each injected heartbeat; require exactly one newly emitted ACK with exact original correlation/status/bytes/current v2 robot/boot/session identity and contiguous full transport sequence. Existing captureState=false permits no invented STATE. Only independently valid bounded/redacted UTF-8 LOG may trail the ACK. Preserve all six mode1/2 × controlfeatures0/3/15 cases and unchanged authentication, typedCalls/configs/drives/stops checks. Independent actual helper tests cover missing/duplicate/wrong correlation/status/identity/version/mutated ACK, reused old ACK outside window, unexpected/reordered frame, sequence gap, malformed/oversized/unredacted LOG; legacy rejects trailing LOG. Current-main fullhost/all12/coord/ownership independently pass before consumer resumption. No new card or product opt-in claim.

### M12 serialized startup

Root reattached fully merged branch/ff-only main `b5d858b9a02616c00bb95f457c3da5d6d5aa8ef9`; contracts lease reserved. Only exact two M12 fixture/test paths plus own card/inbox assigned. T09a quiescent; T13a disjoint. No implementation in startup.

### M12 final author handoff

- Done: Implemented exactly REQ-T09a-2's two fixture paths plus own card/inbox. Before each injected heartbeat, capture the emitted-frame boundary. Exact integer1 queue declaration requires one new five-byte ACK with original correlation/status, current v2 identity and contiguous full transmission sequence; only independently valid redacted UTF-8 LOG<=1024 may trail. Absent/0 retains the original final-position assertion verbatim; malformed declarations fail compilation. Actual authentication and zero typedCalls/configs/drives/unchanged stops assertions, all six mode1/2 × features0/3/15 cases, other scenarios/source lists/protocol remain unchanged. No STATE acceptance invented while captureState returns false.
- Done: Independent tests compile the exact marked helper and cover legacy/new selection, trailing valid LOG/UTF-8/1024 boundary, missing/duplicate/corrupt ACK, old matching ACK outside the window, wrong correlation/status/length/identity/version, reordered/unexpected output, sequence gaps/repeats and invalid/oversized/unredacted LOG. Structural negatives renumber sequences so unrelated sequence rejection cannot mask their intended defect. Root source review found no blocker. No unfinished queue implementation imported; actual consumer behavior remains T09a acceptance.
- Done: Fresh isolated CPython3.12.13/project setup via `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` passed (`/tmp/T21d-M12-setup.log`); Nodev26.5.0. Focused provider plus actual native callers **124 passed26.20s** (`/tmp/T21d-M12-focused.log`). Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` on frozen implementation3a9b455b0014ee64ba1546b22e531efd039d342a: **2355 passed,16 warnings in393.12s**, exit0 (`/tmp/T21d-M12-pytest.log`). No failed development run or waived assertion.
- Done: Confirmed private include/robot_local.h absent without reading/copying secrets. Exact prescribed non-operational SSID/token/OTA flags built all12 defaults successfully80.353s (`/tmp/T21d-M12-builds.log`): rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam, their four OTA variants, bringup,conntest,tofinit,camtest. Fixture-only change; no new production opt-in build required/claimed. No upload/hardware.
- Done: Coordination unittest30 passed33.257s (`/tmp/T21d-M12-coordination.log`); ownership4/diff whitespace passed (`/tmp/T21d-M12-ownership.log`, `/tmp/T21d-M12-diff.log`), repeated after final handoff edit. Local plan validator reports only `Done task has unfinished dependency: T05a` from supplemental T21d status (`/tmp/T21d-M12-plan.log`); not represented as a local pass. Integrator validates synchronized main metadata.
- Next: Integrator review/rebase/independent fullhost/all12/ownership gate, merge if accepted, then resolve T09a REQ-T09a-2 with accepted provider SHA and resume consumer. No outstanding author request. Queued future M13 work is unassigned here and untouched.
- Gotchas: No version1 marker or production queue changed; strict selector tests use synthetic declarations solely to exercise the actual shared helper. Earlier initial/M1–M11 evidence stays intact. Bounded LOG validation follows the existing public contract, not a new diagnostic format. All author setup/test/build/coordination processes exited; no physical evidence claimed.
- Branch state: `/Users/gbernal/dev/RRV2-T21d`, `task/T21d`; base main `b5d858b9a02616c00bb95f457c3da5d6d5aa8ef9`; root startup `6685f04e7e11b13756d84a3eb5a9f991817b7d6d`; last implementation `3a9b455b0014ee64ba1546b22e531efd039d342a`. This final own-card/inbox handoff commits all intended remaining changes; no intended dirty/untracked files or active author processes remain. **M12 REVIEW / QUIESCENT** after final commit. No further commands, amendments or edits until reassigned.

## Integrator acceptance

- Accepted source `762088b3e4747d265750b63c9006e427111b5534`; tested main `bbee6d57958e1b294a4142113e900fd9d8a27f40`; merge `475eabe5d2574ca5ee2e7a48595a20d811c798d5`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

### M12 independent acceptance

Accepted merge `475eabe5d2574ca5ee2e7a48595a20d811c798d5`, source `762088b3e4747d265750b63c9006e427111b5534`, testedmain `bbee6d57958e1b294a4142113e900fd9d8a27f40`. Rootgate45041:2355passed/16warnings363.67s, all12 and ownership4, stable clean refs. One inspected card-only rebase conflict; all4submittedfiles byte-identical6f7c28c. Exact fixture-only scope, no new opt-in claim. T21d.json now M12; M11 archived. REQ-T09a-2 resolved; actual queue final acceptance remains T09a. No independent correction quota used.

## Supplemental M13 — native configured acquisition/grid contracts and fixtures (blocked)

Resolve committed REQ-T13a-2 (6a0be0a and root D303 clarification) and REQ-T11b-6 (8998263c46bae4cfab1ff0cff20ecf0ba2a75206). Initial/M1–M12 acceptance retained. Both requester trees are quiescent; T09a continues disjoint network work. No new card, production implementation or schema/wire change.

Exact seven editable provider paths:
- contracts/interfaces/estimation.md: native boot-local metadata/readiness and exact lifecycle query below; preserve host/wire Stamp semantics.
- contracts/interfaces/sensors.md: genuine bounded LocalConfig projection/application, async evidence and single-finalizer semantics D301–303/REQ1, not driver implementation.
- host/tests/foundation/test_firmware_lifecycle_seams.py: only strict estimator declaration/new lifecycle helper and necessary public fake/link support. All camera/navigation behavior assertions preserved.
- host/tests/foundation/test_sensor_extraction.py: only exact fake global pointer alias rename and four unavailable public control collaborators/external fake switch specified REQ6. Telemetry strings and namespace fleet unchanged.
- host/tests/control/acquisition_harness.cpp: only six fake pointer references fleet-> become matching new alias; no scenario/assertion change.
- host/tests/control/test_acquisition_scheduling.py: only matching literal HARNESS recovery injection search/replacement pointer name; preserve injected pause and task assertion.
- host/tests/contracts/test_local_grid_provider.py: independent native metadata/lifecycle/helper/collaborator/selector regressions. Own card/inbox also permitted; no other historical Owns path assigned.

Prior-control fixture exception is narrow and serialized: T11b M1's exact seven production paths/newtest exclude these two historical fixtures despite its broader original Owns; requester quiesced for amendment. M13 and any explicitly resumed independent M1 tests must remain disjoint. No other active control task.

Freeze minimal native API: estimation::snapshot(GridSnapshot&) returns bool in service.h with forward declaration; mapping-owned local_grid.h defines value-initializable GridSnapshot with int8_t*cells and size_t capacity, max256x256=65536 cell bytes and metadata separate. Detached complete geometry/revision/odom_epoch/grid_revision, actual boot identity/local acquisition+generation/acquired_us and explicit unknown/gap status; optional real wire Stamp only if genuinely available. No connected identity invented from boot evidence. Query false leaves metadata/backing unchanged. No extra readiness query, allocator, motor hook or schema setting.

Lifecycle acceptance: actual public RRV2_LOCAL_GRID_API absent/0 preserves exact original inert body/source set. Only exact integer1 selects actual estimator service/local_grid + inert navigation with unavailable public config/sensor/state/boot evidence and deterministic clock. Trap heap allocation and motor/driver access;100 bounded begin/service checks, zero AND sufficient65536-cell backing return false with unchanged sentinel metadata/cells, so zero capacity alone cannot explain failure. Synthetic selector/new-helper tests must mask inherited declaration and reject malformed/unsupported declarations. No unfinished consumer imports or test-only production fallback. Actual configured positive behavior remains T13a acceptance.

Sensor SDK acceptance: rename only fake pointer references/assignment to avoid actual namespace fleet collision. Add exact loop-side NOT_READY readLocalConfig, false readRevision, NOT_READY validateReset/finishReset, unchanged outputs/no authority/config mutation. Forward declaration suffices where current main lacks concrete LocalConfig. Explicit test-only RRV2_SENSOR_TEST_EXTERNAL_CONTROL absent/0 supplies default fakes; exact1 omits only those definitions and requires real harness collaborators; malformed values reject, missing extern definitions must not silently pass. Compile/call actual default fake definitions with safe explicit test value types, external positive/negative linkage, public signature and unchanged sentinel tests. Preserve all existing sensor/worker/demand/temporal assertions and current-main independent fullsuite.

Document configure one copied reserved request/result, BUSY pending, idempotent polls, representable rate/all-slot readback/current projection/current real barrier/generation before Ok; worker only copied driver work, control only loop. Ok publishes applied settings while barrier remains held; T13a alone calls finishReset before prepared no-fail grid commit. Pending cancellation/timeout/current-config/USB/recovery fence late proof; consumed success barrier is not required forever. Applied settings are not grid/motion/physical calibration proof. M1 owns actual implementation/final tests.

Full exacthost/all12/coord/ownership/clean committed review and independent integration gate required. Fixture/docs only, no new production opt-in claim. Keep requester requests unresolved until accepted merge SHA.

### M13 serialized startup

Root reattached fully merged branch/ff-only main `a83b0cda19a7e2b208491a74c53e794245aceec9`; contracts lease reserved. Exact seven M13 provider paths plus own card/inbox only. Both requesters quiescent; T09a disjoint. No implementation in startup.


### REQ-T21d-M13-1 — remaining IMU fake-pointer alias consumer

- Target owner: integrator amendment to this existing contracts M13, no new card.
- Exact additional path/scope: `host/tests/contracts/test_acquisition_provider.py:425`, change only `fleet==nullptr` to `sensorFleetFake==nullptr` in the existing IMU diagnostic fake assertion. Preserve every other assertion, public signature, loop/worker scenario and source list.
- Reason/evidence: full current-main author suite on d253d274 ended **2415 passed,16 warnings,2 setup errors in448.25s** (`/tmp/T21d-M13-pytest.log`). Both parameter cases fail compilation at that single reference after the approved shared HARNESS alias rename. A retained old global or macro would recreate the genuine namespace fleet collision or hide it, so no such workaround is appropriate. The seven-path grant does not include this additional prior provider test.
- Interface/acceptance: no interface or behavior change. Existing loop and worker IMU hold/INT no-effect tests compile and retain their exact null-pointer assertion through the approved alias. Full host/all12/coordination/ownership must pass after the precise amendment and provider correction. Existing source/build inputs remain unchanged by this test-only correction.
- Dependency impact: required shared provider compatibility blocks M13 review and therefore the still-unaccepted T11b REQ6/T13a REQ2 resolution. No consumer import or new prerequisite. Resolution: approved main d031cba07cf36e02b74cb2e41eb352dc541473da; exact one-line alias correction applied after root rebase/resumption.

### M13 amendment checkpoint handoff

- Done: Implemented exact seven M13 provider paths plus inbox. Documented boot-local native metadata and detached grid snapshot separately from shared Stamp, retained bounded GridConfig/age/rolling/reset requirements and one genuine finishReset finalizer. Documented actual applied/readback ToF subset and exact projection versus representability semantics. Strict literal absent/0/1 grid/external-control selectors reject malformed expressions/types; original legacy lifecycle body/source set and camera assertions remain unchanged.
- Done: Added unavailable control read ports and explicit effect traps to the grid lifecycle helper,100 iterations, zero and65536-cell backing, seeded grid_revision41/odom_epoch43 and unchanged complete object/backing checks. Dedicated demand facade has independently compared real public types/enums/signatures/layout and aborting set/release. Shared sensor fake has only approved alias references and four default unavailable control definitions; external mode requires all four supplied link symbols.
- Done: Root review found a forward-compatibility issue in explicit test values. Corrected provider tests to compile-probe actual public type completeness, using real LocalConfig/ConfigSnapshot when declared and safe minimal explicit test values only while incomplete. Added synthetic complete/incomplete proof without unmerged M1 imports. Corrected focused provider/lifecycle/sensor/scheduling suite **153 passed25.56s**, exit0 (`/tmp/T21d-M13-forward-focused.log`). Earlier focused runs129/145/150/151 all passed; final pre-review-refinement focused151 passed22.15s (`/tmp/T21d-M13-focused.log`). No assertion was waived.
- Done: Fresh own locked CPython3.12 environment/project setup passed (`UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`, `/tmp/T21d-M13-setup.log`); Nodev26.5.0. Exact full host command on d253d274e06bc38222b410463bbc871d0551dfd9 finished2415pass/16warnings/2setup errors448.25s, exit1. Both failures are the exact outside alias reference in REQ-T21d-M13-1, not waived or represented as a passing full suite.
- Done: Private include/robot_local.h confirmed absent without reading/copying secrets. All12 prescribed dummy-credential default builds passed101.780s on d253d274 (`/tmp/T21d-M13-builds.log`); no upload/physical/extra opt-in claim. The subsequent completeness correction changes only provider tests, not build inputs. Coordination30 passed37.007s (`/tmp/T21d-M13-coordination.log`), ownership9/diff passed, repeated after checkpoint edits. Local plan validator reports known supplemental `Done task has unfinished dependency: T05a` (`/tmp/T21d-M13-plan.log`); not claimed passed.
- Next: Integrator grant the exact one-line prior-provider alias path and rebase retained branch preserving implementation; record resolution SHA, change that assertion, rerun corrected focused/fullhost/all12/coordination/ownership and complete the same M13 card. Do not mark review before full acceptance passes. T11b/T13a consumer requests remain unresolved until provider acceptance.
- Gotchas: All author setup/test/build/coordination processes have exited, including failed full run. No edits in the requested outside path, no unmerged consumer imports or production changes. Synthetic helpers prove fixture behavior, not configured grid/driver/hardware correctness. Main has advanced through accepted T09a while this source gate ran; root handles rebase, never author.
- Branch state: `/Users/gbernal/dev/RRV2-T21d`, `task/T21d`; base main a83b0cda19a7e2b208491a74c53e794245aceec9; startup2c9549906fe76d1f0435eca3b25a6e80763580f9; implementation e7e56c7807d9362a257435f4c7d133502e679665, doc refinement d253d274e06bc38222b410463bbc871d0551dfd9, latest implementation **719711eb11545b46e397043d2239b2c773738ecc**. This card/inbox checkpoint commits all intended remaining changes; no intended untracked/dirty source or author processes remain. **M13 BLOCKED / QUIESCENT** after final checkpoint commit. No further commands/edits/amends until reassigned.

### Integrator exact M13 alias amendment/resumption

REQ-T21d-M13-1 approved after checkpoint2de7ff2ed0119f1b6de477f1c48d2f9fc4546e5e explicit BLOCKED/QUIESCENT. Additional exact editable scope: host/tests/contracts/test_acquisition_provider.py, only line425 fake-pointer assertion `fleet==nullptr` becomes `sensorFleetFake==nullptr`. Preserve all IMU signatures/observations/task/queue/no-effect assertions, source lists and every other scenario. No other historical Owns grant. Full repo search confirms this additional consumer. This approval commit resolves the request; record SHA after rebase.

Root will rebase retained tree onto this amendment (including accepted T09a), then explicitly resume only exact eight provider paths/card/inbox. Implement granted one-line correction and rerun focused/fullhost/all12/coord/ownership final-source gates; no acceptance waiver. Root reviewed actual-header completeness fallback correction719711e, no remaining known source blocker. T11b/T13a remain quiescent; no parallel overlap.


### M13 final author handoff

- Done: Completed all eight exact provider paths and own card/inbox. Native estimation documentation preserves bounded GridConfig, rolling integration/reset and age constraints while distinguishing genuine boot-local metadata from unchanged host/wire Stamp. The public snapshot query uses caller-owned signed-byte backing, complete detached metadata, maximum65536 cells plus configured/compiled metadata/buffer budgets, explicit unknown evidence and unchanged outputs on failure. Sensor documentation specifies copied validated projection, actual all-slot applied/readback subset, final current proof checks and the existing single finishReset finalizer, without claiming unimplemented driver/grid behavior.
- Done: Strict literal absent/0/1 declarations preserve the original inert lifecycle body/source set and select the new public grid helper only for actual declaration1. Tests independently exercise malformed selectors, metadata/backing corruption, sufficient capacity versus unconfigured evidence, heap/motor/reset/config/demand effects, and the exact minimal demand facade's public types/layout/signatures. New lifecycle checks retain100 iterations, both zero and65536 backing, and seeded grid_revision/odom_epoch. All camera/navigation and unrelated fixture assertions are preserved. Default sensor control ports return unavailable with unchanged outputs; external selection requires all four explicit definitions at link time. Public completeness probes avoid redefining future concrete owner types, with independent complete/incomplete cases and no unfinished consumer import.
- Done: REQ-T21d-M13-1 resolved by approved main **d031cba07cf36e02b74cb2e41eb352dc541473da**. Applied only the additional IMU null-pointer alias assertion; all old signatures, observations, task/queue/no-effect assertions and source lists remain unchanged. The prior full development run's2415passes/2setup errors448.25s and correction are retained in the checkpoint above; no failure or assertion was waived. Root reviewed final source/docs/provider with no known blocker.
- Done: Refreshed own locked CPython3.12 project environment after root rebase using `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` (`/tmp/T21d-M13-resume-setup.log`); Nodev26.5.0. Expanded focused provider/acquisition/lifecycle/sensor/scheduling suite **210 passed in48.60s**, exit0 (`/tmp/T21d-M13-final-focused.log`), including both previously failing IMU loop/worker cases.
- Done: Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` on frozen **c624f8636fddc58625bcbe666a96b8269b38d79c** passed **2433 tests,16 warnings in342.24s**, exit0 (`/tmp/T21d-M13-final-pytest.log`). No deselection or unmerged owner source.
- Done: Confirmed private include/robot_local.h absent without reading/copying secrets. All12 prescribed non-operational SSID/token/OTA build environments passed **75.661s**, exit0 on the same final source (`/tmp/T21d-M13-final-builds.log`): rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam, their four OTA variants, bringup,conntest,tofinit,camtest. No upload, hardware or new product opt-in build claim; this provider is fixture/docs only.
- Done: Coordination unittest **30 passed in31.467s**, exit0 (`/tmp/T21d-M13-final-coordination.log`). Ownership **10 paths** and whitespace diff checks passed, including final handoff edits (`/tmp/T21d-M13-final-ownership.log`, `/tmp/T21d-M13-final-diff.log`). Local plan validator still reports only known supplemental `Done task has unfinished dependency: T05a` (`/tmp/T21d-M13-final-plan.log`); this is not represented as a local pass. Integrator validates synchronized main metadata.
- Next: Integrator mirror/rebase/independent final-source host/all12/ownership gate and merge if accepted; then resolve T11b REQ6/T13a REQ2 with accepted provider SHA and resume their actual consumer integration. No unresolved author request or product blocker. Do not claim configured sensor/grid or physical acceptance from synthetic fixture tests.
- Gotchas: Type completeness is detected from actual public headers, not a future-owner version guess. Default grid evidence is deliberately unavailable and mutating operations trap; sufficient capacity must not manufacture readiness. Successful sensor settings leave the genuine barrier held for the one existing consumer finalizer. All author setup/focused/full/build/coordination processes have exited; final process inspection found no pytest/PIO author process. No further source changes after the frozen gate; only this final card/inbox evidence follows.
- Branch state: `/Users/gbernal/dev/RRV2-T21d`, `task/T21d`; tested rebase base **d031cba07cf36e02b74cb2e41eb352dc541473da**, root resume HEAD842ae04e9854c112840f08ab0aaa371fa20eb72e; original startup2c9549906fe76d1f0435eca3b25a6e80763580f9 on a83b0cda19a7e2b208491a74c53e794245aceec9. Last implementation **c624f8636fddc58625bcbe666a96b8269b38d79c**. This final handoff commits all intended remaining card/inbox changes; no intended dirty/untracked files or active author processes remain. **M13 REVIEW / QUIESCENT** after final commit, exact review SHA reported separately. No further commands, edits or amendments until reassigned.

## Integrator acceptance

- Accepted source `bdf441adefecff31f363cacde22056b934032cb8`; tested main `665e25cbe2b49661325fbcd0422e84ca7e1c0f87`; merge `c2fce47794092a5a0cf29d8e1f3b4d46a47e7e97`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

### M13 independent acceptance

Accepted mergec2fce47794092a5a0cf29d8e1f3b4d46a47e7e97, sourcebdf441adefecff31f363cacde22056b934032cb8/testedmain665e25cbe2b49661325fbcd0422e84ca7e1c0f87. Rootgate52541:2433passed16warnings323.27s/all12/ownership10, stableclean. Clean7commit rebase preserved all10 submitted files byte-identical01c6294. Exact eight provider paths only; prior loop/worker IMU assertion retains its semantics under the approved fake alias. Fixture/docs only, no new opt-in or configured production proof claimed. CurrentT21d.json=M13; M12 archived. REQ-T11b-6 andREQ-T13a-2 provider resolved, consumer configured integration remains unaccepted. No submitted correction quota used.

## Supplemental M14 — host backpressure caller and owner boundaries (done)

Resolve REQ-T09b-1/-2 from committed request2f3f2d0e66c7881b88969148667deb0817285446. Its exact request and acceptance are authoritative in the main T09b card. Initial/M1–M13 accepted evidence retained. T09b is blocked/quiescent; T13a pure native kernel is blocked/quiescent; T11b M1 native acquisition work is disjoint. No new card.

Exact eleven implementation/test/doc paths plus this card/inbox only:
- host/rrv2/runtime/server.py: exact integer1–16 capacity/default4, actual command_op propagation, optional guarded consumer admission/routing while critical observation/control/estimation stays inline.
- host/rrv2/runtime/launcher.py: CLI capacity/demo1–16 and demo<=capacity, defaults preserved.
- host/rrv2/runtime/services.py: optional bounded consumer admission with detached original ServiceEvent, cancellation/close/subscription fences and explicit rejection semantics.
- host/rrv2/transport/server.py: ONLY command_slot and begin_command signatures accept keyword-only command_op=None; ignore initially, preserve existing scheduling/correlation behavior. No writer/queue implementation.
- host/rrv2/mapping/state.py and host/rrv2/mapping/live_map.py: exact owner-controlled immediate latest/safety admission plus bounded immutable captured frame/actual pose/integration work and apply boundary; synchronous compatibility wrapper remains. No submap, scheduler/thread, scan-matching algorithm or storage redesign.
- contracts/interfaces/transport.md, contracts/interfaces/gate-adapters.md, contracts/interfaces/mapping.md: exact approved ports/budgets/ownership/legacy limits.
- host/tests/contracts/test_backpressure_provider.py and host/tests/mapping/test_deferred_mapping.py: actual public boundary and compatibility/negative/fencing tests.
No other historical Owns path is assigned; shared fixtures need a concrete request if actual failures expose old assumptions.

Contract choice: keyword is command_op (not purpose, not an alternate spelling). Admission precedes reservation/recording; provider signatures are inert until T09b, and default runtime with absent optional delivery port remains inline. Freeze a closed immutable value alternative and explicit bounded byte/item/retained callback bookkeeping; no arbitrary borrowed objects or unmeasured closures. Runtime/network captured-session adapter never becomes subscriber data. Guard current connection/config/reset/subscription before mutation, preserve original receipt and observation time, and report full/rejected optional delivery as loss without peer-death or false durability. Critical raw STATE/ACK/authority/config/HEALTH admission remains inline; unchanged legacy STATE pose/history/position remains inline.

Mapping exception is solely the required provider boundary after T12a; T21d now explicitly depends on T12a, and T12b+ already follow T21d. MappingWork never exports mutable map/session/grid; capture real existing owner pose evidence and original data at admission, and reject missing genuine alignment in the new deferred path. Existing synchronous legacy adapter behavior and its explicitly unverified/extrapolating compatibility must remain tested distinctly; do not upgrade old clamped odom_at evidence into bounded acquisition alignment. Preserve existing successful outputs without weakening geometry/unknown-motion/reset tests. Validate frame shape/slot/time before latest-state mutation; no stale deferred work can roll latest safety fields backward. Capture map/config/reset context, including relevant in-place settings changes, and reject reuse/reordering where it could replay retired work. Owner-local nonreused bounds may be used, no synthetic wire identity.

Acceptance: fulfill both committed request acceptance sets with current-main real runtime and mapping ports, including default/4/8/16 constructor/CLI validation, opcode propagation/omitted compatibility, pre-admission rejection no mutations, paused fake consumer preserves stopped/ACK/independent ingress, detached original data/time/pose, rejection/loss, cancellation/replacement/reset/close fences and synchronous absent-port compatibility. Compare receive_frame synchronous map results and immediate latest fields with preserved baseline on calibrated/legacy/no-map cases. Explicit missing/unknown pose remains unavailable. Actual async writer/scale/slow-subscriber behavior belongs to T09b, arbitrary blocking CPU/disk behavior to later mapping/storage owners; no false performance/durability claim.

Run exact fullhost/all12/coord/ownership/clean committed handoff before review; root independent gate required. This host-only provider needs no new native opt-in claim. Record design decisions in own inbox; all incoming requests resolve only after accepted merge SHA.

### M14 serialized startup

Root reattached fullymerged retained branch and fast-forwarded to maind80e8733ea9832201006a45257b5b87d6981f6ce; contractslease reserved. Exact eleven M14 provider paths/card/inbox only; requesterT09b/T13a quiescent, nativeT11b M1disjoint. Initial/M1–M13 acceptance retained; no implementation in startup.


### REQ-T21d-M14-1 — characterize the approved narrow mapping exception

- Target owner: integrator amendment to this existing contracts M14. Exact additional path: `host/tests/foundation/test_phase0_boundaries.py`, only its ownership exception logic and independently synthesized positive/negative cases for this approved exception. No production/import-boundary relaxation.
- Evidence: after reading the authoritative M14 scope and T09b requests, ran only `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/foundation/test_phase0_boundaries.py::test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims`. It reports **1 failed in0.05s** (`/tmp/T21d-M14-boundary-repro.log`), specifically `T21d-maintain-shared-fixtures-and-migration-assertions.md: host/rrv2/mapping/state.py belongs to mapping`. The same existing unconditional lane rule also rejects the approved live_map.py grant. The main DAG/ownership amendment does not yet have a corresponding shared characterization branch.
- Proposed exact rule: only the canonical T21d card in the contracts lane may own the two exact M14 paths `host/rrv2/mapping/state.py` and `host/rrv2/mapping/live_map.py`; require its explicit T12a dependency, unique completed mapping T12a prerequisite, and the existing unique mapping successor T12b with its T21d dependency. Preserve all existing T21b/T21d transport and T12b control exceptions and all unrelated lane/shim/import rejection. Do not require the supplemental provider itself or a planned successor already done.
- Acceptance: synthetic positive case plus wrong card/lane, adjacent path/directory wildcard, missing/duplicate/wrong-lane/not-done prerequisite, missing dependency, missing/duplicate/wrong-lane/unserialized successor reject. Both exact paths are exercised. Actual current metadata passes after the amendment; full original ownership/import rejection tests remain. Full M14 product/provider gates still required after implementation.
- Dependency impact: exact required characterization of integrator-approved metadata, not a new behavior provider/card or permission for broad mapping edits. No submitted independent-gate failure occurred. Resolution: main 6c7d827639a1948ec05cdaca790785e906ae7c2a grants this exact characterization; implemented after explicit root resumption.

### M14 request checkpoint handoff

- Done: Read AGENTS, ROADMAP, current M14 scope, authoritative T09b REQ1/2, D313–314, integration rules and relevant runtime/transport/mapping contracts/source. Verified the exact two inert `command_op` additions, default4/exact1–16 capacity, and required mapping-owned immediate-observation/deferred-application boundary. No product/test implementation yet.
- Done: Prepared coherent provider direction: closed immutable built-in `(kind,payload_bytes)` envelope with exact mapping/service tags and canonical bounded bytes keeps the network owner free of runtime/mapping/API imports. Original frame/pose/event data must reside in accounted payload bytes. Runtime delivery uses fixed bounded scalar metadata and weak owner/session references; no hidden retained mutable map, Session or full frame. Mapping decode/apply checks owner-local nonreused work identity, context/config/reset/settings fingerprint and captured genuine pose evidence; legacy synchronous clamped-pose behavior remains separately unverified and unchanged. Root approved this direction without another shared value path.
- Done: Refreshed isolated locked Python3.12 project environment using `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` (`/tmp/T21d-M14-setup.log`, passed). Reproduced exactly the unrecognized mapping ownership grant with one focused test, recorded failure above. No other tests/builds run or claimed at this request-only checkpoint; no process remains.
- Next: Integrator amend only the requested boundary characterization/test path and rebase retained branch; record resolution SHA, implement the strict exception and negative cases, then complete all eleven M14 provider paths plus this characterization. Run actual runtime/mapping tests and exact fullhost/all12/coord/ownership before review. No new card or prerequisite split.
- Gotchas: Do not import mapping/runtime/API from network to classify queued values; existing import restrictions stay strict. Do not queue whole STATE/legacy receive_frame, claim blocking CPU/disk isolation from asyncio, fabricate bounded pose alignment from odom_at clamping, or treat submission as persistence/authority. STOP priority remains T09b; M14 transport changes are signatures only. Shared ownership test currently fails approved metadata; no behavior test is waived.
- Branch state: `/Users/gbernal/dev/RRV2-T21d`, `task/T21d`; base main **d80e8733ea9832201006a45257b5b87d6981f6ce**, integrator startup **9d388a5a93c8f7bdab196724f37226050681984c**. No M14 implementation commit. This request checkpoint contains only own card/inbox; exact SHA reported after commit. All intended changes committed, no author process or intended untracked file remains. **M14 BLOCKED / QUIESCENT** after final checkpoint commit; no further commands/edits until explicitly resumed.

- Checkpoint hygiene: ownership passed2 paths (`/tmp/T21d-M14-checkpoint-ownership.log`); `git diff --check` passed. Only own card/inbox were dirty before this checkpoint commit; no intended untracked file or active author process.

### Integrator approval of REQ-T21d-M14-1

Approved exact additional path `host/tests/foundation/test_phase0_boundaries.py` solely for the requested strict canonical two-path exception and its positive/negative regression cases. This makes twelve M14 provider/test/doc paths plus own card/inbox; all other historical Owns remains unassigned. Require unique completed mapping T12a, direct T12a dependency, unique mapping T12b successor with exact T21d dependency; preserve all previous exceptions and import rules. Request is resolved by this main amendment commit (record full SHA after rebase). No product implementation or test waiver is included.

### M14 implementation checkpoint (gates pending)

- Done: Implemented exact twelve provider paths plus card/inbox: opcode propagation before reservation, exact1–16/default4 capacity, optional closed byte delivery and public per-consumer keys, actual legacy mapping admission/captured application, strict metadata exception. Real legacy and negotiated ConnectionServer tests use its actual Ok(generation) query. Negative decoded target arrays fail before latest mutation; valid bad ranges/status remain observations. Callback/retired-map references are weak and all queued original data stays in bounded bytes.
- Done: Focused current source mapping/runtime/provider/foundation/negotiation/recovery/authority suite **514 passed23.17s** (`/tmp/T21d-M14-focused.log`); all unchanged geometry/time/legacy assertions retained. Development-only test construction failures (deepcopy of frozen mappingproxy, wrong config field/ControlHandle method/state key, overlooked existing nested command slot and HEALTH field position) were corrected to use actual interfaces, not production weakening. Root draft findings on numeric target shape and actual Result generation were corrected and tested. No submitted independent gate failure.
- Next: Freeze implementation, run exact fullhost/all12/coordination/ownership/diff, address concrete failures only; then final review handoff. No full/build pass claimed yet.
- Gotchas: Cooperative legacy-ToF/optional subscription boundary only. Typed mapping and Recorder are inline, no arbitrary CPU/disk isolation claim. Network owns bounded context retirement/cancellation, FIFO, queue scheduling and STOP reserve; no unmerged consumer source imported. Both absent optional delivery and original synchronous mapping preserve existing behavior. Root controls rebase/main.
- Branch state: Existing task/T21d `/Users/gbernal/dev/RRV2-T21d`; rebased base6c7d827639a1948ec05cdaca790785e906ae7c2a, resume20fa89abe5019a96da981a78847e03f960d52c75. Implementation freeze SHA follows this commit. M14 remains in-progress during gates; author is not quiescent.

### REQ-T21d-M14-2 — migrate the existing command-slot test collaborators

- Target owner: integrator exact amendment to existing contracts M14. Additional path: `host/tests/contracts/test_host_transport_migration.py`, only `test_actual_send_enters_slot_before_reservation_and_releases` local `slot` and `reserve` collaborators at107/118.
- Proposed interface: both test doubles accept keyword-only `command_op=None`, assert the actual captured opcode equals `wire.STOP`, and reserve forwards `begin(actual, command_op=command_op)`. Preserve all four success/failure/cancel/before scenarios, existing ordering, sequence/pending/recorder/cancellation assertions, helpers, unrelated tests and global waits. No production fallback or suppression of the required keyword.
- Concrete evidence: exact fullhost on12c4a11985230cc1648a0aa13652d242383c6674 was interrupted during final self-review to correct a separate owned weak-reference edge. It exited2 with **677 passed168.21s**, and exposed the stalled task's `TypeError: slot() got an unexpected keyword argument 'command_op'` before `entered.set()`. The old fixture then waits indefinitely on `entered.wait()`. `/tmp/T21d-M14-pytest.log` retains the complete interrupted result/trace. A bounded independent AST/inspect binding of the two actual nested functions reproduces the same rejection for both signatures without running/hanging the test (`/tmp/T21d-M14-signature-repro.log`). No tests were marked skipped or passing.
- Acceptance: the four original cases run with actual opcode evidence; no reservation/recording before admitted slot, exact existing release/cancellation behavior retained. Run them plus the new runtime/mapping tests and exact complete host/all12/coordination/ownership on final source. Current M14's twelve-path scope does not include this historical fixture despite its broader old Owns entry.
- Dependency impact: required compatibility for the approved provider ABI, within the same card; no new card or consumer import. M14 review and consumer resumption wait for the exact amendment. Resolution: approved main eac22107cde150a6d2382f1f810223e16c3511ac; exact two-fake migration applied after root rebase/resumption.

### M14 compatibility amendment checkpoint handoff

- Done: Frozen provider12c4a11985230cc1648a0aa13652d242383c6674 implements all twelve assigned paths;514 focused tests passed23.17s. Root/network read-only source review identified no ABI blocker. The original transport receipt must later be passed through T09b dispatch; this provider preserves the supplied handler receipt and does not own that transport-body change.
- Done: Final self-review found dead weak-reference versus absent object ambiguity in captured mapping context. Corrected at **4becc1dbcbf97de2568d10c7e93b4ad9cf69cf17**: a previous weak reference matches only a still-present identical object. Regression collects/removes calibrated geometry after admission and requires STALE, zero frames/rays/pending, never legacy fallback. Corrected expanded focused actual provider/mapping/foundation/negotiated/recovery/authority suite **515 passed23.07s**, exit0 (`/tmp/T21d-M14-corrected-focused.log`). No production assertion weakened.
- Done: Exact fullhost was interrupted with SIGINT only to the verified own pytest PID12816;677passed168.21s/exit2, no complete pass claimed. It exposed the outside test-double mismatch recorded in REQ-T21d-M14-2. All12 dummy-credential firmware builds passed82.406s on12c4a11 (`/tmp/T21d-M14-builds.log`), with private header confirmed absent. The later Python mapping/test correction leaves all firmware build inputs byte-identical; these builds are not represented as having run on4becc1d. Root requests final all12 rerun after amendment, together with fullhost. No native opt-in claim for host-only provider.
- Done: Coordination30 passed32.878s (`/tmp/T21d-M14-coordination.log`), ownership14/diff passed and repeated after these notes. Local validator reports only known supplemental `Done task has unfinished dependency: T05a` (`/tmp/T21d-M14-plan.log`), not a claimed pass. Own locked Python3.12 environment setup remains `/tmp/T21d-M14-setup.log`. All setup/focused/full/build/coordination processes exited; no task process remains.
- Next: Integrator approve only the two fake signatures/assertions/forwarding in the requested exact fixture, rebase retained branch, record resolution SHA and resume. Then implement that migration, rerun focused/fullhost/all12/coord/ownership, finish this same M14 card and submit review. No new split/card or unmerged owner import.
- Gotchas: No optional delivery queue/scheduler/STOP priority is implemented here; absent port preserves inline legacy behavior. New legacy-ToF mapping requires real bracket evidence and cannot claim typed or arbitrary blocking CPU/disk isolation. Public generation is ownership only; network must reject retirement itself. The interrupted full run is an author-development result, not a submitted independent gate failure. Requested outside fixture remains unmodified.
- Branch state: `/Users/gbernal/dev/RRV2-T21d`, `task/T21d`; base6c7d827639a1948ec05cdaca790785e906ae7c2a, root resume20fa89abe5019a96da981a78847e03f960d52c75. Implementation12c4a11 and latest correction4becc1dbcbf97de2568d10c7e93b4ad9cf69cf17. This request/card/inbox checkpoint commits all intended remaining changes; exact SHA reported after commit. No intended dirty/untracked file or running author process. **M14 BLOCKED / QUIESCENT** after final checkpoint commit; no further commands, edits or amendments until explicitly resumed.

### Integrator approval of REQ-T21d-M14-2

Grant only `host/tests/contracts/test_host_transport_migration.py` and only the two fakes in test_actual_send_enters_slot_before_reservation_and_releases: add keyword-only command_op=None to slot/reserve, assert the actual wire.STOP opcode in each, and forward the same keyword to captured begin. Preserve every existing cancellation/before-reservation/failure/event/sequence/pending/recorder assertion and all four outcomes. No generic kwargs swallowing or unrelated fixture edit. Current M14 scope is thirteen exact provider/test/doc paths plus own card/inbox; historical broader Owns remains unassigned. This main amendment resolves REQ2; record exact SHA after rebase. Root searched all host tests and found this sole historical method replacement; omitted-keyword directcalls remain supported. No submitted independent-gate failure occurred.

### M14 final author handoff

- Done: Completed exactly thirteen current provider/test/doc paths plus own card/inbox. Runtime/CLI support exact integer1–16/default4 and retain demo2/demo<=capacity. Actual `_send` supplies command_op to the slot and reservation before sequence/pending/record mutation; transport changes remain exactly two inert keyword-only signatures. REQ-T21d-M14-1 resolved main6c7d827639a1948ec05cdaca790785e906ae7c2a with strict canonical two-path metadata exception and negative cases. REQ-T21d-M14-2 resolved main **eac22107cde150a6d2382f1f810223e16c3511ac**; only the two historical local fakes gained explicit keyword/STOP assertions/forwarding. All four original cancellation/failure/before-reservation/order/record assertions remain.
- Done: Optional synchronous admission uses exact immutable tagged canonical bytes<=65536, public mapping/subscriber grouping and2048+body retained accounting. Captured callbacks hold only bounded scalar/hash metadata and weak owner/session/config references; original data/receipt/pose is inside accounted bytes. They require actual public Ok(nonzero_u64) generation and current session/config/reset/owner evidence, arm only after accepted submission and reject duplicate/tampered/stale delivery. Optional rejection reports loss without peer death or cancellation of healthy subscribers. Cancel/close and nonreused subscription identity fence old notifications. HEALTH control precedes optional publication; critical registry/config/reset remains inline.
- Done: Actual mapping admission validates decoded numeric/target shape before latest-state mutation, preserves valid bad measurements as observations, and captures genuine finite increasing<=250ms bracket evidence for deferred legacy integration. Apply uses original data/time/pose/turn classification and fixed owner-local seal/generation/ordinal, never newer history or safety rewind. Reset/settings/config/map changes, duplicate/reordered/cross-owner/tampered work and collected geometry reject; calibrated geometry removal cannot fall back to legacy. Weak captured context cannot retain a retired map. Original synchronous successful calibrated/legacy/no-map behavior and explicitly unverified clamped alignment remain unchanged.
- Done: Real legacy and negotiated ConnectionServer tests consume its actual Result generation query; paused actual mapping plus optional subscriptions preserves latest safety data, inline STOP ACK handling and actual second-connection STATE ingress. Capacity/CLI/defaults, failed pre-reservation admission, byte/item rejection, cancellation/reset/replacement/config/close fences, original immutable receipt/data, subscriber separation, callback retention and HEALTH ordering are covered. Expanded focused suite **609 passed23.04s**, exit0 (`/tmp/T21d-M14-final-focused.log`). Earlier development results/corrections and interrupted677-pass run remain recorded above; none is represented as a completed full pass.
- Done: Refreshed own isolated locked CPython3.12/project environment after root rebase (`UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`, `/tmp/T21d-M14-final-setup.log`); Nodev26.5.0 verified. Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` on frozen **02610c00d041448d7f56fbd3254655952f0da666** passed **2580 tests,16 warnings in327.59s**, exit0 (`/tmp/T21d-M14-final-pytest.log`). No deselection, unfinished consumer imports or acceptance waiver.
- Done: Confirmed private include/robot_local.h absent without reading/copying secrets. On the same final source, all12 prescribed dummy-credential environments passed **14.088s**, exit0 (`/tmp/T21d-M14-final-builds.log`): rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam, four OTA variants, bringup,conntest,tofinit,camtest. No upload/hardware/physical validation or new native opt-in claim; M14 is host-only.
- Done: Coordination unittest **30 passed20.594s**, exit0 (`/tmp/T21d-M14-final-coordination.log`). Ownership **15 paths** and whitespace diff passed, repeated after final handoff edits (`/tmp/T21d-M14-final-ownership.log`, `/tmp/T21d-M14-final-diff.log`). Local plan validator reports only the known supplemental `Done task has unfinished dependency: T05a` (`/tmp/T21d-M14-final-plan.log`); not claimed passed. Integrator validates synchronized main metadata. All setup/focused/full/build/coordination processes exited; final process inspection found no author pytest/PIO process.
- Next: Integrator mirror/rebase/independent final-source host/all12/ownership gate and merge if accepted; resolve T09b REQ1/2 with accepted provider SHA, then resume actual queue integration. No unresolved author request, source blocker or intended follow-up source change. Root/network read-only draft reviews found no remaining provider/ABI blocker; final independent acceptance remains the integrator's responsibility.
- Gotchas: Network owns scheduling/priority/STOP reserve, bounded context count/idle removal, in-flight byte accounting, FIFO and retirement cancellation. Public connection_generation may remain Ok during cleanup and is not permission; network must reject retiring work. T09b also owns passing the original receive timestamp through its delayed dispatch. This provider preserves the supplied handler time. Typed mapping and Recorder remain inline; no arbitrary CPU/disk isolation or durability claim. That deliberate limitation is recorded in Q015/T13b and T15a. No private owner introspection or synthetic boot/calibration/host-age evidence added.
- Branch state: Existing `/Users/gbernal/dev/RRV2-T21d`, branch **task/T21d**; tested rebase base **eac22107cde150a6d2382f1f810223e16c3511ac**, root resume **a5667e352990b8fa7839f3b5a8384f89f3342865**. Original M14 startup9d388a5a93c8f7bdab196724f37226050681984c on d80e8733ea9832201006a45257b5b87d6981f6ce. Last implementation **02610c00d041448d7f56fbd3254655952f0da666**. This final own-card/inbox handoff commits all intended remaining changes; no intended dirty/untracked files or active author processes remain. **M14 REVIEW / QUIESCENT** after final commit; exact review SHA reported separately. No further commands, edits or amendments after explicit quiescence until reassigned.

## Integrator acceptance

- Accepted source `88749e4b7ae93db1a24194822240536bf8d748e4`; tested main `f01b6af487484a6814de5576cccb9683a34e2655`; merge `55fa8a2e03225c7c95f98334643c9a59d166300f`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

### M14 independent acceptance

Accepted merge55fa8a2e03225c7c95f98334643c9a59d166300f, source88749e4b7ae93db1a24194822240536bf8d748e4/testedmainf01b6af487484a6814de5576cccb9683a34e2655. Rootgate2061 passed2580tests16warnings384.25s, all12 firmware builds and ownership15, stableclean. All15 submitted files byte-identical after clean rebase. Exact thirteen provider/test/doc paths plus own card/inbox; both fixture requests resolved with unchanged original assertion strength. Host-only, no new native opt-in/physical proof. T09b REQ1/2 provider resolved; actual network implementation remains its owner. M13 proof archived. No submitted correction quota used.

## Supplemental maintenance M15 — explicit absent-port characterization

Assigned existing contracts owner for REQ-T09b-3 in the authoritative T09b card. M14 is already accepted; preserve every historical acceptance/proof. This assignment allows exactly four source test files, plus this card and own decision inbox:
- host/tests/contracts/test_backpressure_provider.py: only test_absent_optional_port_remains_inline_and_critical_events_never_queued.
- host/tests/contracts/test_host_transport_migration.py: only test_gap_admits_raw_state_keeps_telemetry_and_records_unknown (both parameters).
- host/tests/foundation/test_host_lifecycle_seams.py: only test_successful_dispatch_and_reset_feed_factories_without_raw_credentials.
- host/tests/foundation/test_host_policy_binding.py: only test_typed_delivery_routes_owners_and_detached_estimate.

For each exact historical synchronous/absent-port characterization, explicitly set its actual server transport submit_consumer=None before exercise. Preserve every existing assertion, all negative/identity/control/cancellation/unknown-displacement/recording/redaction/immutable data expectations, and the first scenario’s later Paused present-port test. No production/codecs/runtime/mapping/network/prior-networktest edits; broader historical Owns is not permission. No selector to skip assertions, delayed polling workaround or imported unmerged T09b source. Existing public absence contract must pass independently on current main. T09b owns actual queued integration/critical HEALTH/reset regressions and exact prior-network ordinary-capacity migration separately.

Acceptance: all five requested cases pass independently with unchanged assertions; existing explicit-present M14 provider tests stay green. Run exact fullhost/all12/coordination/ownership/diff, complete own handoff/inbox and submit review/quiescent. Host-only fixture change, no new native opt-in or physical claims. REQ3 resolves only after root independent gate/merge. Retained T21d branch fully merged/no owner worktree or lease at serialized startup; no newcard or split. T09b is quiescent during amendment and can later resume disjoint owned completion by root instruction; T13a active native service paths do not overlap.

### M15 serialized startup

Root reattached fullymerged retainedbranch and ff-only main342d5bafb4654563e774f24309d95f119145b36c; contractslease reserved. Exact4 testsetup paths plus owncard/inbox only. T09b quiescent amendment complete; no productchange/newcard/nativeclaim.

### M15 final author handoff

- Done: Implemented exactly four fixture setup lines in the four assigned scenarios, each explicitly setting its actual server transport `submit_consumer = None`. The parameterized legacy-gap scenario retains both outcomes. Every pre-existing assertion, helper, identity/control/order/cancellation/unknown-displacement/recording/redaction/immutable-data check is unchanged; the first scenario still installs its later Paused collaborator and proves critical reset stays inline. No production, protocol, network-owner, timeout, generic selector or unmerged-consumer change. Root's exact M15 scope and authoritative REQ-T09b-3 are fulfilled independently on current main.
- Done: Fresh isolated CPython3.12.13/project environment via `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` passed (`/tmp/T21d-M15-setup.log`); Nodev26.5.0 verified. Initial four-file focused invocation produced194passes/1failure3.28s because an unchanged config-fence test imports `test_geometry` and that test module was not collected (`/tmp/T21d-M15-focused.log`). No source was changed for this test-collection context. Reran with the existing geometry helper module included: **256 passed3.03s**, exit0 (`/tmp/T21d-M15-focused-complete.log`), covering all five requested cases and the explicit-present M14 provider tests. The exact full suite includes that module normally.
- Done: Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` on frozen **77dc82ff67e04c15894ddf3afcf32d1dc60fc1d4** passed **2632 tests,16 warnings in440.57s**, exit0 (`/tmp/T21d-M15-pytest.log`). No deselection, skipped acceptance, additional test scaffold or unmerged T09b import.
- Done: Confirmed private include/robot_local.h absent without reading/copying secrets. All12 prescribed non-operational SSID/token/OTA build environments passed **77.292s**, exit0 on the same source (`/tmp/T21d-M15-builds.log`): rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam, four OTA variants, bringup,conntest,tofinit,camtest. No upload/hardware/physical evidence or new native opt-in claim; this maintenance is fixture-only.
- Done: Coordination unittest **30 passed32.717s**, exit0 (`/tmp/T21d-M15-coordination.log`). Ownership **6 paths** and whitespace diff passed, repeated after final handoff edits (`/tmp/T21d-M15-ownership.log`, `/tmp/T21d-M15-diff.log`). Local plan validator reports only the known supplemental `Done task has unfinished dependency: T05a` (`/tmp/T21d-M15-plan.log`); not represented as a local pass. Integrator validates synchronized metadata. All setup/focused/full/build/coordination processes have exited; final process inspection found no author pytest/PIO process.
- Next: Integrator review/rebase/independent fullhost/all12/ownership gate, merge if accepted, then resolve requester REQ-T09b-3 with the accepted merge SHA and resume its actual queued integration. No unresolved author request, source blocker or further source change planned. Requester production behavior and exact prior-network capacity assertions remain its own scope.
- Gotchas: These historical tests deliberately exercise the existing absent-port compatibility path; they do not disable real queue coverage elsewhere. Current-main success proves fixture compatibility, not future queue activation. The initial focused collection failure is recorded honestly and is not a submitted independent-gate failure. No existing assertion or old proof was removed.
- Branch state: Existing `/Users/gbernal/dev/RRV2-T21d`, **task/T21d**; base main **342d5bafb4654563e774f24309d95f119145b36c**, integrator startup **5bc06d94d9eace9c2ca9c4785424d2291bb4ee82**. Last implementation **77dc82ff67e04c15894ddf3afcf32d1dc60fc1d4**. This final card/inbox handoff commits all intended remaining changes; exact review SHA reported separately. No intended dirty/untracked file or active author process remains. **M15 REVIEW / QUIESCENT** after final commit. No further commands, edits or amendments after explicit quiescence until reassigned.

## Integrator acceptance

- Accepted source `e453ed45dcb1be56fffea9fdf9ccbad414e3f49a`; tested main `356a0af173b8cdfbc24a33b3b87ea261e779a9a4`; merge `5f0368bb758cdc787540411832ef6850cff5e675`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

### M15 independent acceptance

Accepted merge5f0368bb758cdc787540411832ef6850cff5e675; root sourcee453ed45dcb1be56fffea9fdf9ccbad414e3f49a/testedmain356a0af173b8cdfbc24a33b3b87ea261e779a9a4. All6 submittedfiles byte-identical after inspected card-only rebase;2632tests16warnings413.30s, all12 builds, ownership6 stableclean. Exactly four absent-port setup lines, all assertions unchanged. REQ-T09b-3 resolved; hostfixtureonly no newnativeopt-in or physicalclaims. CurrentT21d.json=M15, priorM14proofarchived.

## Supplemental maintenance M16 — committed native configuration query

Assigned existing contracts owner for exact REQ-T13a-3 in authoritative main T13a card, checkpoint e402b01e4647aa55c24d86d2925fe8fe5bff54e0/source5218b324385ad06af2d74a58a979d8f260596048. T13a is BLOCKED/QUIESCENT with one retained actual immediate-reader regression. T11b M1 fully accepted/control lane free; this explicit temporary serialized exception grants exactly six provider paths plus own card/inbox:
- include/control/service.h — additive public bool configurationMatches(const protocol::Revision&) only.
- src/control/service.cpp — bounded synchronized committed-revision publication/query through existing MotorPublication adapter only.
- contracts/interfaces/control.md and contracts/interfaces/estimation.md — exact new query/linearization contract.
- host/tests/foundation/test_firmware_lifecycle_seams.py — only exact GRID_UNAVAILABLE false public collaborator/link support; all current assertions remain.
- host/tests/contracts/test_configuration_revision_provider.py — new actual-owner and unavailable-provider tests.

No other historical Owns grant applies. No motor, driver, parser, schema, protocol or consumer edits; no new issuer/counter or newcard. T09b final host/network checks are disjoint, and T13a stays quiescent until acceptedprovider. No control lane task launches during this maintenance. Existing dependency order already serializes all affected native control ownership; validate symbolic overlap unchanged.

Acceptance: implement the exact complete committed Revision comparison with bounded nonblocking reader, false beforeconfigured/tentative/contended/mismatch, and no reader access to engine/parser/motor/driver/ordinary unsynchronized fields. Minimal reviewed design uses separate atomic try-lock: MotorPublication.enter acquires once before motor barrier; a failed cache/motor entry preserves old proof without hidden effects. Hold through tentative transaction so queries immediately returnfalse; leave caches final engine->active (or unavailable if blocked), releases motor barrier then cache. Never advertise publish(candidate), which precedes durable selection. Successful rollback restores only actual oldrevision; failed/ambiguous rollback staysunavailable. FullRevision has twoU32+hash32; no separate publicationidentity is necessary or to wrap. Alternative equally small correct bounded synchronization needs recorded rationale.

Actual owner tests cover unconfigured/corrupt/valid recovery, exact fullrevision and wrong eachfield, tentative write/verify/publish/select/rollback queries, oldrevision rejection immediately afternewcommit, successful/failed rollback, failedmotorentry preservingoldproof, reader-held contention preventing writer effects, independent heldmotorlock notblockingquery, real bounded threaded/interleaving data-race checks and no allocation/control effects fromquery. The unavailable collaborator must returnfalse without effects; preserve existing sourcecoverage/outputunchanged checks. Reuse existing actualcontrol SDK/harness definitions read-only; do not modify their files. Test providers independently onmain, never importunmergedT13a.

Consumer semantics: T13a checks this public proof before non-failing detached snapshotcopy; successful query is linearizationpoint, returnedrevision stays explicit and never grantsfuturemotion. It retains its failing immediate-reader regression until acceptedprovider/rootresumption. Exact fullhost/all12/coordination/ownership/diff required; because nativeprovider changes, also actualPlusmode1/CAMmode2 and recorded resource bounds. Complete handoff/inbox then REVIEW/QUIESCENT. Physical calibration/timing unvalidated.

### M16 serialized startup

Root reattached fullymerged retainedbranch/ff-only main36bd78ffeea3b3b11d1e659d2b22e7753dcefbaf, contractslease reserved. Exact sixproviderpaths+owncard/inbox only. No othercontrolwork; T13arequesterquiescent, T09bfinalchecksdisjoint.

### M16 implementation checkpoint

- Done: Six exact provider paths implemented plus own card/inbox. Complete committed-revision cache/query, final MotorPublication leave publication and false unavailable lifecycle collaborator; current public docs define linearization and unchanged loop-only interfaces. No outside request or unfinished consumer import.
- Done: Focused actual-provider/config/lifecycle suite185passed31.04s (`/tmp/T21d-M16-focused.log`), including ASan/UBSan and ThreadSanitizer real-thread tests. Initial local harness compilation exposed renamed-main implicit-return warning and a nonexistent draft fake method; corrected entirely inside the new test before these successful checks. Actual control SDK source/harness files remain unchanged.
- Next: Exact fullhost/all12/Plusmode1/CAMmode2/coordination/ownership/resource gates then final review handoff. No hardware or physical proof.
- Gotchas: Cache is unavailable under contention or throughout tentative transaction; detached snapshot query success is an instantaneous proof, never an ongoing motion grant. Native consumer remains T13a work after provider acceptance.
- Branch state: Existing task/T21d base36bd78ffeea3b3b11d1e659d2b22e7753dcefbaf/startupa0a979937c33e3375bf35eb916562af7964876de. In-progress, not quiescent; full gates pending.

### M16 bounded target synchronization correction

- Done: Target disassembly identified byte atomic_flag compiler retry loops in5868000. Root-approved correction uses one naturally aligned always-lock-free32-bit strong CAS plus release store, preserving cache→motor ordering/failedentryproof and adapting only the new private-contention test. Actual Plus object query has one S32C1I and no backward retry edge; final CAM/opt-in resource verification pending.
- Done: Corrected focused185passed30.97s (`/tmp/T21d-M16-final-focused.log`), including real transaction/rollback/recovery/interleaving and both TSan scenarios. Initial fullhost intentionally interrupted via SIGINT only to verified own PID72377:313passed42.66s/exit2 (`/tmp/T21d-M16-pytest.log`), no complete pass claimed. Initial all12passed73.538s (`/tmp/T21d-M16-builds.log`); final all12 already rerunning. Coordination30passed26.820s, ownership8/diffpass, known local supplemental validator mismatchT05a recorded separately.
- Next: Final frozen-source exact fullhost/all12+actualPlus1/CAM2 and resource evidence; final handoff review only after all required checks exit successfully.
- Gotchas: Compiler instruction inspection distinguishes lock-free atomic_flag from a bounded machine-code attempt. No submitted independent-gate failure, outside edit, new identity or consumer import.
- Branch state: Same assigned tree/base/startup; in-progress, no quiescence yet. This correction will be committed before final fullhost gate.

### REQ-T21d-M16-1 — bound the existing snapshot callee guard

- Target owner: integrator-approved existing contracts M16 provider, with exact temporary sensor-owner exception; native sensor/requester work is quiescent. Request only `src/sensors/service.cpp` TryGuard and its four publication/input/command/config lock definitions. Existing assigned `host/tests/contracts/test_configuration_revision_provider.py` can prove the actual guard/source/harness compatibility; no other fixture path requested.
- Reason: root independently inspected accepted actual Plus sensor object. Its byte atomic_flag TryGuard compiles to S32C1I at0x4a plus backward retry branches0x55→0x41 and0x66→0x2d. This guard is directly in the T13a detached snapshot sensor-proof callee, so the new configuration query alone cannot establish the required bounded reader path. No physical timing or broad unrelated-atomic claim is inferred.
- Proposed interface: no public signature/API change. Replace only the four guard locks and TryGuard acquisition/release with naturally aligned always-lock-free32-bit strong compare/exchange once and release store. A tiny owner-local wrapper may preserve existing private test_and_set/clear call compatibility if required. Keep exact contention/unavailable semantics, scheduling, data/cache publication, driver/SDK calls, command admission/completion and all sensor algorithms unchanged. No retry loop, new counter/issuer or generic atomic redesign.
- Acceptance: actual production Plus and CAM object disassembly demonstrates one S32C1I/no software retry in the guard path; source-derived actual guard contention/interleaving/TSan tests plus accepted actual sensor SDK/harness coverage remain green without unfinished T13a imports. Preserve unavailable/unchanged-output behavior. Then rerun final exact fullhost/all12/actualPlusmode1/CAMmode2/coordination/ownership/diff/resource evidence for complete M16. No existing assertion weakened and no acceptance waived.
- Dependency impact: same retained M16 card/lease and existing serialized native sensor provider exception; requester T13a remains blocked/quiescent until accepted M16. No new card/split or concurrent owner edit. Request unresolved until main amendment/resolution SHA; requested source remains unmodified.

### M16 amendment checkpoint handoff

- Done: Current owned implementation **777e2d3** provides full actual committed Revision query with one aligned32-bit CAS and final Engine publication only at MotorPublication.leave. Exact six source/doc/test paths plus own notes; required sensor guard fix is requested above and not edited. Complete old/genuine recovery, durable selection/rollback, cache/motor contention, interleaving and TSan coverage is in assigned new provider test.
- Done: Corrected focused185passed30.97s (`/tmp/T21d-M16-final-focused.log`); corrected all12 dummy builds passed31.615s (`/tmp/T21d-M16-final-builds.log`). Plus and CAM current production object evidence in `/tmp/T21d-M16-target-resource.log`: cache48 static bytes (reserved64 in totalbudget), query32-byte own frame, one S32C1I/no retry, only bounded32-byte Hash-equality helper call. No new opt-in build has run yet; still required after amendment.
- Done: Fresh own locked CPython3.12 project environment installed (`/tmp/T21d-M16-setup.log`). Prior source5868000 initial fullhost intentionally interrupted at313passed42.66s/exit2 and initial all12passed73.538s, recorded above. Corrected777e2d3 fullhost started just before root requested guard-audit pause; SIGINT only verified own PID76125 stopped it at286passed19.24s/exit2 (`/tmp/T21d-M16-final-pytest.log`). Neither interrupted run is a full pass or submitted independent-gate failure.
- Done: Coordination30passed26.820s; known local supplemental validator reports only DoneT05a→unfinishedT21d mismatch (`/tmp/T21d-M16-plan.log`). Ownership8/diff passed and repeated after this request. Private header was confirmed absent before both build runs; no secrets read/copied. Every setup/focused/full/build/coordination process exited and session completion was collected; final process inspection found no author pytest/PIO process.
- Next: Root grant only the requested exact sensor guard definitions on main, preserve source at rebase, record resolution SHA and resume this same M16. Implement/test that narrow bound, then final frozen-source fullhost/all12/Plus1/CAM2/coord/ownership/resource gates and review handoff. No additional scope or new prerequisite card.
- Gotchas: C++ lock-free byte atomics may still lower to a target software retry loop; actual target inspection is necessary for this bounded-reader requirement. Current control query is corrected, but T13a snapshot's accepted sensor callee still needs the approved owner amendment. Native mapping consumer/its own guard remain T13a work. No unsupported physical/calibration/latency claim.
- Branch state: `/Users/gbernal/dev/RRV2-T21d`, **task/T21d**, base36bd78ffeea3b3b11d1e659d2b22e7753dcefbaf/startupa0a979937c33e3375bf35eb916562af7964876de. Last implementation **777e2d3**; this own-card/inbox request checkpoint commits all intended remaining changes and exact SHA is reported separately. No intended dirty/untracked file or author process remains. **M16 BLOCKED / QUIESCENT** after this commit; no commands, edits or amendments after explicit quiescence until reassigned.

## Integrator approval of REQ-T21d-M16-1

Checkpoint4a2ad9aa581a6a2345bf849524fd83f0ba5bfded explicitly BLOCKED/QUIESCENT; correctedsource777e2d3/185focused/all12 but no completefinalfullhost oropt-ins. Grant exactly src/sensors/service.cpp and only TryGuard and its publication/input/command/config lock definitions to replace retrying byte atomic_flag with aligned32-bit one-CAS-attempt/release-store synchronization. A tiny owner-local wrapper may preserve existing private .test_and_set/.clear test-call signatures without preserving retry behavior; do not edit SDK/driver/scheduling/acquisition/publicAPI or unrelatedatomics. Existing new contracts/test_configuration_revision_provider.py owns additive actualsensor guard/source regressions and target disassembly evidence. No other fixture permission. Preserve lockownership/no-unlock-afterfailedacquisition, memoryordering/copy/output-unchanged/contention/workerbehavior; run allprioractualsensor/control tests plus fullgates. Confirm actual target guard has no CASretrybackedge and account changedlockstorage. Existing T13a owns its own Guard change afterresumption; no mappingimplementation edit here.

Evidence: rootobjdump of retainedPlus src/sensors/service.cpp.o shows TryGuard byteCAS at0x4a withbackedges0x55→0x41 and0x66→0x2d; this is a required snapshotcallee, not merely speculative timingevidence. Currentcache query corrected32CAS hasoneS32C1I/32Bframe/cache48B onPlus/CAM. This amendment completes the same boundedpublicationprovider; no newcard or broadatomicmigration. Noothercontrol/sensorauthoractive; networkfinalgate disjoint. Record this approvalSHA as requestresolution afterrootrebase, then resumecompleteM16 all6original+1additionalexactsourcepaths.

## M16 amended resumption after root rebase

REQ-T21d-M16-1 is approved and resolved by main 73b33e76facbbeb8e90be2aa75d0b7575594dfb3. Root inspected all four replay conflicts and preserved complete approved card/history. All seven non-card submitted source/test/inbox files remain byte-identical to checkpoint 4a2ad9aa581a6a2345bf849524fd83f0ba5bfded. Resume the six original assigned provider paths plus the exact sensor TryGuard/four-lock definitions, with tests in the already-owned provider test. Run complete final fullhost/all12/Plus1/CAM2/coordination/ownership and record target guard/resource proof before review. Main original T21d remains done; this branch-local in-progress state is supplemental M16. No author process is active at handoff.

REQ-T21d-M16-1 author resolution: main **73b33e76facbbeb8e90be2aa75d0b7575594dfb3**, root resumption677f86d. Applying only the approved TryGuard/four-lock definitions; tests remain in the assigned new provider test.

### M16 final author handoff

- Done: Completed exactly seven approved provider paths plus own card/inbox. `control::configurationMatches(const protocol::Revision&)` reads only the synchronized complete actually committed revision cache (bothU32 fields/all32 hashbytes), without Engine/parser/storage/motor access, allocation or reader retries. One aligned always-lock-free32-bit strong CAS attempt handles both readers and writer entry. Failed cache/motor entry preserves old proof; cache remains unavailable throughout tentative transaction and rollback; only final Engine active() at MotorPublication.leave populates it, with motor release preceding cache release. Successful rollback restores actual old revision; failed/ambiguous recovery/rollback remains unavailable. Existing loop-only ports/transaction/control behavior otherwise remain unchanged.
- Done: REQ-T21d-M16-1 resolved by main **73b33e76facbbeb8e90be2aa75d0b7575594dfb3**. Only sensor TryGuard and its four lock definitions use the same bounded word-CAS pattern. Existing private test_and_set/clear calls and memory ordering remain compatible; failed acquisition cannot unlock another owner. No driver/SDK/scheduling/acquisition/public sensor API or unrelated atomic changed. Exact GRID_UNAVAILABLE adds only the false query collaborator; all old lifecycle assertions/source lists remain. Docs define query linearization and explicit revision/no future-motion guarantee; actual T13a consumption remains requester-owned after accepted merge.
- Done: New tests use accepted real service/Engine/NVS/parser/validation/motor code, local SDK fault injection and explicitly synthetic validated documents. They cover initial/corrupt/valid/fallback recovery; wrong epoch/calibration/everyhashbyte; tentative write/readback/publish/select/leave queries; immediate old-proof retirement; successful/failed/ambiguous rollback; actual failed motor entry; reader-held cache preventing motor entry; independently held motor barrier not blocking query; no query allocation/control effects; deterministic actual transaction/reader interleavings and TSan. Exact production sensor guard definitions additionally run with ASan/UBSan/TSan, all four locks, failed-guard ownership and concurrent coherent-copy checks. Existing actual sensor/configuration/control/lifecycle tests stay unchanged. Expanded focused **295 passed48.86s**, exit0 (`/tmp/T21d-M16-resumed-focused.log`).
- Done: Refreshed isolated locked CPython3.12.13 project environment with `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` (`/tmp/T21d-M16-resumed-setup.log`); Nodev26.5.0 verified. Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` on final **69d75d5731c5cd9eee5f954797b1d332562812e3** passed **2649 tests,16 warnings in416.48s**, exit0. Author final fullhost log is **`/tmp/T21d-M16-complete-pytest.log`**. Earlier `/tmp/T21d-M16-pytest.log` and `/tmp/T21d-M16-final-pytest.log` are intentionally interrupted historical runs, never final proof. No deselection, unmerged consumer import or waived assertion.
- Done: Private include/robot_local.h confirmed absent without reading/copying secrets. All12 prescribed dummy-credential environments passed **33.387s**, exit0 (`/tmp/T21d-M16-resumed-builds.log`) on the final source bytes subsequently committed69d75d5: rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam, their four OTA variants, bringup,conntest,tofinit,camtest. Actual production **Plus mode1 passed9.323s** (`/tmp/T21d-M16-plus-mode1.log`) and **CAM mode2 passed7.637s** (`/tmp/T21d-M16-cam-mode2.log`) on the committed final source, using only dummy flags plus RRV2_PROTOCOL_MODE=1/2. Switching PlatformIO flags removed prior-environment artifacts before capture, so Plus1 was rebuilt successfully8.438s solely to retain final disassembly (`/tmp/T21d-M16-plus-mode1-resource.log`). No upload/hardware/physical validation.
- Done: Both actual opt-in target resource/disassembly logs **`/tmp/T21d-M16-rrv2-target-resource.log`** and **`/tmp/T21d-M16-rrv2_cam-target-resource.log`** show one S32C1I/no backedge across acquisition in control query, writer entry and sensor snapshot, and release stores/destructor without retry. Query own frame32 bytes; control cache48 static bytes within its64-byte reservation included in existing total configuration budget. Four target sensor word locks occupy16 bytes versus original4, a12-byte increase (`/tmp/T21d-M16-lock-size.log`). Actual sensor snapshot own frame0x450=1104 bytes remains bounded; this is compiler frame evidence, not physical stack high-water. Plus1 RAM176064/327680,flash970409/6553600; CAM2 RAM175792/327680,flash1048405/3342336. No extra heap backing, publication counter or issuer.
- Done: Coordination unittest **30 passed25.244s**, exit0 (`/tmp/T21d-M16-complete-coordination.log`). Ownership **9 paths** and whitespace diff passed and repeated after final notes (`/tmp/T21d-M16-complete-ownership.log`, `/tmp/T21d-M16-complete-diff.log`). Local validator reports only known supplemental `Done task has unfinished dependency: T05a` (`/tmp/T21d-M16-complete-plan.log`); not represented as a pass. Integrator validates synchronized main metadata. All setup/focused/full/build/opt-in/coordination processes exited and session completion was collected; final process inspection found no author pytest/PIO process. Earlier draft compilation corrections and intentionally interrupted gates remain honestly recorded above; no submitted independent-gate failure quota was used.
- Next: Integrator mirror/rebase and independent final-source fullhost/all12/Plus1/CAM2/ownership gate, merge if accepted, then resolve T13a REQ3 and resume its actual immediate-reader regression/query integration and its own guard correction. No unresolved author request, outside edit or source blocker. Current source is independent of the later T09b merge; root will include its accepted tests during rebase/gate.
- Gotchas: Query success is an instantaneous committed-revision proof, not an ongoing motion grant or proof of physical calibration/acquisition age. Sensor guard scope is exactly four shared guards, not a broad atomic/driver timing audit. T13a must retain all its original boot/generation/age/ToF/odometry/capacity fences and no-fail detached-copy semantics. All physical calibration, stack high-water and hardware timing remain unvalidated.
- Branch state: Existing `/Users/gbernal/dev/RRV2-T21d`, **task/T21d**. Original M16 base36bd78ffeea3b3b11d1e659d2b22e7753dcefbaf/startupa0a979937c33e3375bf35eb916562af7964876de; final author tested base **73b33e76facbbeb8e90be2aa75d0b7575594dfb3**, root resume677f86d. Last implementation **69d75d5731c5cd9eee5f954797b1d332562812e3**. This final own-card/inbox commit includes all intended remaining changes; exact review SHA reported separately. No intended dirty/untracked file or active author process remains. **M16 REVIEW / QUIESCENT** after final commit; no commands, edits or amendments after explicit quiescence until reassigned.

## Integrator acceptance

- Accepted source `baa1320f2ec16290d47918d8667badbab9706038`; tested main `28df5c5b6158ca944ab6dd33e83a69d615ec8ccb`; merge `980697edc5b51a9a3c30227001ce88e9af50253a`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

## Maintenance M17 — active radio projection and shared SDK support

Assigned existing contracts owner for exact REQ-T10a-1 in the authoritative main T10a card, quiescent checkpoint1f68a3f04cda61baa7155f8a2325fb432bea9cd5. Read its complete request and C++11 clarification. M16 is already independently accepted; this is separate maintenance, not additional M16 scope or a new card. T10a remains blocked for native consumption; T13a is active only in disjoint estimation-owned paths. No other native control/sensor task may start during M17.

Exact eleven provider paths plus this card/inbox:
- include/protocol/features.h — bounded RadioConfig and backward-compatible optional PolicyConfig field/value validation.
- include/control/configuration.h — detached active Values radio field only.
- src/control/config_validation.cpp — project fully validated canonical radio values only; preserve existing schema acceptance and algorithms.
- src/control/service.cpp — readPolicyConfig copies committed active radio/revision together only. Preserve M16 synchronization and all other control behavior.
- contracts/interfaces/types.md, contracts/interfaces/gate-adapters.md, contracts/interfaces/transport.md — exact public projection/readiness/SDK boundary semantics.
- host/tests/contracts/test_radio_config_provider.py — new actual canonical validation/commit/recovery and SDK adapter tests.
- host/tests/foundation/test_native_network_binding.py — additive fake IPAddress/config/five-argument begin and ESP_WIFI header model, plus header emission only. Preserve old two-argument begin instrumentation and all assertions.
- host/tests/contracts/test_native_negotiated_callers.py, host/tests/control/test_config_activation.py — emit accepted shared esp_wifi.h fake only, no scenario/assertion edits.

No other historical Owns applies. The five network fixture builders are T10a-owned and deliberately excluded: they will emit the same accepted header after provider acceptance. This avoids reverse dependency cycles and concurrent ownership. No schema/wire/app/network implementation/driver change, no timer expansion under Q008, no new source-link or translation-unit expansion. Existing T04b→T21d→later control ancestry serializes native control exceptions; validation must remain zero-overlap.

Acceptance incorporates all REQ1 requirements: frozen bounded copied RadioConfig types/enums/finite binary64 requested power/IPv4/BSSID semantics, active-only immutable value+revision publication from actual canonical validation and recovery; staged/rejected candidates never leak, false leaves output unchanged, preserved memory assertions. Absent optional field retains existing behavior. Actual C++11 -Wextra/-Werror four-argument brace call sites and {} must compile unchanged: a minimal constructor is allowed if trailing aggregate field warning/default-initializer rules require it. Document value initialization/layout; no global warning suppression or broad caller migration. No SDK types/pointers/secrets in contract.

Test valid field parity, static/DHCP and optional hints, fractional TX/max-modem, invalid enums/NaN/ranges/subnet/canonical absence; actual active commit, rejected/staged unchanged projection, recovery/fallback exact revision; requested settings never imply SDK readback or physical evidence. Shared fake models exact pinned public PS/bandwidth/TX get/set signatures/returns plus copied BSSID/IP and five-argument begin delegation; test deterministic return/readback failure and old instrumentation compatibility independently of unfinished T10a. Existing fixture assertions unchanged. Pass exact fullhost/all12/Plusmode1/CAMmode2/coordination/ownership, resource evidence, then review/quiescence.

### M17 serialized startup

Root reattached fully merged retained branch and fast-forwarded to main 242f39ec8bd99d545815b2bbcbf696f5f112177f. Contracts lease reserved; no other control/sensor task active. T13a estimation-owned final gates are disjoint; T10a requester remains blocked/quiescent. Exact eleven M17 provider paths plus own card/inbox only; no historical wider grant or new card. All new acceptance and full gates required.

### M17 implementation checkpoint

- Done: All eleven assigned provider paths implemented plus own inbox/card, with no network/application/schema/timer changes. Frozen names and C++11 compatibility documented; actual canonical active publication, failed/staged isolation and requested-vs-applied distinction tested. Exact shared fake/header emissions preserve all old assertions/instrumentation. No outside-path request.
- Done: Expanded compatibility/provider200passed66.14s (`/tmp/T21d-M17-final-focused.log`); final49-provider cases passed13.96s (`/tmp/T21d-M17-final-provider.log`), including last binary64 precision and absent-canonical-radio tests. Earlier draft17pass2fail corrected only new fixture document name (4609→within4608 bytes) and abort's zero-hash envelope; no product cap/validator change. Fresh isolated locked project environment installed successfully (`/tmp/T21d-M17-setup.log`).
- Next: Freeze source, exact fullhost/all12/Plus1/CAM2/coordination/ownership/resource checks, then complete REVIEW handoff. No physical radio operation/evidence.
- Gotchas: Values are requested settings only; network owns actual SDK application/readback and its five fixture emissions after provider acceptance. Existing loop-only readPolicyConfig and M16 synchronization remain unchanged; general Q008 timer projection stays excluded.
- Branch state: Existing task/T21d base242f39ec8bd99d545815b2bbcbf696f5f112177f/startup402af81. In-progress; source freeze pending this implementation commit, full gates not yet complete.


### REQ-T21d-M17-1 — measured detached context budget

- Target owner: integrator/contracts, same existing M17 assignment; pending exact main amendment.
- Exact requested path/change: `host/tests/foundation/native_session_policy.cpp`, only `static_assert(sizeof(ProtocolContext) <= 160, "small detached policy context")` to bound168. No Python fixture, source list, other static assertion or product change requested.
- Reason/evidence: Required copied optional RadioConfig enlarges the old128-byte ProtocolContext to168 bytes on both host and actual Xtensa compiler after natural field ordering. RadioConfig is32 bytes, PolicyConfig96; no packed/unaligned double, pointer, heap storage, lost field or alternate hidden model. Initial implementation measured176 bytes and makeContext560; owned refinement d5e920b removed constructor temporaries and natural padding, reducing makeContext to480 bytes and preserving the existing512-byte all-helper stack bound. Values64, Snapshot4728, Engine12688 on target; all existing control memory assertions remain unchanged.
- Acceptance: Compile/run the existing five native policy/storage modes unchanged, retain no-allocation checks, all ownership/identity assertions, action9216/reply8704/policy96 and callback512 budgets. Full host/all12/Plus1/CAM2/coordination/ownership gates must pass after the exact amendment. Current independently passing50 focused tests include all49 new provider tests and the unchanged callback-stack test; no unfinished T10a import.
- Dependency impact: No new card, production seam, lane or dependency. Existing M17 remains blocked only for this exact fixture bound; T10a consumption still waits accepted M17. Resume only after root main grant/rebase, record resolution SHA.

### M17 blocked checkpoint handoff

- Done: Implemented all eleven granted provider paths at d34fbc5, then owned compact-layout/constructor refinement at d5e920b. C++11 old four-brace/empty calls and requested-radio semantics retained. Current refined50 focused tests pass8.24s (`/tmp/T21d-M17-refined-focused.log`); exact stack report `/tmp/T21d-M17-refined-stack.log` shows makeContext480 and maximum480, all static. Host/target sizes are recorded in `/tmp/T21d-M17-refined-host-sizes.log` and `/tmp/T21d-M17-refined-target-sizes.log`.
- Done: Historical first full run on d34fbc5 completed2756passed,5setup errors,1failure,16warnings375.92s (`/tmp/T21d-M17-pytest.log`). Five setup errors are the160-byte context assertion; one failure was560-byte makeContext, now corrected with passing unchanged stack test. This is author development, not a submitted independent-gate failure. No assertion was skipped or weakened.
- Done: Before refinement, all12 builds passed93.024s (`/tmp/T21d-M17-builds.log`), actual Plusmode1 passed8.427s (`/tmp/T21d-M17-plus-mode1.log`) and CAMmode2 passed9.811s (`/tmp/T21d-M17-cam-mode2.log`). These are d34fbc5 evidence only, not final-refinement build claims. Private build header was absent and all credentials non-operational. Coordination30 passed26.200s (`/tmp/T21d-M17-coordination.log`); initial ownership13 passed and diff clean. Local plan validator reports the known supplemental T05a dependency-status mismatch, requiring integrator synchronization; no false pass.
- Next: Root grant/rebase the one exact bound request; author apply only160→168, rerun exact fullhost/all12/Plus1/CAM2/coordination/ownership/diff and final target resource evidence, then submit complete REVIEW. Do not repeat startup or edit outside scope while blocked.
- Gotchas: Existing product control budgets remain unchanged. Requested radio is not applied/readback/physical RF proof. The five network header emissions remain T10a-owned. Pre-refinement target logs and size probe are historical only; final sizes/frame evidence above supersede them, full final gates remain pending.
- Branch state: task/T21d, base242f39ec8bd99d545815b2bbcbf696f5f112177f/startup402af81, last implementation d5e920b. This checkpoint commits only card/inbox after that source. REQ-T21d-M17-1 unresolved; blocked, not review. No author test/build process remains; all intended changes committed before explicit QUIESCENT and no subsequent author commands until resumption.

### M17 exact measured-budget amendment

REQ-T21d-M17-1 approved after author quiescence at d184ecc7cc4f2f27aded5658ac882942fac84aab. Add exactly `host/tests/foundation/native_session_policy.cpp` to this maintenance scope, solely changing its ProtocolContext static size bound160→168. Natural aligned Radio32/Policy96/Context168 and unchanged maximum callback480≤512 justify the eight-byte assertion increase; no packed storage or erased fields. All other size, no-allocation, identity and runtime assertions remain unchanged. M17 now has twelve exact provider paths plus own card/inbox; no mapping overlap. Final fullhost/all12/Plus1/CAM2 and resource checks remain required after rebase.

### M17 approved resumption

REQ-T21d-M17-1 resolved main **3e7d115bc87d225817e57b0a8362118a92fbeb0d**, root rebased HEADf1e49c7685ae70de41b04e26fe8fc2b4035ce325 preserving all source. Applied only the approved native ProtocolContext static bound160→168;512 callback and every other memory/ownership/no-allocation assertion remain unchanged. Final fullhost/all12/actualPlus1/CAM2/coordination/ownership and resource checks run on this corrected freeze. Earlier blocked checkpoint is historical, not an unresolved request.


### M17 final author handoff

- Done: Completed the exact twelve approved provider paths plus own card/inbox. RadioConfig is a detached bounded requested value, with finite binary64 power, closed enums, address-order IPv4 and copied optional BSSID. Existing canonical validation remains authoritative; only fully validated Values populate radio. Actual active-only readPolicyConfig copies requested radio and complete Revision together; no staged/rejected leak, missing active output unchanged, recovery/fallback use validated stored bytes. No new schema/wire/app/network/driver/timer behavior, authority/readiness grant or physical RF claim.
- Done: C++11 empty and original four-argument braces remain warning-clean under Wextra/Werror/missing-field checks. Natural alignment and reference/default constructors preserve standard-layout/trivially-copyable detached values and unchanged512 callback budget. REQ-T21d-M17-1 resolved main **3e7d115bc87d225817e57b0a8362118a92fbeb0d**; only approved native context assertion160→168 changed. Every other size/no-allocation/ownership/identity assertion remains exact. Exact pinned SDK fake models copied IP/BSSID, original two-argument begin instrumentation, five-argument delegation, PS/BW/TX API signatures and deterministic return/readback failures. Only the three approved shared/control builders emit it here; five network-owned emissions remain T10a work.
- Done: Final source **f6b2a7a83ccfbdecffccb33eb09208965bca2877** on approved base **3e7d115bc87d225817e57b0a8362118a92fbeb0d** passes focused **56 tests in9.44s** (`/tmp/T21d-M17-complete-focused.log`), including all49 actual provider cases and all native policy/storage/stack checks. Real canonical parser/Engine/storage/motor tests cover active/staged/rejected/retained/recovery/fallback full revisions and radio parity, finite binary64 precision and rejection; no unfinished consumer import or physical calibration claim.
- Done: Refreshed isolated locked Python3.12 project environment (`/tmp/T21d-M17-complete-setup.log`), Nodev26.5.0 confirmed. Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` passed **2867 tests,16 warnings in514.54s**, exit0 (`/tmp/T21d-M17-complete-pytest.log`). No skips/deselection or changed global waits. Historical first full2756pass/5errors/1failure and the exact corrections are preserved above; they were author development, not a submitted independent-gate failure.
- Done: Private include/robot_local.h absent, never read/copied. All twelve prescribed dummy-credential environments pass exit0 (`/tmp/T21d-M17-complete-builds.log`, reported aggregate01:53:08.403): rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam, their four OTA variants, bringup,conntest,tofinit,camtest. Actual production **Plus mode1 passes7.469s** (`/tmp/T21d-M17-complete-plus-mode1.log`), **CAM mode2 passes7.475s** (`/tmp/T21d-M17-complete-cam-mode2.log`). All are final frozen-source builds, no upload/hardware use.
- Done: Target size probe `/tmp/T21d-M17-complete-sizes.log`: Radio32,Policy96,ProtocolContext168,Values64,Snapshot4728,Engine12688 bytes; existing Engine<16384 and full control49152 budget assertions pass. Actual Plus/CAM resources/disassembly `/tmp/T21d-M17-complete-plus-resource.log` and `/tmp/T21d-M17-complete-cam-resource.log` confirm engineMemory12688 and readPolicyConfig192-byte own frame on both targets. Unchanged host callback-stack test measures maximum480<=512. Plus1 RAM202856/327680,flash997865/6553600; CAM2 RAM202568/327680,flash1075797/3342336. Images now include accepted T13a after root rebase, so these totals are not compared as an M17-only delta against pre-rebase M16. Compiled resource evidence never implies physical stack high-water, library timing or RF performance.
- Done: Coordination unittest **30passed42.933s**, exit0 (`/tmp/T21d-M17-complete-coordination.log`); ownership **14 paths** and whitespace diff pass, repeated after notes (`/tmp/T21d-M17-complete-ownership.log`, `/tmp/T21d-M17-complete-diff.log`). Local validator reports the known supplemental `Done task has unfinished dependency: T05a` (`/tmp/T21d-M17-complete-plan.log`), not claimed as a pass; integrator validates synchronized main. Every author setup/focused/full/build/opt-in/coordination process exited, session completion collected; no author pytest/PIO process remains.
- Next: Integrator mirror/rebase and independent final-source fullhost/all12/Plus1/CAM2/ownership gate, accept/merge if green, then resolve T10a provider requests and let network consume active requested radio and add its five owned header emissions. No unresolved author request or known blocker. Do not begin any next maintenance until explicitly assigned.
- Gotchas: Projection states requested settings only; real SDK application/readback/fallback/physical qualification stay T10a. Existing loop-only readPolicyConfig and M16 synchronization unchanged; Q008 timer projection outside scope. Exact fake signatures are independently tested, not real radio evidence. Historical failed/pre-refinement runs remain historical and are not substituted for final logs above.
- Branch state: Existing `/Users/gbernal/dev/RRV2-T21d`, **task/T21d**; original M17 base242f39ec8bd99d545815b2bbcbf696f5f112177f/startup402af81, final approved base3e7d115bc87d225817e57b0a8362118a92fbeb0d/root-resume f1e49c7685ae70de41b04e26fe8fc2b4035ce325. Last implementation **f6b2a7a83ccfbdecffccb33eb09208965bca2877**. This final own-card/inbox commit contains all remaining intended changes; review SHA reported separately. No dirty/untracked intended file or active author process remains. **M17 REVIEW / QUIESCENT** after final commit; no further commands/edits/amends after explicit quiescence until reassigned.

## Integrator acceptance

- Accepted source `decd520c477b923694e3d41bde3c26294b26837c`; tested main `6da9ea2971e664a64dd660f1a511533784262edd`; merge `c7ee78cb66596199b047a8c53ef7320f505f1504`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

## Maintenance M18 — local autonomy composition and transport retirement

Existing contracts owner receives Q017 from the root/worker06 read-only audit. This is the smallest shared provider for original T11c acceptance, not a new card. T10a network requester remains quiescent until this exact network exception lands; control lane is reserved. T13b remains request-only blocked and disjoint. Historical grants do not apply.

Exact provider paths plus this card/inbox:
- src/app/runtime.cpp — bind only an implemented local control owner at startup, call its bounded service after estimation::service and before navigation::service; never auto-start motion.
- include/protocol/usb.h, src/protocol/usb.cpp — optional startup-only explicit local start/stop adapter with bounded strict command parsing, fail-closed absent/malformed/reentrant behavior.
- include/network/fleet_network.h, src/network/fleet_network.cpp — one optional startup-bound transport-retirement notification distinct from unconditional STOP; preserve existing overloads/absent-owner behavior.
- contracts/interfaces/control.md, contracts/interfaces/transport.md — freeze exact callback signatures, lifecycle/version declaration, ownership and stop semantics for the T11c consumer.
- PROTOCOL.md — document actual optional LOCAL START/STOP operator commands and conservative unsupported state, no physical qualification.
- host/tests/contracts/test_local_autonomy_provider.py — new actual app/USB/network provider tests independent of unmerged T11c.
- host/tests/foundation/test_firmware_adapters.py — only additive optional-owner collaborators and explicit implemented/absent branch expectations required by the new caller, preserving every existing legacy assertion and call order.

No control/sensor/estimation implementation, radio application, schema, wire mode/authority payload, new network scheduler or lifecycle reset. No ordinary LOG/replay work. Native local mode and safety are T11c behavior, not this provider.

Acceptance:
- Freeze a minimal public implemented-owner declaration (literal integer0/1; absent/0 old behavior; malformed/unsupported fails) and bounded local service/start/transport-retirement calls declared/implemented by the later control owner. App does not reference absent symbols or advertise implemented safety before actual owner support. Start is an explicit operator action; configuration activation, boot, reconnect and periodic service never start local motion. Periodic calls never substitute for an independent motor safety watchdog.
- Explicit USB LOCAL START requires the owner to verify stopped/current configured safety and returns its actual Result; no inferred success, fallback direct motors, stale completion or async lifetime. LOCAL STOP is unconditional even if owner absent, configuration invalid or no current host. Existing MOT STOP, OTA, authenticated STOP, USB stop and protocol/authentication/framing failures remain unconditional. Strict bounded syntax, one boot-lifetime binding, no reentrant callbacks, failure leaves no accepted start.
- A normal Wi-Fi/TCP/peer-idle loss first invalidates current transport identity/generation, then notifies the exact bound control owner so it can revoke remote grants and decide its already-authorized local policy. No-owner fallback preserves current unconditional stop. Notification itself never grants/resumes/renews local authority. Hard failures and explicit fleetStopSession still stop independently of this callback. Preserve reconnect queues/backoff, close/callback ordering, partial writes, radio behavior and no stale current-session query.
- Test real app setup/loop old/new declarations and exact call order, actual USB parser including absent/invalid/busy/error/STOP/overlong/extra tokens, actual network loss/idle/partial send/error/reconnect and hard STOP/OTA/protocol paths. Synthetic control callbacks prove composition only and never claim real local-safe behavior. Retire-before-callback, no replacement activation, idempotent close/no hidden repeated start, and unchanged legacy instrumentation are required.
- All original fullhost/all12/Plusmode1/CAMmode2/coordination/ownership/clean-ref gates apply. Any additional fixture/path requirement is an exact request before edit. Submit review/quiescent with minimal public signatures and instructions for actual T11c consumer; physical stopping/cliff outcomes pending.

### M18 serialized startup

Root reattached fully merged retained branch, fast-forwarded to main 6b646ca6b4083923c0d1d0a025789eb880de9dd3, reserved contracts lease. Exact ten provider paths plus own card/inbox only. T10a and T13b authors quiescent; T11c not started. Native control behavior remains later T11c, no replay work or general historical permission. Full final gates and explicit handoff required.


### M18 implementation checkpoint

- Done: Exactly ten assigned provider paths implemented. Optional owner signatures are protocol::Result control::startLocal(), void control::serviceLocal(), protocol::Result control::transportRetired(), declared only by a future implemented control header with strict literal RRV2_CONTROL_LOCAL_API1. USB/network binding is once/startup-only; rejected rebinding latches unavailable. App starts only through a wrapper gated on both bindings, ticks after estimation/before navigation, and never auto-starts. LOCAL STOP remains unconditional. All absent/0 legacy paths retained.
- Done: Ordinary transport retirement clears generation/current identity, socket/policy/queues before callback; error/malformed/reentrant handling stops. Hard auth/framing/policy/OTA/explicit STOP bypasses optional continuation. Callback success contract explicitly includes remote-grant revocation and abort of session-scoped config/pending remote operations, owned by T11c. No control/driver/radio/retry algorithm implemented here.
- Done: Fresh isolated locked Python3.12 project environment installed (`/tmp/T21d-M18-setup.log`). Legacy60passed7.61s; expanded271passed27.42s (`/tmp/T21d-M18-expanded-focused.log`) including all phase0 ownership boundaries; final82provider cases18.27s (`/tmp/T21d-M18-final-focused.log`). Initial new-test timing/reentrant-helper and absent-prebind expectation corrections recorded in inbox; no existing assertion weakened or skipped.
- Next: Freeze current source and run exact fullhost/all12/actualPlus1/CAM2/coordination/ownership/diff; append complete final review handoff when green. No outside-path requirement or unresolved request.
- Gotchas: Provider callbacks synthetic, no implemented production marker/local safety or physical stopping/cliff claim. Real T11c must verify stopped/current safety on start and revoke/abort remote work on retirement before returningOK; periodic app tick is not an independent motor watchdog.
- Branch state: Existing task/T21d base6b646ca6b4083923c0d1d0a025789eb880de9dd3/startup3d70d8f. In-progress; this checkpoint commits all intended source/docs/tests before final gates, no other historical Owns used.


### M18 final author handoff

- Done: Completed exactly ten assigned provider paths plus own card/inbox. `RRV2_CONTROL_LOCAL_API` is strict literal0/1 (absent/0 references no new control symbols). Future implemented control owner supplies `protocol::Result startLocal()`, `void serviceLocal()`, `protocol::Result transportRetired()`. App binds once at startup, gates start/tick on both valid bindings, calls bounded service after estimation and before navigation, never starts automatically and never substitutes for the independent motor watchdog. No production control marker or control/sensor/estimation/radio/replay implementation was added.
- Done: `usb::bindLocalControl(Result(*)())` and `fleetBindTransportRetirement(Result(*)())` are application-lifetime synchronous nonreentrant startup bindings. Invalid/duplicate/late binding latches unavailable even for an old callback; actual app+USB prebinding tests prove failed setup cannot retain a callable start while tick is disabled. LOCAL START strictly parses a bounded command, forwards actual Result code without retained detail/completion, and conservatively stops on rejection. Invalid/reentrant callback fails closed. LOCAL STOP always uses existing motor stop/session-stop, independent of owner/config/host/OTA; old sensor START/STOP and all old assertions remain intact.
- Done: Real network ordinary radio/EOF/I/O/connect/handshake/send-progress/peer-silence loss invalidates generation and closes/clears policy, identity admission, queues and sensor request before optional retirement callback. No replacement may be published through callback reentry. Exact valid OK means owner revoked remote authority AND aborted session-scoped configuration staging/pending remote work; only independently authorized current local_safe policy may continue. T11c owns those actual effects. Hard policy/auth/framing/OTA/explicit STOP bypasses optional continuation. Bound explicit stop works with no transport; repeated empty close does not notify. Absent-owner exact stop-before-close behavior, reconnect/queue/timer/radio algorithms preserved.
- Done: Fresh isolated locked Python3.12 project install (`/tmp/T21d-M18-setup.log`). Focused legacy60passed7.61s; expanded **271passed27.42s** (`/tmp/T21d-M18-expanded-focused.log`), including boundary checker; final **82provider cases passed18.27s** (`/tmp/T21d-M18-final-focused.log`). Actual app/USB/network sources plus explicit synthetic owner cover absent/0/1/invalid selectors, startup partial failure/prebinding, invalid/busy/error/reentrant Results, extra/NUL/overlong syntax, unconditional STOP, real legacy/v2 loss and authenticated STOP, I/O/idle/handshake/connect/partial-write/send-stall callers, hard fault/OTA paths, reconnect/current generation and no repeated start. Synthetic callback success proves routing only. Initial new-test timing/reentrant-helper and absent-prebind expectation failures are preserved in checkpoint/inbox; no existing assertion was waived and no submitted gate quota used.
- Done: Frozen implementation **8c5160551e6bd5921733af44a94ddadfa4d0d0c9** passes exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **2949passed,16warnings472.02s**, exit0 (`/tmp/T21d-M18-pytest.log`). No deselection/unmerged consumer import/source change during gates.
- Done: Private include/robot_local.h confirmed absent without reading/copying; non-operational build settings only. All twelve prescribed environments pass **84.682s**, exit0 (`/tmp/T21d-M18-builds.log`): rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam, four OTA variants,bringup,conntest,tofinit,camtest. Actual **Plus mode1 passes7.889s** (`/tmp/T21d-M18-plus-mode1.log`), **CAM mode2 passes7.995s** (`/tmp/T21d-M18-cam-mode2.log`). RAM202872/202584 bytes respectively, +16bytes versus accepted M17 images; flash998609/1076529 bytes. These compile existing protocol opt-ins with local implementation absent; actual future local-owner branch is independently compiled/tested with synthetic owner, never advertised as implemented production safety. No upload or hardware operation.
- Done: Coordination unittest **30passed32.989s**, exit0 (`/tmp/T21d-M18-coordination.log`); ownership **12paths** and whitespace diff pass, repeated after final notes (`/tmp/T21d-M18-ownership.log`, `/tmp/T21d-M18-diff.log`). Local validator reports known supplemental `Done task has unfinished dependency: T05a` (`/tmp/T21d-M18-plan.log`), not claimed passed; integrator validates synchronized main. All author setup/focused/full/build/opt-in/coordination sessions exited and completion collected; final process check found no author pytest/PIO process.
- Next: Root mirror/rebase and independent fullhost/all12/Plus1/CAM2/ownership gate, accept/merge if green, then allow T10a and T11c serialized consumer work. T11c must declare/implement the frozen signatures with real stopped/current config/safety, local authority, remote grant/config cleanup and independent watchdog evidence. No unresolved author request/outside scope need or known source blocker. Do not begin next maintenance without explicit assignment.
- Gotchas: This provider supplies composition only, not local-mode algorithms or positive safety readiness. Ordinary retirement can preserve already authorized local mode only through actual owner policy; it never grants/renews/restarts it. Physical stopping/cliff/disconnected-radio qualification remains pending. Callback contracts forbid blocking/reentrant owner behavior; errors stop conservatively. Hard faults remain unconditional even when a permissive callback would returnOK.
- Branch state: Existing `/Users/gbernal/dev/RRV2-T21d`, **task/T21d**, base **6b646ca6b4083923c0d1d0a025789eb880de9dd3**, startup3d70d8f; last implementation **8c5160551e6bd5921733af44a94ddadfa4d0d0c9**. This final own-card/inbox commit contains all remaining intended notes; review SHA reported separately. No intended dirty/untracked files or author processes remain. **M18 REVIEW / QUIESCENT** after final commit; no subsequent commands/edits/amends until reassigned.

## Integrator acceptance

- Accepted source `339fc23094e7e4ef07eb1d51aefb419922e3c07b`; tested main `4cda3279c08c24213e92272e120ccd07da10befc`; merge `6ae61f7e2f890b40858d9eaa9ace0bf12326376b`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

## Maintenance M19 — bounded persistent-client read providers

Q018/Q006 require public detached discovery and retained diagnostics before T18a implements its endpoint. Existing contracts owner only, no new card. T10a actively owns native network and its explicitly named tests; T11c owns native/host control and its own tests. M19 has no intersection with either effective scope. Historical T21d grants are NOT active permission.

Exact eight provider paths plus own card/inbox:
- host/rrv2/api/client.py — backward-compatible optional immutable RuntimePorts read ports and bounded detached values, never mutable Session or transport internals.
- host/rrv2/runtime/server.py and host/rrv2/runtime/services.py — bind actual owner-loop public discovery/diagnostic reads through existing lifecycle; preserve original constructor/start compatibility.
- host/rrv2/transport/diagnostics.py — public bounded retained epoch inventory (maximum16 detached handles), using existing snapshot/replay/usage/loss semantics. No scheduler/writer/radio behavior.
- contracts/interfaces/clients.md, contracts/interfaces/gate-adapters.md, contracts/interfaces/diagnostics.md — freeze actual read signatures, limits, Result/error/closure and identity/revision provenance.
- host/tests/contracts/test_persistent_client_read_provider.py — independent actual runtime/diagnostic provider tests, no unmerged T18a import.

Acceptance:
- Preserve legacy four/five positional RuntimePorts construction and absent optional reads. Existing navigation/camera/API factories and service lifecycle remain compatible; no endpoint, GUI, auth protocol, packaging change or generic lifecycle rewrite.
- Discovery is bounded by admitted fleet capacity (maximum16), detached immutable and built from public actual transport identity queries, including initial legacy to confirmed-v2 transition. Expose known negotiated robot/boot/session and current nonreused generation; legacy boot stays unknown. Readiness and committed Revision are explicit and derive from actual active owner evidence, not merely configured candidate/hash, first admission event, current receipt or a guessed default. Preserve full revision. If no public proof exists, return truthful unknown/unavailable or request exact additional owner port; never private-state probing.
- Retained diagnostics use bounded public inventory, snapshot/replay/usage/loss reads, redacted numeric data and exact opaque epoch handles. Preserve retention eviction/loss and sequence/cursor validation; no Session, socket, secret or mutable _states exposure. Old epochs remain historical, never readiness/freshness proof. Closed runtime reads return CLOSED; replacement/retirement cannot leak a successor through a captured stale read. Bound requests/results independently of caller behavior.
- Test actual runtime binding with loopback legacy/v2 peers, later negotiation, same-wire-ID replacement, disconnect/shutdown and partial startup cleanup. Test immutable/detached results, exact active vs staged/rejected revision, explicit missing/legacy identity, bounded epoch enumeration/replay, eviction/loss, invalid cursor/handle inputs, redaction and closed service; absent read ports retain prior behavior.
- Provider passes focused tests, exact fullhost/all12, coordination/ownership/clean-ref gates independently. No native source changes; protocol opt-in firmware runs may reuse standard integrator policy. Actual authenticated persistent endpoint and Q009 canonical candidate admission remain T18a, Q015 replay/processing provider remains unassigned.

Root read-only preflight chose this host-only provider now to advance teleop while radio and local safety run. Owns additions api/client.py and diagnostics.py follow already accepted T21d ancestry into T18a and later network cards; no new dependency, acceptance waiver or concurrent edits.

### M19 serialized startup

Root reattached fully merged retained branch and fast-forwarded to main eadbb3d70730b99c790b04cac50e8f0aafa413dc; contracts lease reserved. Exact eight provider paths plus own card/inbox only. T10a/T11c active scopes are disjoint; no historical native/control/mapping grants. Worker must read current rules/card and complete independent provider acceptance before review. No implementation in this startup.

### M19 author implementation checkpoint

Done: Added only optional ClientReads/RobotSummary, public bounded diagnostic epoch
inventory, actual runtime binding and three contract updates. Eleven new actual
provider cases pass; combined negotiation/configuration/provider focused suite
116 passed in17.02s. Fresh own locked Python3.12 project environment installed.
No outside requests or endpoint/native changes. Root draft review found no blocker.

Next: Freeze source, exact full host/all12/coordination/ownership; submit only
when all complete. Initial test-helper development failures (nonexistent reader
helper, invalid zero session test input, reading a replacement before its
prepublication negotiation) were corrected before focused passing evidence.

Gotchas: Bootstrap readiness is not sensor/navigation/motion permission. Missing
identity/revision remains explicit; public control status is the sole committed
transaction proof. Diagnostic retained epochs never imply current readiness.

Branch state: task/T21d, base eadbb3d70730b99c790b04cac50e8f0aafa413dc,
startup3630e2b85a1132b9da8f1602ca80e983d35cb3f7. Exact eight provider paths plus
own card/inbox; source-freeze commit follows this checkpoint. No full gate claim yet.

### REQ-T21d-M19-1 — exact lifecycle fixture field characterization

Target owner: contracts (integrator amendment required; historical Owns is inactive).
Exact path: `host/tests/foundation/test_host_lifecycle_seams.py`, only
`install_factories` line206's exact RuntimePorts dataclass-field assertion and
adjacent explicit ClientReads type assertion/import needed for the new field.
Proposed change: add only `reads` to the exact existing five-field set and require
`type(port.reads) is ClientReads` for actual runtime-bound factories. Preserve all
factory/start/reverse-close/recorder ordering, map-query type, command rejection,
subscription/reset/redaction assertions and source lists. No broad permissive
field check, generic kwargs, timeout change or production compatibility workaround.

Reason: M19 explicitly adds optional sixth RuntimePorts.reads. The current shared
fake rejects the field before service startup. In the recorder-order scenario,
that assertion enters startup cleanup while the test deliberately holds recorder
drain, so the full run waits indefinitely. A bounded direct call to the actual
shared factory reproduced exactly line206 without that async wait:
`/tmp/T21d-M19-fixture-reproduction.log`. Repository rg found no other RuntimePorts
field-set pins. This is provider compatibility before submission, not an
independent submitted-gate failure.

Acceptance: existing lifecycle fixture passes with exact new field/type, all
original lifecycle/motion/subscription assertions unchanged; owned M19 old four/
five positional ports remain reads=None; new actual runtime tests, exact fullhost,
all12/coordination/ownership pass on final source. Dependency impact: none; same
contracts lane/card, no additional prerequisite or consumer import. No edit to the
requested path had been made at that checkpoint. Resolution: approved main
47c0f1205d165a38ee8e1a24441926bf5e4b1c1d; exact migration implemented on resumed M19.

### M19 blocked handoff — fixture amendment required

Done: Frozen implementation e6906ee2628b1be097f6b24b9ab897bb2695490c; focused116
passed17.02s (new provider11 passed0.65s). All12 default non-operational firmware
builds passed on that exact source, `/tmp/T21d-M19-build-<env>.log`: rrv2,
rrv2_wt901, rrv2_cam, rrv2_cam_nocam, their four OTA variants, bringup, conntest,
tofinit, camtest. Private include/robot_local.h absent; only documented dummyflags.
Coordination30 passed35.019s; ownership10 passed; diff clean. Fresh locked own
Python3.12.13 project environment; Node26.5.0. No native opt-in claim for host-only
provider. Root source review found no product blocker.

Next: Integrator approve REQ-T21d-M19-1 exact shared characterization; rebase/resume
same card, record resolution, apply only narrow fixture migration, rerun focused
and complete exact fullhost/all12/coord/ownership before review. No review claim.

Gotchas: Fullhost `/tmp/T21d-M19-full-pytest.log` was interrupted, NOT passed. It
completed1790 cases before the exact five-field fixture wait; SIGINT released
that await and exposed downstream same-factory failures, then author terminated
remaining pytest with SIGTERM (exit143) to checkpoint cleanly. Do not treat the
partial dotted log as a full count/result. Bounded reproduction identifies the
actual field assertion. Task-local validator reports known `Done task has
unfinished dependency: T05a`; integrator validates synchronized main. Public reads
remain detached bootstrap/config/diagnostic facts, never motion or endpoint proof.

Branch state: task/T21d; base eadbb3d70730b99c790b04cac50e8f0aafa413dc; startup
3630e2b85a1132b9da8f1602ca80e983d35cb3f7; last implementation e6906ee2628b1be097f6b24b9ab897bb2695490c.
Only own card/inbox changed after source freeze for this request/handoff. All
known author tests/builds have exited. Commit this checkpoint, verify clean state,
then explicit QUIESCENT for integrator amendment. No requested shared-file edit.

## M19 exact shared characterization amendment

Author quiescent checkpointdf2c260d12420c0258ff94f78ae721476d78ec48 (source e6906ee) and request are mirrored completely. REQ-T21d-M19-1 is approved by this main amendment: add reads to the exact RuntimePorts field-set assertion in host/tests/foundation/test_host_lifecycle_seams.py::install_factories and assert the actual ClientReads type. Preserve all original start/close/drain, subscription and motion assertions, old four/five positional construction and no new production fallback. Full host interrupted at this old fixture is not passed.

Additionally grant host/tests/foundation/test_phase0_boundaries.py solely for the exact T21d/M19 api/client.py and transport/diagnostics.py ownership exceptions introduced by main eadbb3d. Root's independent T10a gate on a503b3b/f217008 found2995passed/1failed at line229, with all12/ownership14 passing; this is the integrator's metadata/characterization incompatibility, not a radio defect. Preserve every other lane/path/shim constraint. Assert exact task/lane/two paths and approved owner serialization (prior network owner done; later API owner follows T21d through the accepted dependency chain); add negative cases for wrong task/lane/path, directory grants and invalid serialization in the new owned provider test or this exact characterization. Do not broaden all contracts ownership into control/network or remove assertions.

Effective M19 scope is now ten exact provider/fixture paths plus own card/inbox; the other eight remain exactly as assigned. No native/control/mapping/replay implementation is granted. T10a's one returned correction routes this shared failure here and waits this accepted provider; its production source remains untouched. T11c REQ2/REQ3 stay queued for subsequent maintenance. Rebase this retained M19 branch on this amendment, record resolution SHA and rerun focused/fullhost/all12/coordination/ownership before review. No submitted M19 independent gate has failed; this is author compatibility work.

### M19 amended resumption

REQ-T21d-M19-1 and exact ownership characterization amendment approved main 47c0f1205d165a38ee8e1a24441926bf5e4b1c1d. Root inspected three card-only rebase conflicts preserving complete author history and main grant; all nine non-card source/test/inbox files remain byte-identical to df2c260. Resume exact two fixtures plus existing M19 scope; full final-source host/all12/coordination/ownership mandatory. T10a REQ3 awaits accepted provider; T11c requests remain queued.

### M19 amended source freeze

Done: Applied only the approved lifecycle exact field/type migration and exact
ownership exception with68 synthetic cases. Focused boundary/lifecycle/provider
231 passed2.70s; diff clean. Locked own environment refreshed with project install.
REQ-T21d-M19-1 and metadata characterization resolved by main
47c0f1205d165a38ee8e1a24441926bf5e4b1c1d. No implementation changes after e6906ee.
Next: Exact final-source fullhost/all12/coord/ownership; then review handoff.
Gotchas: Earlier interrupted log is historical and not final proof. Bootstrap
readiness is not motion authorization; no native opt-in claim for host-only work.
Branch state: task/T21d, resumed76b35411f949c3b07ec21c7f1dead38fa87fcc18;
base47c0f1205d165a38ee8e1a24441926bf5e4b1c1d. Ten exact provider/fixture paths plus
own notes, no outstanding outside request; final source-freeze commit follows.

### M19 final review handoff

Done: Complete bounded optional ClientReads/RobotSummary provider, public retained
host epoch inventory, actual runtime/service binding and exact contracts. Discovery
uses public current/negotiated identity and nonreused connection generation;
committed full Revision requires matching active publication and public control
transaction proof. Candidate/staged/rejected/reset-invalidated states remain
unknown. Bootstrap readiness is separate from sensor/navigation/motion authority.
All values are bounded/detached/immutable; retained diagnostic handles preserve
historical provenance/loss and never alias successors. Runtime closure and partial
startup cleanup close captured reads. Old four/five positional RuntimePorts remain
compatible. No endpoint/native/control behavior or new lifecycle was implemented.

Approved exact lifecycle sixth-field/type and ownership characterization migrations
are complete. REQ-T21d-M19-1 and metadata exception resolved on main
47c0f1205d165a38ee8e1a24441926bf5e4b1c1d. Sixty-eight synthetic boundary cases
preserve wrong-lane/task/path/directory/shim and serialization rejection. Original
lifecycle/start/reverse-close/drain/motion/subscription assertions remain intact.
No outstanding requests or acceptance blocker.

Final evidence on frozen source6c14537acb355cd4be246f394566b77d154917fe:
- `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`:
  own Python3.12.13 environment with declared locked groups and project installed;
  Node26.5.0. No other worktree environment reused.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`:
  **3028 passed,16 warnings,442.95s**, exit0; `/tmp/T21d-M19-final-pytest.log`.
- Focused boundary/lifecycle/new provider: **231 passed,2.70s**;
  `/tmp/T21d-M19-final-focused.log`. New actual provider11 cases include loopback
  legacy→confirmed-v2, same-wire-ID reconnect/generation, capacities4/8/16,
  commit/reject/preflight/reset proof, detached values, retained epochs/eviction/
  replay/loss/invalid inputs, partial startup and shutdown.
- All12 `host/.venv/bin/pio run -e <env>` passed on final source: rrv2,
  rrv2_wt901, rrv2_cam, rrv2_cam_nocam, rrv2_ota, rrv2_wt901_ota, rrv2_cam_ota,
  rrv2_cam_nocam_ota, bringup, conntest, tofinit, camtest. Per-environment logs
  `/tmp/T21d-M19-final-build-<env>.log`; cached builds0.684–1.480s. Confirmed private
  include/robot_local.h absent, used documented non-operational dummy flags only.
  No new native opt-in claim for this host-only provider.
- Coordination unittest discovery: **30 passed,21.444s**;
  `/tmp/T21d-M19-final-coordination.log`. Ownership **12 paths passed** against
  authoritative main; `/tmp/T21d-M19-final-ownership.log`. `git diff --check` clean.
- Task-local plan validation still reports `Done task has unfinished dependency:
  T05a`, because the supplemental T21d card is active/review while historical
  downstream cards are done. It is not claimed passed; integrator validates its
  synchronized main. `/tmp/T21d-M19-final-plan.log`.

Next: Integrator mirror/rebase preserving submitted source, independently run full
host/all12/ownership and review, then accept/merge and release contracts lease.
T18a endpoint/authentication and queued T11c/replay providers remain separate
existing tasks; M19 has no further author implementation planned.

Gotchas: The earlier `/tmp/T21d-M19-full-pytest.log` remains interrupted historical
proof (exit143), not a passed run. Its exact pinned-field failure was reproduced
and corrected only after the main scope grant; no assertion or gate was waived.
Numeric diagnostic history never supplies boot/acquisition/readiness proof. No
hardware was operated, no credential/private header copied, and no physical
outcome or external endpoint success is claimed.

Branch state: task/T21d, base47c0f1205d165a38ee8e1a24441926bf5e4b1c1d,
resumption76b35411f949c3b07ec21c7f1dead38fa87fcc18, last implementation/source-freeze
6c14537acb355cd4be246f394566b77d154917fe. This final handoff/inbox commit changes
notes only after all gates. All author sessions exited (full75557, builds23179,
coordination57950); process check found no author pytest/PIO still touching this
tree. Intended twelve changed paths are committed, no dirty/untracked task files.
After final clean/ownership verification, author reports REVIEW and QUIESCENT;
no further commands/edits/amends until explicit integrator reassignment.

## Integrator acceptance

- Accepted source `834e89593dd2b0533b217673233897cbb89b2dd0`; tested main `93825e254e53f1448acf71619b7619a4725107b6`; merge `c468a542a692303afe306b204c4032a005741e3e`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

## Maintenance M20 — exact local-safety SDK and positive-evidence fixtures

Resolve REQ-T11c-2/-3 through this existing contracts card, independently before T11c resumes. T11c author is explicitly quiescent at8eeb7d0; T10a may run its corrected independent native radio gate in disjoint source/tests. No new card. Historical Owns grants are inactive: effective scope is only these eight exact files plus this card/inbox:

- host/tests/foundation/test_motor_extraction.py
- host/tests/foundation/motor_harness.cpp
- host/tests/control/config_harness.cpp
- host/tests/control/test_config_activation.py
- host/tests/control/test_acquisition_configuration.py
- host/tests/control/test_authority.py
- host/tests/control/authority_harness.cpp
- host/tests/contracts/test_local_safety_provider.py (new)

Acceptance:
- Match real SDK xSemaphoreTake declaration/definition integral BaseType-compatible success/failure. Validate correct mutex and waits only0/portMAX_DELAY. Occupied zero-wait returns0 with unchanged lock owner/count; acquired returns1. Preserve blocking !locked checks and acquisition fake !fake::current main-thread check on every attempt. No arbitrary wait acceptance, assertion removal or production fake workaround.
- Strict actual-header RRV2_CONTROL_LOCAL_API selection: absent/0 preserves exact old sources and behavior; literal1 links real local.cpp/local_safety.cpp/explorer.cpp and accepted estimation/local_grid.cpp into both actual_configuration_caller and authority caller. Reject empty, bool, suffix, expression, unknown or partial declarations. Synthetic variants undef any actual declaration first so future marker1 cannot contaminate absent/0 coverage. Do not publish production marker or import unmerged T11c source.
- Same-file test_config_activation.py scope includes its prerequisite actual_configuration_caller source list and NATIVE_CONFIGURATION_CALLER usb::bindLocalControl(protocol::Result (*)()) fake: validate/capture without invoking or autostart. Define one reusable generated test-only public snapshot helper here, default unavailable/false with unchanged outputs. Authority builder reuses it; do not duplicate definitions inside authority_harness's in-main include branch. sdk_binary's six-source legacy list currently needs only semaphore parity; no unnecessary local linking or fake collaborators.
- Explicit positive configured authority fixture enables complete caller-backed public SensorSnapshot/GridSnapshot: actual LocalConfig/full committed Revision, robot/boot/applied generation, original IDs/times, ready odometry epoch/pose, required ToF health/full valid payload and bounded known-free grid. Capacity/invalid inputs fail without output mutation. Real control::serviceLocal admits this evidence before remote nonzero drive; never forge an internal Permit, stub safety or delete positive PWM assertions.
- Preserve all prior negotiation/ACK/grant/STATE, moving reset, pregrant reset proof, expiry, revocation, STOP and masks0/3 assertions. Independent provider tests on accepted main compile closed synthetic selectors/setup using accepted public types/decodeTof; they do not claim actual unfinished supervisor correctness. Test missing/stale/mismatched setup and bounded copies. T11c owns real safety negative/positive/caller/cold-grid proofs after this provider lands.
- Run focused SDK/selector/provider/old motor-config-acquisition-authority tests, exact fullhost/all12, coordination/ownership/diff and clean handoff. No production/native/wire/schema/replay change or historical scope permitted. Physical validation remains pending.

Read first: main T11c REQ2/REQ3 and queued draft findings; actual accepted snapshot/config/estimation/control contracts; relevant exact builders. Read-only preflight by both owners verified these eight files suffice. If a new outside requirement is proven, commit an exact request rather than editing it. Provider acceptance must stand alone on current main. No T11c merge or mixed-branch gate.

### M20 serialized startup

Fully merged retained branch fast-forwarded to main 1400b6cbdd392aaa5effe0d7a865d3206ae095b7; contracts lease reserved. Effective eight exact test/provider files plus own card/inbox only. T11c quiescent; T10a corrected gate disjoint. Implement approved M20 independently, preserve all assertions, full gates before review. No implementation in this startup.

### M20 author implementation checkpoint

Done: Exact five-file SDK parity; strict actual-header selector and both caller
source lists; capture-only USB binding fake; one reusable default-unavailable
public snapshot helper; actual authority conditional setup preserving all old
assertions. Independent compiled tests cover all four real semaphore definitions,
malformed/partial selectors, caller-backed snapshot bounds/metadata/floor/full ToF
decode, unchanged failure outputs, missing/stale/mismatched observations and the
actual absent/0/1 authority setup snippet. No unfinished T11c imports.

Checks so far: baseline motor/config/acquisition/authority198 passed59.66s;
provider45 passed8.06s. Final combined focused run is underway after stronger
full-Revision/failure-sentinel assertions; no fullhost/build claim yet. Fresh
locked own Python3.12.13 uv project/all-groups environment installed. Root draft
review found no blocker. Consumer confirmed snapshot/control/clock/inline zero-rate
demand public ports suffice, so no new outside path/request.

Next: Collect final focused result, freeze source, run exact fullhost/all12/
coordination/ownership; review only when all pass.
Gotchas: Synthetic free grid and floor targets are intentional positive fixtures,
not actual cold-grid or physical evidence. T11c still owns real supervisor tests.
Old absent/0 sources and positive PWM/reset/STOP assertions stay unchanged. No
native production change or additional opt-in claim for fixture-only work.
Branch state: task/T21d, startupffb8643, base1400b6cbdd392aaa5effe0d7a865d3206ae095b7;
exact eight test files plus own card/inbox. No new card or outside request.

Final focused checkpoint: **243 passed61.31s**, exit0,
`/tmp/T21d-M20-final-focused.log`; ownership10 and diff passed. All focused
processes exited. Source-freeze commit follows; complete full gates remain next.

M20 pre-submission correction: self-review/root review identified the synthetic
grid helper's backward-clock age clamp. Corrected to false/unchanged output and
backing for negative/future-acquisition clock, with two explicit regressions;
sensor original timestamps remain untouched. Author full run on a0bb7ed was
intentionally terminated at about37% (exit143), log
`/tmp/T21d-M20-full-pytest.log`; it is not a completed pass. All12 builds on that
source completed successfully in `/tmp/T21d-M20-build-<env>.log`, coordination30
passed31.841s, ownership10/diff passed. Task-local plan validator reports the
known supplemental-status `Done task has unfinished dependency: T05a`; canonical
plan validation belongs to the synchronized integrator tree. Final corrected
source must rerun focused/fullhost/all12/coordination/ownership before review.

M20 second pre-submission correction: root review found the synthetic32x32 grid
exceeded the accepted native service's24x24 representation. Corrected helper and
independent setup to576 cells at0.1m; test exact576 success,575 failure unchanged,
and untouched oversized backing tail. Full run on bea1b11 intentionally stopped
at98% (exit143), `/tmp/T21d-M20-corrected-pytest.log`, without completed result;
its all12/coordination30 passed21.446s/ownership10 remain historical evidence.
Final gates will rerun on the corrected grid freeze. No production or consumer
source changes, and no submitted independent-gate failure quota consumed.


### M20 final author review handoff

Done: Complete exact eight-file provider acceptance. Integral semaphore parity
preserves blocking/affinity checks; strict absent/0/1 actual-header selection
preserves old sources and adds actual future owner sources only when declared;
USB fake captures without starting. One generated public snapshot helper provides
explicit original-time/full-revision synthetic evidence before unchanged positive
authority drive assertions. Grid matches accepted24x24/.1m representation, exact576
capacity succeeds,575 fails unchanged, oversized tail remains untouched; negative
and backward query clocks fail unchanged rather than invent age0. No production
changes, unfinished T11c imports, deleted prior assertions or outside edits.

Done: Final implementation freeze **bafeca61dfd2f6162658356fe871e4fbaccdfe3d**.
Combined focused246 passed66.50s (`/tmp/T21d-M20-grid-focused.log`); final exact576
setup provider48 passed7.74s (`/tmp/T21d-M20-grid-provider-final.log`). Exact full
command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`
passed **3076 tests,16 warnings,409.69s**, exit0,
`/tmp/T21d-M20-final-grid-pytest.log`. Fresh isolated locked Python3.12.13 project
and all declared groups installed via `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups`;
Nodev26.5.0. Earlier two interrupted runs and their corrections remain recorded
above, not represented as completed passes.

Done: Private include/robot_local.h confirmed absent without reading/copying.
All12 non-operational builds pass on final freeze, exit0: rrv2,rrv2_wt901,rrv2_cam,
rrv2_cam_nocam, four corresponding OTA variants,bringup,conntest,tofinit,camtest.
Exact per-environment logs `/tmp/T21d-M20-final-grid-build-<env>.log`; existing
AGENTS dummy credential flags, no upload. No extra native opt-in claim for this
fixture-only patch. Coordination30 passed21.756s
(`/tmp/T21d-M20-final-grid-coordination.log`); ownership10 passed
(`/tmp/T21d-M20-final-grid-ownership.log`); diff check clean. Task-local plan
validator's supplemental-status mismatch remains explicitly reported above;
integrator validates its synchronized canonical plan.

Next: Integrator mirror/rebase/independent full gate and merge; then T11c resumes
its actual owner acceptance. No author work remains and no outstanding request.
Gotchas: Synthetic known-free grid and floor data prove fixture routing only,
not real cold-grid coverage, safety algorithm correctness or physical stopping.
T11c must retain original observation times and prove actual safety admission/
rejection/cold-grid behavior. Source is fixture-only; main has since advanced
through T10a and is intentionally not self-rebased here.
Branch state: **task/T21d**, base **1400b6cbdd392aaa5effe0d7a865d3206ae095b7**,
startupffb8643; last implementationbafeca61dfd2f6162658356fe871e4fbaccdfe3d;
final handoff commit follows. All intended ten paths committed; no dirty or
untracked intended files, no active author test/build processes after collection.
Status **REVIEW**; author **QUIESCENT** after final verification/report. No commands,
edits or amendments after that explicit report; any later correction belongs to
integrator coordination/resumption.

## Integrator acceptance

- Accepted source `54eda1107f10c9d39a2011f000ace115c482576f`; tested main `506aad695ed70a314d826ff85c930a097d5adc28`; merge `1ea1a0346097f91473ba6c3d84f7b522e787497b`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

## Maintenance M21 — headless teleop protocol selection (assigned scope)

This necessary teleop prerequisite supersedes any unassigned replay-M21 idea; no replay/mapping implementation is authorized. Current runtime/launcher.py constructs FleetServer without protocol_options, so rrv2-fleet/host shim cannot enable implemented v2 authority. API-owned code must not import runtime or open robot sockets.

Effective Owns for M21 only: `host/rrv2/runtime/launcher.py`, `host/tests/contracts/test_teleop_launch_provider.py`, `docs/FLEET_PROTOCOL.md`, this task card and its own decision inbox. Historical broad paths are not granted. All are disjoint from active T11c; no schema/native/config/provider rewrite.

Acceptance:
- Add explicit CLI protocol selection legacy/prefer-v2/require-v2 through existing validated PolicyOptions; preserve omitted/legacy behavior and old SimpleNamespace run callers/constructor compatibility. Invalid selection fails before listening. Explicitly document required-mask semantics: require-v2 requires negotiation, not an invented guarantee of configuration/readiness/authority.
- Supported preset includes only implemented measurements/config/manual/HEALTH/demand/heartbeat bits0–3,8,9; confirm actual definitions and dependency closure. Reserved mapping/path/replay features remain absent. No automatic grant, config activation or motion, and no hidden runtime/API import workaround.
- Test real loopback selected negotiation with configuration/manual-capable context and no unsolicited motion, default constructor behavior, old callers, invalid selection and actual CLI delivery. Existing legacy demo remains unchanged; document explicit v2 demo incompatibility if its simulator cannot negotiate rather than fake support.
- Document supported headless command, firmware mode requirement, staged config versus actual committed STATE/Revision, and environment-based secrets without reading them. API endpoint/teleop implementation stays T18a/T18b.
- Full host suite/all12/coordination/ownership and clean committed review. No physical validation or new prerequisite cards.

Handoff: ready for serialized reattachment after M20 accepted1ea1a0346097f91473ba6c3d84f7b522e787497b; source unchanged at grant. Follow only this scope.

## M21 start checkpoint

Base main `8b8cc874b49a95f7abe064afb7abead33b58bb5f`; existing branch reattached and fast-forwarded after accepted M20 cleanup. Only minimal launcher/provider test/protocol docs and own notes granted. No source changes yet.

### M21 implementation checkpoint

Done: Exact launcher option/validated preset, absent/legacy constructor parity,
old Namespace compatibility, explicit unsupported-v2-demo rejection and public
headless documentation. New real-loopback provider tests cover both modes/full
and reduced offers, disarmed/unconfigured actual context, no unsolicited motion/
config/grant, old-peer fallback/rejection, CLI invalid prelisten rejection and
installed CLI/source shim delivery. Existing legacy demo/service tests retained.
Focused **38 passed5.28s**, `/tmp/T21d-M21-focused3.log`; fresh own locked Python3.12
uv project/all-groups setup `/tmp/T21d-M21-setup.log`. First focused attempts
exposed only two new test assumptions (existing startup address string and
incompatible close before queued STOP flush); corrected without production
workaround. Earlier logs retained. No outside request or new card.
Next: Freeze source and run exact fullhost/all12/coordination/ownership.
Gotchas: required0 is intentional, no negotiated feature implies motion or active
configuration. Real physical safety and teleop endpoint/client remain their owners.
Branch state: task/T21d, base8b8cc874b49a95f7abe064afb7abead33b58bb5f,
startup4f37deb; exact five owned paths only. In progress, not yet review.


### M21 final author review handoff

Done: Minimum complete headless launch provider, exact five paths. The explicit
legacy/prefer-v2/require-v2 option preserves omitted/default legacy constructors,
validates before profile loading/listening, uses supported783/required0, and
rejects unsupported v2 demo. Real loopback source/installed CLI and actual runtime
prove negotiation/optional feature intersection, current identity, disarmed
unconfigured control and no unsolicited config/grant/motion. Old demo/default
and SimpleNamespace callers remain compatible. No native/API/mapping/replay edits.

Done: Source freeze **2d2d21872ffb214782e18aed3cd77556b559da8f**. Focused38
passed5.28s (`/tmp/T21d-M21-focused3.log`). Exact full command
`PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`
passed **3145 tests,16 warnings,481.44s**, exit0,
`/tmp/T21d-M21-full-pytest.log`. Fresh own locked Python3.12 project/all-groups
installed via uv (`/tmp/T21d-M21-setup.log`), no other environment mutated.
All12 prescribed firmware environments passed with only AGENTS non-operational
flags, no upload, private header confirmed absent without reading/copying:
`/tmp/T21d-M21-build-<env>.log` for rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam,
four OTA variants,bringup,conntest,tofinit,camtest. Host-only change makes no new
native opt-in or physical validation claim. Coordination **32 passed33.272s**
(`/tmp/T21d-M21-coordination.log`), ownership5 and diff clean
(`/tmp/T21d-M21-ownership.log`). Local plan validator reports known supplemental
status mismatch `Done task has unfinished dependency: T05a`; synchronized
canonical plan validation belongs to integrator, not claimed passed here.

Next: Integrator mirror/rebase/independent gate and merge; continue only the
user-authorized T11c→T18a→T18b delivery and necessary contract maintenance. No
M21 implementation work or unresolved outside request remains.
Gotchas: require-v2 requires the exchange, not every offered feature, configured
Revision, readiness or motion authority. Legacy demo cannot negotiate v2. Tokens
remain environment-based. First focused runs corrected only new-test assumptions
about startup address format and queued STOP delivery on immediate rejection;
logs retained and no production workaround. Downstream T11c fixture request is
separate maintenance, not part of this frozen source.
Branch state: task/T21d; base **8b8cc874b49a95f7abe064afb7abead33b58bb5f**;
startup4f37deb; last implementation **2d2d21872ffb214782e18aed3cd77556b559da8f**.
All intended five paths committed and clean; all author gate sessions exited and
no test/build processes remain. Final handoff commit follows. Status **REVIEW**;
author **QUIESCENT** after final verification/report, with no further commands,
edits or amendments until explicitly reassigned.

## Integrator acceptance

- Accepted source `de9281b700e2737bfb437427fd0f52ced20a083c`; tested main `3bcd8e877a65d84323703ddc8991ef6aea4e648b`; merge `0f9165c622a9a81ca0e81ee885904f423a219418`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

## Maintenance M22 — necessary safety grid traversal and fixture correction

This is a narrow prerequisite for the authorized T11c→teleop path, not a new mapping card, replay provider or map feature. M21 is accepted0f9165c622a9a81ca0e81ee885904f423a219418. T13a is done; T13b is clean/paused591906e with no implementation and its native mapping scope is reserved to this exact amendment while paused. T11c's active source/tests are disjoint and continue unaffected; full acceptance waits this merge. Contracts worker explicitly quiescent before grant.

Effective Owns for M22 only:
- `src/estimation/local_grid.cpp` only LocalGrid::trace and directly necessary private helper.
- `host/tests/mapping/grid_harness.cpp` additive traversal scenarios/necessary precise expectation migration only.
- `host/tests/mapping/test_local_grid.py` additive traversal tests and exact REQ4 SERVICE_MAIN motion branch only.
- `host/tests/contracts/test_safety_grid_provider.py` new independent strict compatibility-provider tests.
- This card and `docs/plan/decisions/T21d/DECISIONS.md`.

Acceptance:
- Resolve exact copied REQ4/5 below independently of unmerged T11c; never import/copy its source or fake permission. Actual-header absent/0 keeps old motion/grid-exclusion assertion;1 requires explicit rejected nonzero request, zero motor output and unchanged later actual-grid assertions. Strict malformed/partial selectors fail. Preserve positive remote evidence in its owning fixtures.
- Replace floored-endpoint Bresenham only with bounded continuous-coordinate traversal of the actual clipped ray. Concrete ray(0,0)→(.4,-.396), grid24x24/.1m/origin-1.2, crosses12,11 for0<t<.25; old code skips it. Preserve free decrement, saturation, hit endpoint occupancy exactly once, clipping and batch failure atomicity. No ray thickening, initial-footprint clearing, projection/calibration/schema change, new storage/allocation or grid reset/lifecycle change.
- Regression coverage: concrete and mirrored/octant rays, subcell starts, exact boundary negative starts, horizontal/vertical/zero-length, exact corner contact (no free cells touched only at a point), near-corner genuine narrow traversal, reversed direction, clipped far endpoints, occupied endpoint once, unknown untraversed cells, maximum256x256 within existing512 steps and no out-of-bounds/allocation. Use independent geometric oracle where useful, not a duplicate traversal implementation.
- Actual T11c checked-in cold startup remains consumer acceptance after provider merge; neither provider arithmetic nor synthetic wider geometry proves physical or default cold motion.
- Full host/all12 plus actual Plus mode1/CAM mode2 builds, coordination/ownership and clean committed handoff. Record resource consequences; preserve existing budgets and state no physical stack or calibration proof. No further card splits.

Copied requester evidence from committed6b41a025d2a4d3b564af403dac495bcea6e326e8 follows; these copies grant only the effective scope above.

### REQ-T11c-4 — Existing grid pre-readiness motion characterization (unresolved)

Target: existing contracts owner, exact temporary fixture amendment to `host/tests/mapping/test_local_grid.py`, `SERVICE_MAIN` motion branch around lines231–243, plus independent strict selector tests in the provider's owned test. No mapping production edit, new card or T11c outside edit.

Concrete evidence: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings 'host/tests/mapping/test_local_grid.py::test_actual_grid_control_sensor_service[motion]'` gives **1failed5.30s**, `/tmp/T11c-mapping-motion.log`. Generated integrated.cpp285 asserts `control::dispatchFeature(request,reply).ok()&&reply.events[0].command.result==0`; pytest line337 reports the abort. This branch activates config/grant/STATE and commands motion before constructing the grid whose motion gate it tests. Configured safety must now reject that nonzero request, so supplying positive ready-grid evidence would contradict the scenario.

Proposed strict selection: actual control header literal `RRV2_CONTROL_LOCAL_API` absent/0 retains the complete previous successful-drive, blocked grid activation, stop and subsequent real grid assertions. Literal1 requires successful dispatch with explicit nonzero rejection reply and zero motor output; it must not claim moving-grid exclusion from rejected motion. Then retain subsequent real grid activation/ready/snapshot/demand/provenance assertions. Unsupported/malformed marker fails, never falls back. Preserve every other scenario/source list and unrelated assertion; independent provider tests exercise old/new selector expectations without importing unmerged T11c source. This complements, not replaces, actual T11c positive sensor→grid→safe-motion and moving-reset tests.

Dependency: affected full-suite/acceptance blocked until independently accepted provider SHA; root explicitly permits unaffected owned safety/cold-grid implementation to continue. Resolution SHA pending.

### REQ-T11c-5 — Exact bounded traversal of actual grid rays (unresolved)

Target: integrator-routed existing maintenance owner with a temporary exact grant, not a new mapping card. Exact paths: `src/estimation/local_grid.cpp` only `LocalGrid::trace` and any directly required local traversal helper; `host/tests/mapping/grid_harness.cpp` and `host/tests/mapping/test_local_grid.py` only additive exact ray-traversal regressions/necessary explicit traversal expectations. No sensor calibration/schema, grid storage/rolling/activation, runtime or other navigation change.

Evidence from actual sensor→configured grid→safety test (`/tmp/T11c-cold-debug.log`, 1failed6.00s): sensor inspection succeeds; continuous straight swept-cell geometry rejects unknown row11/column12, x≈[0,.1],y≈[-.1,0], of the 24x24 grid centered at stationary pose0. Checked-in Plus ToF origins are x=y=0; C yaw-25° plus horizontal zone-19.6875° gives actual ray yaw-44.6875°. A positive-elevation zone at2.8125° and1m yields a valid above-floor hit near(.7101,-.7024), so the ray traverses row11/column12 immediately after its origin. Existing centre-based Bresenham at local_grid.cpp195–226 starts12,12 then advances diagonally13,11, never marking that traversed cell. Radius.1 and configured forward travel plus margin enter previously unoccupied parts of the skipped cell; weakening the safety unknown veto would be wrong.

Required behavior: bounded exact grid traversal over the actual clipped segment, marking every cell actually traversed, with explicit directional half-open boundary/corner semantics. A corner-only contact must not invent free area in an untouched neighboring cell. Preserve conservative hit endpoint occupancy, out-of-grid clipping and no fabricated returns; no ray thickening, blanket initial-footprint clearing, or all-free replacement. Keep traversal bounded by grid dimensions/max existing512 steps and existing allocation/storage limits; preserve complete batch failure atomicity and all boot/config/generation/age/roll assertions. Add horizontal/vertical, shallow/steep, negative boundary-origin, exact corner, endpoint-hit, reversed direction and clipped off-grid regressions. The concrete C ray must mark12,11; genuinely untraversed cells stay unknown, terminal observed obstacle stays occupied. Existing geometrical ray projection remains unchanged.

Dependency: required checked-in cold startup remains pending this provider; root explicitly requested a minimal necessary representation correction for teleop and permits unaffected owned tests using clearly labelled synthetic wider calibrated geometry meanwhile. After independent provider merge, T11c must prove unmodified checked-in geometry through actual estimator/driver snapshots→safe start, no cell overwrite, and retain sparse-obstacle/unknown veto. Resolution SHA pending.

## M22 startup checkpoint

Reattached/fast-forwarded existing fully merged branch after M21 cleanup; base `f6e15f9d5aeda77533b991b8e945222060f0a4eb`. Source unchanged. Only six exact M22 files granted; T11c source disjoint, T13b paused.

### M22 author implementation checkpoint

Done: Trace/direct-helper-only continuous traversal; no storage/projection or
lifecycle changes. Exact pre-grid motion fixture branch and strict independent
provider tests preserve old assertions. Final focused **250 passed25.42s**,
`/tmp/T21d-M22-final-focused.log`, including actual service/sensor/control plus
rational geometric oracle and FMA off/fast variants. Earlier draft cancellation/
contraction and tiny-underflow failures are retained in traversal/small-coordinate
logs; corrected without epsilon, extended precision or weakened expectations.
Draft actual Plus mode1 build passed7.86s; final scaled helper resource evidence
and all gates remain required. Fresh own locked Python3.12 uv environment setup
`/tmp/T21d-M22-setup.log`; no external environment mutation or consumer import.
Next: Final source freeze, exact fullhost/all12/Plus1/CAM2/coord32/ownership and
resource evidence, then review. No outside-path request.
Gotchas: Computational geometry is not physical sub-ulp precision, cold-start
permission, calibration or stopping proof. Consumer T11c must rerun its actual
checked-in geometry path after integration. Library/callchain/physical high-water
are distinct from reported helper own frames.
Branch state: task/T21d; basef6e15f9d5aeda77533b991b8e945222060f0a4eb,
startupbaf3a8d; exact six owned paths only, in-progress pending full gates.

M22 pre-submission target correction: actual linked Plus/CAM fma wrapper
separately multiplies/adds, invalidating its use for product residuals despite
host tests. Replaced only that helper with bounded Dekker splitting/explicit
binary64 rounding; no external fma or extended precision. Corrected focused
**250 passed34.41s**, `/tmp/T21d-M22-dekker-focused.log`. Prior full run on9d9594b
stopped at54%/exit143 (`/tmp/T21d-M22-full-pytest.log`) after target inspection;
all12/+2/coord32 on that source are superseded evidence. No submitted gate quota
consumed; final full/build/resource checks will rerun on corrected freeze.


### M22 final author review handoff

Done: Exact six-path acceptance completed. Continuous boundary traversal preserves
positive intervals, directional half-open starts/corners, endpoint occupancy once,
clipping, saturation,512-step limit and existing batch/provenance/reset behavior.
No thickening, footprint clearing, storage/allocation, projection or owner lifecycle
change. Actual-header absent/0 preserves historical pre-grid successful motion;
literal1 independently requires rejected nonzero request and zero PWM, then all
original real grid assertions. Malformed/partial selector tests fail closed. No
unfinished T11c source imported and no outstanding outside request.

Done: Corrected final source **76a729194d06acaf9a2c367ad4db109bb1b84188**.
Focused250 passed34.41s (`/tmp/T21d-M22-dekker-focused.log`), including independent
rational per-cell geometry, near/exact corners, tiny/reversed/far-clipped/max256
rays and host FMA contraction off/fast. Exact full command
`PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`
passed **3290 tests,16 warnings,512.66s**, exit0,
`/tmp/T21d-M22-corrected-pytest.log`. Fresh own locked Python3.12 project/all-groups
uv environment installed; no external environment mutation. Prior draft failures
and intentionally interrupted target-audit run remain documented above, never
replaced with a completed-pass claim.

Done: All12 prescribed non-operational builds pass on final source, logs
`/tmp/T21d-M22-corrected-build-<env>.log` (rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam,
four OTA variants,bringup,conntest,tofinit,camtest). Private header absent confirmed
without reading/copying; only AGENTS dummy flags plus -fstack-usage, no upload.
Actual **Plus mode1 passed7.719s**, `/tmp/T21d-M22-corrected-plus-mode1.log`;
**CAM mode2 passed7.944s**, `/tmp/T21d-M22-corrected-cam-mode2.log`.
Coordination **32 passed34.499s**, `/tmp/T21d-M22-corrected-coordination.log`;
ownership6, `/tmp/T21d-M22-corrected-ownership.log`; diff clean. Local plan validator
reports the known supplemental-status T05a dependency mismatch (original
`/tmp/T21d-M22-plan.log`); integrator validates synchronized canonical metadata.

Done: Actual Plus/CAM target proof is retained in
`/tmp/T21d-M22-corrected-{plus,cam}-{stack,symbols,object,disassembly}.log`.
Both local_grid objects have **no fma or allocator dependency**. Explicit Dekker
split products preserve binary64 residuals without the target's nonfused libc
wrapper. Identical own frames on both targets: trace272B, crossing240B,
entry-index128B, split-product128B, expansion-sum64B; nested source path832B
excludes callers/library routines and is not a stack high-water claim. Expansion
12 doubles96B plus6-coordinate48B scratch are automatic, not added persistent
state. Entry searches <=9 comparisons each, traversals <=512 iterations, expansions
<=12 terms; no geometric epsilon or extended precision. Numeric supplied-ray
membership does not imply physical sub-ulp precision or measured execution time.
Default images retain RAM195992B Plus/195704B CAM, unchanged from M21; flash
1003077B/1081013B, +2180B each versus retained M21 default build logs. Final opt-in
images use RAM203080B/202792B and flash1003821B/1081737B. Existing storage/resource
bounds remain unchanged; physical timing/stack/calibration remain pending.

Next: Integrator mirror/rebase/independent full/all12/+2 gate and merge, resolving
REQ-T11c-4/-5 with accepted SHA. Then T11c proves actual checked-in cold geometry
through real sensor/grid/safety admission; continue only authorized teleop path.
Gotchas: Synthetic compatibility branches and arithmetic tests never authorize
motion. Target fma portability correction is necessary and its superseded source
build evidence is not final proof. Root reviewed corrected source without a
remaining blocker; native sensor/control algorithms and paused mapping/replay
work remain untouched.
Branch state: **task/T21d**, base **f6e15f9d5aeda77533b991b8e945222060f0a4eb**,
startupbaf3a8d, last implementation **76a729194d06acaf9a2c367ad4db109bb1b84188**.
Final handoff commit follows. Intended six paths committed/clean, all author gate
sessions collected/exited and no test/build processes remain. Status **REVIEW**;
author **QUIESCENT** after final verification/report, then no further commands,
edits or amendments until explicitly reassigned.

## Integrator acceptance

- Accepted source `d5e723087af597ef09e19fbac98facc192de7c08`; tested main `fcc826d35772a7f60a5a943c9630f6c8ec612a4c`; merge `9ff191a1669784ac79166aa2cd075e3de622287b`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

## M22 accepted resolution

REQ-T11c-4/-5 resolved by `9ff191a1669784ac79166aa2cd075e3de622287b`. Root3290 tests/16warnings473.30s, all12, Plus1/CAM2 and ownership6 passed on stable d5e723087af597ef09e19fbac98facc192de7c08/mainfcc826d35772a7f60a5a943c9630f6c8ec612a4c; all six submitted paths byte-identical after rebase. Archived M22 proofs. Actual cold default startup remains T11c; physical validation pending.

## Maintenance M23 — remaining local-owner caller source selection

Sole effective editable scope: `host/tests/control/test_sensor_policy.py` only native_demand_caller source-list assembly; `host/tests/contracts/test_local_safety_provider.py` additive independent source-selection wiring tests; this card and its decision inbox. Historical broader Owns grants are inactive. T05b/T11b already done; T11c explicitly quiescent at efe669e; T13b remains paused. No production or new card.

Acceptance: use accepted strict actual-header config_tests.local_api_version(build) and local_caller_sources(version), preserving absent/0 original six files and literal1 actual local sources/grid. Keep all existing actual request bodies, snapshot collaborators, TTL/generation/recording/STOP assertions byte-for-byte. Add independent old/new strict wiring coverage without importing unfinished T11c. Malformed/partial selector remains fail-closed; no stubs or changed marker. Independently run fullhost/all12/coord/ownership and committed review/quiescence before root gate. Host-only fixture change has no fresh native opt-in claim.

### REQ-T11c-6 — Remaining actual sensor-demand caller source selection (unresolved)

- Target owner: integrator-routed existing contracts maintenance with an exact historical fixture exception; no new card and no T11c outside edit.
- Exact paths: `host/tests/control/test_sensor_policy.py`, only `native_demand_caller`'s source-list assembly at lines244–250; existing `host/tests/contracts/test_local_safety_provider.py` only additive independent coverage of this caller's strict old/new source selection. No production, command body, demand expectation, runtime, or protocol change.
- Evidence: exact full host command on frozen e45d41c268ac14f6a207cf9d213628b4fad6b8ae ended **3345 passed,16 warnings,1 error in528.22s**. `/tmp/T11c-final-full.log` identifies `test_actual_native_app_sensors_are_independent_and_generation_scoped`, fixture line251: undefined `control::startLocal()` and `control::serviceLocal()` referenced by the actual app runtime. The copied prerequisite `actual_configuration_caller` already builds and supplies accepted public snapshot collaborators; this child fixture independently rebuilds its source using a stale six-file control list.
- Minimal change: use existing accepted `config_tests.local_caller_sources(config_tests.local_api_version(build))` for the compiled source arguments instead of the hardcoded six names/prefix conversion. The actual compiled header selector already strictly accepts absent/literal0 versus literal1 and validates signatures. Old0 must retain the same six sources;1 adds actual local.cpp/local_safety.cpp/explorer.cpp and estimation/local_grid.cpp. Do not introduce a new marker, catch a selector error, force1/0, add production weak stubs or replace safety with a fake. Keep copied accepted public sensor/grid collaborators and actual app/network/config/control code.
- Acceptance: preserve every current body/assertion/source adapter apart from this exact source selection: authenticated session-scoped SENSORS, local recording demand, TTL bounds/expiry, captured session generation, invalid requests, STOP independence and fleetStopSession retirement. Add strict independent synthetic old/new selection coverage in the existing provider test without importing unmerged T11c implementation. Existing marker/signature rejection must remain explicit. Provider passes on current main before consumer's final full rerun.
- Dependency impact: sole remaining full-suite integration blocker after accepted M22. All actual checked-in cold safety tests and native builds pass; do not waive this compile error or call the full suite passed. Resolution SHA pending. No submitted independent review gate has run.

## M23 startup

Reattached fully merged retained branch and fast-forwarded to main 71f54ceb66b63dcc452a01b940545cb42a819ee2. Only exact two fixture files plus own card/inbox authorized; no production or active control edits. Fresh isolated environment required.

### M23 implementation checkpoint

Done: Replaced only native_demand_caller source selection and expansion with the
accepted actual-header helpers. Additive actual-assembly tests cover absent/0/1
and malformed declarations without importing unfinished T11c. Every existing
caller body/assertion is unchanged. Fresh locked Python3.12.13 own environment
installed with `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups`.
Focused provider+sensor-policy suite99 passed21.01s, `/tmp/T21d-M23-focused.log`.
Next: Freeze source, exact fullhost/all12/coordination/ownership and final handoff.
Gotchas: This is fixture compatibility only; no production or new opt-in claim.
Branch state: task/T21d, main base71f54ceb66b63dcc452a01b940545cb42a819ee2,
startupf2c6935. Four exact paths intended, status in-progress; no outside blocker.
REQ-T11c-6 implementation supplied here; integrator records accepted merge SHA.


### M23 final author review handoff

Done: Exact fixture-only REQ-T11c-6 acceptance implemented in source
**7bca49b45f7c721f3de8d9973a79de2b636304a6**. The existing actual-header strict
selector controls the caller's six legacy or ten implemented-owner sources.
All actual caller request bodies, public collaborators and TTL/generation/
recording/STOP assertions remain byte-for-byte unchanged. Ten additive tests
execute the actual fixture assembly with real compiled selector probes; they
capture only its final compiler command. No unfinished T11c source imported,
production stub/marker/API change or physical safety claim.

Done: Fresh own locked Python3.12.13 project/all-group environment installed.
Focused99 passed21.01s (`/tmp/T21d-M23-focused.log`). Exact command
`PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`
passed **3300 tests,16 warnings,492.89s**, exit0,
`/tmp/T21d-M23-full-pytest.log`. Source frozen throughout; no failed/interrupted
M23 gate. Node v26.5.0. All twelve AGENTS dummy-credential firmware builds passed,
logs `/tmp/T21d-M23-build-<env>.log`: rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam,
their four OTA variants,bringup,conntest,tofinit,camtest. Private header absence
verified without reading/copying; no upload or hardware. Host-fixture-only
maintenance makes no new native mode1/mode2 claim.

Done: Coordination32 passed32.118s (`/tmp/T21d-M23-coordination.log`);
ownership4 passed (`/tmp/T21d-M23-ownership.log`), diff check clean. Task-local
plan validation reports the known original-done versus supplemental-in-progress
T05a dependency mismatch (`/tmp/T21d-M23-plan.log`), not claimed passing;
integrator validates synchronized main. All author sessions collected/exited;
process inventory found no remaining author test/build processes.

Next: Integrator mirror/rebase/independent fullhost/all12 gate and merge, then
record REQ-T11c-6 resolution SHA and resume its actual control acceptance. No
unresolved outside edit request; original requester resolution awaits acceptance.
Gotchas: Synthetic source-list selection proves provider compatibility only;
actual API1 owner linkage/behavior is T11c's downstream gate. Preserve the user
stopping point through T11c/T18a/T18b and final merged handoff; no deferred cards.
Branch state: **task/T21d**, main base **71f54ceb66b63dcc452a01b940545cb42a819ee2**,
startupf2c6935, last implementation **7bca49b45f7c721f3de8d9973a79de2b636304a6**.
Only four authorized paths changed. Final handoff commit follows; intended files
committed/clean after final verification. Status **REVIEW**. Author **QUIESCENT**
after final report, then no further commands/edits/amendments until reassigned.

## Integrator acceptance

- Accepted source `55e5edf04b533849fd7571038716faee457c49a3`; tested main `22a9ade18c142d29745b4d6357b1d68e68c7dc01`; merge `c4e907480aeba1f7f00d452322c833494bf77a7f`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.

## M23 accepted fixture resolution

REQ-T11c-6 resolved by `c4e907480aeba1f7f00d452322c833494bf77a7f`. Root3300tests/16warnings465.63s/all12/ownership4 passed on stable55e5edf04b533849fd7571038716faee457c49a3/main22a9ade18c142d29745b4d6357b1d68e68c7dc01. All four submitted file blobs preserved after rebase. Host-only fixture scope, no new native opt-in claim; M22 archive remains. T11c author quiescent at efe669e before root rebase/resumption; required corrected full gate still pending.

## Maintenance M24 — user-authorized firmware performance correction

2026-10-05: User requests implementation and tests after the loop/heap/drop analysis. The integrator assigns one serialized contracts maintenance worker; network/control are quiescent and T13b remains paused. Exact added ownership above is solely for these corrections, not deferred feature implementation.

Acceptance: rate-limit diagnostic enrichment without delaying event ingress; distinguish coalescing/capacity/invalid-metadata counters and expose them truthfully; preserve fixed control reserve and immutable in-flight frames; remove avoidable repeated geometry/snapshot work without weakening freshness, revision, reset, expiry or motor deadlines; reduce demonstrably redundant native RAM with compiled resource evidence; restore truthful per-service profiler fields. Preserve v1/v2 wire compatibility and fail closed when no authentic v2 measurement stamp exists. Add focused regression tests, then full host suite and all12 builds. Report remaining physical performance validation explicitly; no hardware operation or claim of restored10000Hz/250kB. No new cards/deferred features.

### M24 Handoff Notes
- Done: Read current assignment and source-of-truth coordination; exclusive maintenance startup.
- Next: Implement and test the assigned firmware performance corrections.
- Gotchas: Preserve safety deadlines and fail-closed missing v2 metadata; physical validation remains pending.
- Branch state: task/T21d in /Users/gbernal/dev/RRV2-T21d; base main15b6c1c; clean startup commit follows.

### M24 implementation checkpoint
- Done: Bounded1Hz diagnostics enrichment with immediate ingress; separate delivery counters and pressure-only IMU coalescing; producer-sized acquisition buffers; health-only snapshots; exact-input mounting trig cache; honest service profiler; operator performance notes and regressions.
- Done: Focused network/acquisition/safety198 tests passed34.90s (`/tmp/T21d-M24-focused3.log`), including one/two-target native fake builds. Actual WT901 build passed9.54s, staticRAM190580B versus210324B baseline. Ownership26 paths passed before this evidence update; diff whitespace clean.
- Next: Run exact full host suite and all12 firmware builds, ownership and coordination checks. Full gate has not yet run; no review claim yet.
- Gotchas: Existing v2 sensor stamp provider remains unavailable/fail-closed and now increments invalid_metadata, never queue-full evidence. Hardware loop speed, heap trend, radio and physical safety remain unvalidated. No other/deferred cards touched.
- Branch state: task/T21d; base main15b6c1c16c089c853dd4ee642440711f820ef736, startup01c5176; implementation commit follows. All intended changes are owned; isolated host/.venv installed from locked project dependencies, no private files or physical operation.

M24 profiler review addition: actual app/USB adapter regression proves measured
sensor-delivery/estimation labels and untruncated UINT64_MAX delivery counters
within the224-byte formatter;40 adapter tests passed1.96s. The first author full
gate onbfa96a1 was deliberately terminated before completion to add this test;
no result from that interrupted gate is claimed. Production source unchanged;
full gate restarts on the following clean test/evidence commit.


### M24 final review handoff

- Done: All required M24 software corrections and meaningful regressions are committed. Exact full host suite passed **3475 tests,16 warnings,508.25s**. All **12** AGENTS production/OTA/diagnostic builds passed. Gate's source/main stable check was true; authoritative ownership passed **27 paths**. Coordination unittest suite **32 passed20.256s**. Diff whitespace check passes.
- Done: Gate command `PATH="$PWD/host/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-integration-gate.py /Users/gbernal/dev/RRV2-T21d T21d` ran the exact AGENTS pytest command and `pio run -e <env>` for rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam,rrv2_ota,rrv2_wt901_ota,rrv2_cam_ota,rrv2_cam_nocam_ota,bringup,conntest,tofinit,camtest with the documented non-operational environment flags. Nodev26.5.0. No private files or hardware operation.
- Evidence: `/var/folders/5q/z3z38sss3bz0bkf_l3jdl8qh0000gn/T/rrv2-integration/T21d/00cad93815278b0239b726db4eb47e3b0941159d/results.json` and adjacent individual logs. Summary `/tmp/T21d-M24-full-gate2.log`; focused198 tests `/tmp/T21d-M24-focused3.log`; adapter40 `/tmp/T21d-M24-profiler.log`; coordination `/tmp/T21d-M24-coordination.log`.
- Resource evidence: Production linker staticRAM193484B Plus BNO085,190580B WT901,193196B CAM,188572B CAM no capture. WT901 recovered19744B versus210324B baseline; other production variants recovered19736B. Native symbols: safety State18056B within18432B cap, estimator State22152B, sensor slots6112B, two staging buffers1270B each, new delivery counters24B. No measured hardware heap/loop-rate improvement claim.
- Next: Integrator independently review/rebase/retest/merge this maintenance; append accepted decisions and update user handoff. No deferred task or hardware operation is authorized by this maintenance. No unresolved outside ownership request.
- Gotchas: Legacy aggregate drop APIs remain aggregates, not queue-full sensor counters. Actual v2 sensor stamp source remains unavailable/fail-closed, now counted as invalid_metadata. Current acquisition-worker I2C time is not main-loop sensor delivery time. Actual clock rate, heap trend, radio congestion, stack high-water, motion and thermal outcomes remain pending human validation. The historical interrupted bfa96a1 gate is not claimed; the successful00cad93 gate supersedes it.
- Branch state: **task/T21d**, `/Users/gbernal/dev/RRV2-T21d`; base main **15b6c1c16c089c853dd4ee642440711f820ef736**; implementation **bfa96a1**, tested source **00cad93815278b0239b726db4eb47e3b0941159d**. This final commit changes only owned documentation/status after the clean-source gate. All intended files committed; no dirty or intended untracked files. Author tests/build sessions exited. Status **REVIEW**; author **QUIESCENT** after final report, no further edits until assigned.

## Integrator acceptance

- Accepted source `b1de43268b5f0e72d9a71eaefc1e604a778ae1f1`; tested main `15b6c1c16c089c853dd4ee642440711f820ef736`; merge `e975e3ab0cb568cae33f4a05435d48cb07ff22c0`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21d.json`. Physical evidence remains pending where applicable.
