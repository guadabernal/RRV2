# T21b – Implement negotiated protocol compatibility

Status: in-progress | Lane: contracts | Branch: task/T21b
Depends on: T04a, T06b
Original task: 21

Owns (may edit):
- `contracts/protocol/**`
- `include/protocol/**`
- `include/fleet_wire.h`
- `host/rrv2/protocol/**`
- `host/fleet_protocol.py`
- `host/tests/contracts/**`
- `host/tests/fleet_wire_test.cpp`
- `host/tests/fixtures/wire/**`
- `docs/FLEET_PROTOCOL.md`
- `host/rrv2/runtime/server.py`
- `host/rrv2/transport/server.py`
- `src/app/runtime.cpp`
- `host/tests/foundation/test_firmware_lifecycle_seams.py`
- `host/tests/foundation/test_phase0_boundaries.py`
- `host/tests/foundation/test_host_policy_binding.py`
- `docs/plan/tasks/T21b-implement-negotiated-protocol-compatibility.md`
- `docs/plan/decisions/T21b/DECISIONS.md`

Reads (context only):
- `contracts/protocol/`
- `include/protocol/`
- `host/rrv2/protocol/`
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
- Anything not explicitly listed in Owns, including parents' `__init__.py` files outside the owned subtree.

Goal: Implement version/capability negotiation and boot/session envelope support as opt-in contracts. Existing v1 peers retain their tested behavior while lanes adopt negotiated features.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- The old suite explicitly expects duplicate-active-ID rejection and quick exploration carry-over. New replacement semantics must be tested for negotiated peers without silently rewriting v1 behavior.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Resolve REQ-T21b-5 with only the exact host policy fixture migration: Selected fake supplies explicit matching active negotiation identity and the typed STATE expectation becomes control→estimator→mapper. Preserve all other identity, drain, legacy/default and detached-estimate assertions. New stale/unsupported/failure routing tests remain in contracts-owned tests.
- Resolve REQ-T04b-2 (request ed491d4): in existing opted-in app selection OR the optional control-owned RRV2_CONTROL_CONFIG_FEATURES declaration into supported bits; absent means zero, required remains zero, default legacy unchanged. Tests exercise actual app with absent declaration and a fake implemented owner declaring exactly stamp+config bits0|1; production owner remains inert until T04b lands.
- REQ-T04b-2 host provider: add immutable current negotiated identity through ControlHandle.read("protocol_identity"). Offer authenticated typed STATE to control.receive_feature before estimation, fencing captured session/identity before and after awaited callback. Ok(None) is admission; Unsupported preserves old estimator routing; other errors stop routing; malformed/raised callbacks fail. Successful control admission may replace estimator Unsupported with Ok(None), never inventing a calibrated estimate. Test zero-revision and active-revision samples, exact return semantics, wrong/replaced/closed identities, paused callback replacement/disconnect, no stale estimator/map/replacement mutation. Document T04b raw freshness/correlation responsibilities in config-transaction.md and prove independently before consumer merge.
- Resolve REQ-T21b-4 with only the exact T21b/contracts/host/rrv2/transport/server.py boundary-test exception, requiring its explicit T06b dependency and completed provider. Preserve all other cross-lane and compatibility-shim assertions; test unrelated grants remain rejected.
- Resolve REQ-T21b-3 with a narrow immutable negotiated_identity(s) query in transport/server.py: only current live matching registry/binding and active version2 policy identity succeeds; absent/legacy/negotiating/closing/stale instances return None. Runtime releases deferral only on actual successful current negotiation, discards held legacy continuations, stays unready and starts no legacy controller; later validated owner readiness is visible. Preserve default resume behavior.
- Resolve REQ-T04b-1 through existing runtime/server.py and a new owned contracts test: preserve no-arg activate_config; add active ConfigSnapshot plus current Identity publication under stopped/reentrancy checks, using existing atomic Session.bind_config preparation. Test exact immutable publication to Session/estimator/mapper, wrong/missing/stale identity, moving/reentrant/prepare failure and delayed obsolete-session completion with no partial mutation. Document in config-transaction.md; no unmerged T04b implementation dependency.
- Resolve REQ-T21b-2 in exact app runtime path: explicit RRV2_PROTOCOL_MODE 0/default legacy, 1/prefer_v2, 2/require_v2; reject invalid modes. Only opt-in builds allocate fixed NegotiatedState and configure before truthful upgrade/camera advertisement. Shipped supported/required feature masks stay zero. Test actual default/opted-in app paths and configuration rejection, all12 default builds plus real Plus mode1 and CAM mode2 builds.
- Resolve REQ-T20a-2 through only additive shared camera SDK fake send_wait_timeout, CAMERA_GRAB_WHEN_EMPTY=0 and unused httpd_resp_set_status stub; preserve every existing startup/route/detection/sleep/default-buffer assertion. Prove compatibility passes independently before T20a activation.
- Resolve REQ-T21b-1 after the independently passing T06b generic policy-selection seams land: explicit instance-local FleetServer protocol_options selects protocol-owned policies, default None preserves legacy behavior; actual host/native opted-in caller tests prove truthful capability advertisement and no replay of held legacy CONFIG/sensor/exploration effects after upgrade. No global policy mutation or tests-only selection.
- Add old-host/new-device and new-host/old-device compatibility matrices in codec tests.
- Test unknown capabilities, wraparound, malformed floats, replay, expired commands, and unsupported versions.
- Ship version-aware fixture helpers so downstream lane tests need not edit legacy tests.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T21b` succeeds; handoff and task-scoped decision notes are committed.

Tags: protocol-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T21b-1 | target owners: T06b network and T21b contracts via integrator amendment | exact paths: T06b `host/rrv2/transport/server.py`, `include/network/fleet_network.h`, `src/network/fleet_network.cpp`; T21b `host/rrv2/runtime/server.py` | reason: real callers always construct the inert default policy, so production cannot select an instance-scoped negotiated policy without global monkeypatching or changing legacy defaults. | proposed interface: add optional keyword-only `policy_factory=None` to `ConnectionServer.__init__`; retain `None` as dynamically resolved `protocol.create_policy`, otherwise invoke the supplied factory with private `Credentials` once per connection and for the existing unbound legacy write fallback. Native add a six-argument `fleetBegin(..., const protocol::FeatureHooks&, bool (*configurePolicy)(protocol::SessionPolicy&))`; existing overloads forward with nullptr. Invoke this callback once during initialization on the network-owned policy after feature binding and before any socket/session startup; false disables startup. The callback uses only methods already present on main in T06b tests, retaining private credentials inside policy. No new T21b-only type/method is required by this seam. Existing `fleetSetCapability(bit,on)` remains the explicit advertisement path, with upgrade bit31 set only by a caller that actually configured negotiation and camera bit4 only for compiled camera support. T21b adds `FleetServer(..., *, protocol_options=None)` passing an instance-local factory to transport; None retains the exact legacy path. Protocol-owned `PolicyOptions(mode=legacy|prefer_v2|require_v2,supported=U64,required=U64)` and `create_policy(credentials,options=...)` / native `SessionPolicy.configure(options)` retain legacy defaults. | acceptance: T06b proves two independent host factories/native callback invocation and rejection with existing inert policies, unchanged default behavior, no startup side effects on failed configuration and full baseline checks; T21b exercises actual opted-in host/native callers, truthful HELLO advertisement, old/new compatibility, stopped exchange and ordered drain barriers. Negotiated success never replays held legacy CONFIG/sensor/exploration effects. | dependency/order: T06b implements/merges these inert generic seams first and passes independently on current main; T21b then rebases before adding runtime injection/use. Core owned codecs/policy work may continue while only caller integration is blocked. No new card or mutually dependent build. | resolution: 8a99a48e133a320b4dc53edb0e3a33a9af69dc9a (T06b generic host factory/native callback independently passed and merged).
- REQ-T21b-2 | target owner: contracts T21b via integrator amendment | exact path: `src/app/runtime.cpp` | reason: the generic native callback permits programmatic callers, but the shipped application currently has no explicit build selection path. | proposed interface: optional `RRV2_PROTOCOL_MODE` compile setting 0 legacy (default), 1 prefer_v2, 2 require_v2; reject other values. Only opt-in builds allocate one static caller-owned NegotiatedState and pass a configure callback to the new six-argument fleetBegin. The callback binds PolicyOptions with supported/required masks zero (no unimplemented owner features advertised), then sets upgrade bit31 and compiled camera bit4 using existing fleetSetCapability only after successful policy configuration. Default builds preserve the original five-argument fleetBegin and exact capabilities/behavior. No global runtime options or secret provisioning changes. | acceptance: native actual-app fake/compile tests prove default path unchanged, explicit selection reachable, truthful bits and rejected configuration prevents startup; all twelve default synthetic build variants pass, plus explicit opt-in compile checks. | dependency/order: implement only after REQ-T21b-1 transport seam is on main and this exact path grant lands; independent protocol work continues. No new card. | resolution: 2b5126ffdfa6edbd8f65224fff646907e0053bbc (exact ownership/acceptance approved; REQ1 transport seam still pending T06b).
- REQ-T21b-3 | target owner: contracts T21b via integrator exact amendment while network lane is free | exact path: `host/rrv2/transport/server.py` | reason: runtime must distinguish actual successful v2 completion from configured preference before releasing negotiation deferral; existing public current(s,identity) validates a supplied identity but cannot supply session-bound completion evidence, and diagnostics retention must not gate control. | proposed interface: narrow `ConnectionServer.negotiated_identity(s)->Identity|None` query; return only a detached immutable Identity when the registry's current live session and policy binding agree, policy version is2 and protocol-owned `active_identity()` returns that matching Identity. Default SessionPolicy.active_identity returns None; negotiated policy returns its bound identity only after final ACK. Unknown, replaced, closing and negotiating sessions return None. No mutable policy/session handle or diagnostic dependency is exposed. Runtime uses this query plus current fencing for the existing resume_start effect: discard held legacy ACK/explore/sensor continuations, clear deferral, remain ready=false and start no legacy controller; later validated control owner mark_ready becomes visible. | acceptance: pre-confirmation/preference-only/legacy/stale/closed query returns None; successful current v2 returns exact identity; two-instance isolation; post-upgrade disarmed/no-auto-resume and future owner readiness visible; existing legacy resume remains unchanged. | dependency/order: exact same-card amendment, no provider/new prerequisite card; only readiness release blocked while independent owned app/codec work continues. | resolution: 63dd0be (exact query ownership/acceptance approved; main ab6afc1 verifies new T06b dependency and zero overlap).
- REQ-T21b-4 | target owner: contracts T21b via exact integrator amendment | exact path: `host/tests/foundation/test_phase0_boundaries.py` | reason: the full host gate has one failure because test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims still assumes every transport path belongs only to network, rejecting the authoritative main-approved T21b transport/server.py exception. | proposed change: recognize only the exact tuple (T21b card, contracts lane, host/rrv2/transport/server.py), requiring T21b's explicit T06b dependency and completed T06b provider card; retain generic cross-lane and all compatibility-shim checks unchanged. Do not permit arbitrary contracts transport ownership. | acceptance: focused boundary test and exact full host suite pass with existing approved metadata; unrelated lane/shim ownership continues to fail the existing assertions. | dependency/order: same-card characterization compatibility amendment only, no production/API change or new prerequisite card; worker quiesces before amendment/rebase and reruns full author gates afterward. | resolution: c6d7c51 (exact boundary characterization path and acceptance granted; implement before final review).
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Read assigned context/contracts, created isolated Python3.12.13 environment with `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv` and installed declared requirements using `uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`. Implemented independent Python/native exact feature codecs and explicit policy core: stopped host WELCOME/STOP/offer/confirmation flow, native ACK drain barriers, capability/dependency/identity/sequence fences, typed feature routing, bounded state observation cache, and unchanged inert defaults. Added version-aware synthetic Peer helpers and native/Python codec/exchange tests. Core is a checkpoint, not complete acceptance.
- Next: Integrator rebases onto independently merged T06b `8a99a48e133a320b4dc53edb0e3a33a9af69dc9a`, annotates REQ1 resolution and resumes. Implement granted runtime/app selection and actual-caller/partial-drain tests using the now-landed generic seams. Add opted-in Plus mode1 and CAM mode2 real PIO checks, then full exact host regression/all12 default builds/coordination/ownership before review. Finish contract/API documentation and malformed/owner isolation coverage. No new prerequisite card.
- Gotchas: Host successful upgrade must not replay legacy CONFIG/sensor/exploration callbacks. Integrator identified that permanently retained deferral would block later legitimate owner readiness; next change will use existing resume_start with an explicit negotiated runtime branch that clears deferral/discards legacy pending effects while remaining disarmed and starting no legacy controller. Native final ACK remains negotiating until its post-drain set_version barrier; buffer/stamp storage is caller-owned fixed memory, must outlive the policy and must not be shared/reconfigured. Public owner features stay unavailable unless explicitly selected; native app selection will initially advertise zero feature bits. Default SessionPolicy remains <=96 bytes with no allocation. REQ-T21b-1 awaits integrator resolution annotation/rebase; REQ-T21b-2 app ownership granted at2b5126f. No unauthorized paths edited or unmerged APIs consumed.
- Branch state: `task/T21b`, `/Users/gbernal/dev/RRV2-T21b`, current base main `2b5126ffdfa6edbd8f65224fff646907e0053bbc`; last code implementation `4589649` (camera fake), last documentation `d20d0ac`, core rebased to `dbcbc82`. Request2 commit `f5641dc`; request1 is preserved in the rebased card. All intended core files committed; this handoff is a separate commit. No dirty/untracked intended files after handoff, isolated environment ignored. Author QUIESCENT for T06b provider merge rebase; not a review submission.

Checkpoint validation:

- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -x -p no:cacheprovider --disable-warnings host/tests/contracts/test_feature_wire.py host/tests/contracts/test_negotiation.py host/tests/foundation/test_native_session_policy.py host/tests/contracts/test_config_transaction.py`: **118 passed**,7.82s; `/tmp/rrv2-t21b-checkpoint.log`. Includes native sanitizer builds, exact legacy/config baseline, host/native exchange core, malformed/truncated payloads and floats, identity, feature selection, replay/expiry and existing native static/stack/no-allocation checks.
- Initial focused compile found one unused native variable under `-Werror`; removed it, then repeated the complete focused command above successfully.
- `git diff --check`: pass. Full host regression, all12 firmware builds, actual opted-in app builds, coordination and final ownership gate remain to run after integration is complete; none is claimed passed at this checkpoint. All launched test sessions exited0; no running test/build process remains.

