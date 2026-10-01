# T21d – Maintain shared fixtures and migration assertions

Status: done | Lane: contracts | Branch: task/T21d
Depends on: T21c, T04b
Original task: 21

Owns (may edit):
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

M3 status: in-progress; initial/M1/M2 accepted baselines remain archived. T07b request9aac6513 and T05b request85f12c8b authors are explicitly QUIESCENT. No requester implementation exists.

Implement only the following existing-request providers, independently passing on current main. No wire/schema expansion, new cards or feature behavior owned by consumers.

1. REQ-T07b-4: public transport `command_slot(s)` async context manager and actual runtime `_send` scope before begin_command through pending/record/packet construction and awaited write. The initial provider may be inert to preserve current scheduling; T07b supplies bounded captured-session serialization. Preserve existing signatures and exact actual assigned sequence. Tests instrument the real caller for entry/exit/order/failure/cancellation before reservation, never rewrite sequences or inspect private policy state.
2. REQ-T05b-1: migrate only the three named historical control tests in the request with independently tested exact old/new expectations selected by actual asynchronous MissionControl.set_demand declaration. Absence preserves old assertions, malformed presence rejects. New default heterogeneous configs must not reuse first profile; missing required center rejects boundedly; explicit supplied config compatibility remains. Moving/in-flight origin reset rejects without mutation/hidden continuation. Preserve every unrelated assertion, including STOP/sensor-off with no independent demand, explicit reconnect config and all ACK/freshness edges.
3. REQ-T05b-2: document exact existing SENSORS bool/U16TTL projection, <=8 host consumers aggregated into one captured-session wire demand, zero unrelated fields, TTL1..5000ms/on and0/off, no consumer/kind/rate wire encoding, independent bounded native local/remote/USB demand and explicit idle. Document native current-session query semantics; implementation stays T07b. Add only deterministic esp_timer and false/unchanged current-session SDK stubs needed in test_sensor_extraction.py and exact prior control test_config_activation.py/test_authority.py. Preserve source-link/behavior assertions. No public query implementation or demand table in this provider.
4. REQ-T07b-5 composition only: optional public estimator legacy observation/quality/reset and mapping reset preparation ports, with absent-owner compatibility. Adopt precise docs in estimation/control/mapping contracts. Expected ports: observe_legacy_state(profile,encoders,data,uptime_ms,now)->Result[None], read-only legacy_motion_unknown:bool, inherit_legacy_gap(bool)->None (sticky OR), prepare_legacy_reset(profile)->commit, mapping.prepare_reset(calibrated)->commit. Real algorithms and control consumers belong T12b M1. Runtime must normalize only declared observation NOT_READY; preserve all other failures. Admit original raw STATE/uptime/arrival separately from localization. While unknown, skip pose/history/trajectory and ToF projection, expose exact quality through control reader, record pose=None and explicit unknown status. Preserve raw telemetry availability and Session.ready. Carry unknown across reconnect before any legacy mission carry; fail closed on unsupported necessary quality carry. Reset prepares both owners before any publication/mutation, leaves all old pointers/quality/generation on preparation failure, and commits only through existing control-mediated callback. Active configured reset remains rejected. No fabricated gap/time/pose/frame or implicit resume.

- Add independent actual runtime tests in owned contracts/foundation paths with exact fake owner ports covering old absent behavior, gap raw-admission/no-projection/quality reader/record/carry, malformed/error outcomes and atomic reset preparation failure. No import of unmerged T12b/T05b code; actual owner tests remain mandatory after provider acceptance. Do not loosen generic ValueError handling or old strict Odometry tests.
- All other historical T21d Owns entries are read-only for M3 unless specifically listed above. No firmware production source change planned; native stubs/docs only. Full host/all12/ownership/coordination required; root independently rebases/retests/merges before request resolution. No extra protocol opt-in claim required absent native product changes.