Integrator annotation: rebased onto 2b5126ffdfa6edbd8f65224fff646907e0053bbc with exact main Owns/acceptance. Shared dependent implementation remains pending the separately recorded provider merge; core owned work may continue.

Camera compatibility checkpoint before T20a activation:

- REQ-T20a-2 implemented in4589649 with exactly send_wait_timeout, CAMERA_GRAB_WHEN_EMPTY=0 and an assert-false unused httpd_resp_set_status stub. All existing assertions remain unchanged. Same pytest flags with `host/tests/foundation/test_firmware_lifecycle_seams.py`: **7 passed**,1.27s; `/tmp/rrv2-t21b-camera-compat.log`.
- Same pytest flags with `host/tests/foundation/test_native_network_binding.py`: **22 passed**,4.83s; `/tmp/rrv2-t21b-network-core.log`. Includes actual default/fake-policy network behavior, static stack reports and no-allocation checks.
- Both launched sessions exited0; no active build/test remains. Clean-tree/ownership/diff checks repeated after this handoff. Full final checks still await actual-caller/app integration.

Integrator resume: T06b seam is now on main at resolution SHA above; rebased onto a0ca3d7. Caller integration may proceed through granted runtime/app paths. Shared camera compatibility is provider work in this card, pending full integration.

Integrator provider assignment: REQ-T04b-1 (request11b957515812eb0b6c2f81d1274e496059c7c6bd) is now required by main acceptance through existing runtime/server.py, contracts tests and config-transaction.md. Extend active snapshot publication independently before T04b consumes it; no T04b code imported. Rebase ontoab6afc1 reconciled card-only conflicts by retaining authoritative main metadata plus historical requests/handoffs; all implementation remained unchanged.


### Caller integration checkpoint, pending REQ-T21b-4

- Done: Implemented granted FleetServer per-instance opt-in, current negotiated-identity query, safe disarmed deferral release, typed atomic active snapshot publication, native explicit mode selection and actual app/network caller tests. Documented production selection, bounded storage, readiness/authority separation and T04b publication responsibilities. Shared camera compatibility remains included. Runtime focused tests70 passed; actual native caller matrix13 passed; final strengthened native cache/owner tests24 passed.
- Next: Integrator grants exact shared boundary characterization path from REQ-T21b-4, rebases, annotates resolution and resumes. Implement only that narrow exception; rerun exact full host suite/all12 default builds plus mode1 Plus/mode2 CAM, coordination and ownership; then submit review. No product feature remains deferred behind this request and no acceptance is waived.
- Gotchas: Full host result is **896 passed,1 failed,16 warnings**,129.48s. Sole failure is the boundary characterization rejecting main's approved T21b exact transport/server.py ownership. This is not a passing full gate or review submission. Native acquisition-cache test was strengthened after its full-run execution; its complete24-case module then passed. Native final ACK remains within the deadline/drain barrier; successful host upgrade leaves ready=false, and typed active publication does not require legacy ready. Control still owns durable RESULT/candidate correlation and arming. REQ1/2/3 are resolved; REQ4 pending.
- Branch state: `task/T21b`, `/Users/gbernal/dev/RRV2-T21b`; base main `ab6afc11dc7188d1528a5a0bbdf422eafa942baf`, last implementation/request commit `99f5b0b612eead58f924e34da80ea1a364802ef7`. All intended changes committed, no dirty/untracked intended files after this handoff. All launched pytest/PIO/coordination processes have exited; author QUIESCENT for exact amendment/rebase. Status blocked, not review.

Checkpoint commands and outcomes:

- Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`:896 passed,1 boundary-characterization failure,16 warnings; `/tmp/rrv2-t21b-full-tests.log`. Focused reproduction of that exact boundary test failed identically. Runtime/host baseline focused command:70 passed3.17s, `/tmp/rrv2-t21b-runtime.log`. Native actual-caller13 passed5.95s, `/tmp/rrv2-t21b-native-callers.log`; native codec/policy24 passed0.56s after cache strengthening, `/tmp/rrv2-t21b-native-cache.log`.
- Confirmed `test ! -e include/robot_local.h`, then `RRV2_OTA_PASSWORD=rrv2-build-check-only` and `PLATFORMIO_BUILD_FLAGS='-DRRV2_WIFI_SSID=\"rrv2-build-check\" -DRRV2_FLEET_TOKEN=\"00000000000000000000000000000000\" -DRRV2_OTA_PASSWORD=\"rrv2-build-check-only\"' pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`: all12 succeeded67.885s; `/tmp/rrv2-t21b-default-builds.log`.
- Same non-operational flags plus `-DRRV2_PROTOCOL_MODE=1`, `pio run -e rrv2`:success7.904s, `/tmp/rrv2-t21b-mode1-plus.log`. Same plus `-DRRV2_PROTOCOL_MODE=2`, `pio run -e rrv2_cam`:success7.377s, `/tmp/rrv2-t21b-mode2-cam.log`. No upload/hardware/secrets access.
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`:30 passed20.205s. Plan validator passed before branch-local blocked status; integrator synchronizes ledger during amendment. Ownership passed26 changed paths against authoritative main. `git diff --check`:pass. Initial harness compile used an integer where fleet::Type was required; fixed to fleet::COMMAND. Initial native harness observed queued offer before its next drain; corrected fixture scheduling and reran all13 successfully. No product check was weakened.

Integrator resume: clean rebase onto main c6d7c51 completed; REQ4 exact grant recorded. Implement its narrow characterization compatibility and rerun full final gates. All production changes preserved.


### Passing checkpoint before announced T04b reachability amendment

- Done: REQ-T21b-4 exact boundary exception implemented with an explicit completed T06b prerequisite and ten synthetic positive/negative cases. Full current acceptance passes:907 host tests, all12 default firmware builds, Plus mode1/CAM mode2 builds, coordination30, plan validation, ownership27 and diff check. No product implementation changed during this amendment. REQ1–4 are resolved on main; shared camera compatibility and active publication remain independently passing.
- Next: Integrator requested quiescence for the forthcoming committed REQ-T04b-2 reachability amendment in already-owned runtime/app/test paths. Read its exact request and authoritative acceptance after rebase; only then implement required default-inert feature declaration/typed STATE/control identity seams and repeat full gates. No such addition has been edited yet. This is a passing checkpoint, not a review submission while the announced acceptance amendment remains pending.
- Gotchas: Default native masks remain zero; owner support cannot be advertised before its implementation declaration. Default v1 behavior and legacy no-argument activation remain unchanged. Existing snapshot publication does not grant motion/readiness; typed control still owns durable result/transaction/reset/arming validation. Firmware builds and synthetic tests do not establish physical readiness.
- Branch state: `task/T21b`, `/Users/gbernal/dev/RRV2-T21b`; base main `c6d7c5110585d3074176fe0d1e2f0375f7b99398`, last implementation `a1f1b13ad36a42a6e7dc630385d1796cb9ecfea3` (boundary characterization), rebased caller implementation `66c6127`. All intended changes committed; no dirty/untracked intended files after handoff. All T21b test/build processes exited0; author QUIESCENT for exact acceptance amendment/rebase, status in-progress.

Final current-scope author checks (Python3.12.13 isolated environment with declared dependencies; Nodev26.5.0 available):

- Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **907 passed,16 warnings**,146.83s; `/tmp/rrv2-t21b-full-final.log`. Focused full boundary module43 passed2.92s before that exact full run.
- Confirmed private header absent using `test ! -e include/robot_local.h`. Exact AGENTS non-operational credentials/flags and all12 `pio run -e` environments listed in the preceding checkpoint: **12 succeeded**,83.555s; `/tmp/rrv2-t21b-default-builds-final.log`. Same flags plus `-DRRV2_PROTOCOL_MODE=1`, `pio run -e rrv2`:success6.630s; plus `-DRRV2_PROTOCOL_MODE=2`, `pio run -e rrv2_cam`:success6.878s; `/tmp/rrv2-t21b-mode1-plus-final.log`, `/tmp/rrv2-t21b-mode2-cam-final.log`. No upload, hardware or private-header access.
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`:30 passed34.516s; `/tmp/rrv2-t21b-coordination-final.log`. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py`:67-card DAG/metadata/acceptance/ownership pass; `/tmp/rrv2-t21b-plan-final.log`. `scripts/agent/check-ownership.sh T21b`:27 changed paths within authoritative main Owns; `git diff --check`:pass. Clean-tree/ownership/diff repeated after handoff commit.

Integrator provider amendment: REQ-T04b-2 request ed491d4f4f000ca13c53964d2c034fb6c74c7965 assigned at main3a59ef0 through existing app/runtime/contracts paths. Clean rebase completed; implement exact new acceptance with independent inert-owner tests, then full gates. T04b remains responsible for real owner declaration/raw freshness/correlated activation after provider merge.
