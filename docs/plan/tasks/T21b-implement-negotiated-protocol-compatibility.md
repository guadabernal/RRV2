# T21b – Implement negotiated protocol compatibility

Status: blocked | Lane: contracts | Branch: task/T21b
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

- REQ-T21b-1 | target owners: T06b network and T21b contracts via integrator amendment | exact paths: T06b `host/rrv2/transport/server.py`, `include/network/fleet_network.h`, `src/network/fleet_network.cpp`; T21b `host/rrv2/runtime/server.py` | reason: real callers always construct the inert default policy, so production cannot select an instance-scoped negotiated policy without global monkeypatching or changing legacy defaults. | proposed interface: add optional keyword-only `policy_factory=None` to `ConnectionServer.__init__`; retain `None` as dynamically resolved `protocol.create_policy`, otherwise invoke the supplied factory with private `Credentials` once per connection and for the existing unbound legacy write fallback. Native add a six-argument `fleetBegin(..., const protocol::FeatureHooks&, bool (*configurePolicy)(protocol::SessionPolicy&))`; existing overloads forward with nullptr. Invoke this callback once during initialization on the network-owned policy after feature binding and before any socket/session startup; false disables startup. The callback uses only methods already present on main in T06b tests, retaining private credentials inside policy. No new T21b-only type/method is required by this seam. Existing `fleetSetCapability(bit,on)` remains the explicit advertisement path, with upgrade bit31 set only by a caller that actually configured negotiation and camera bit4 only for compiled camera support. T21b adds `FleetServer(..., *, protocol_options=None)` passing an instance-local factory to transport; None retains the exact legacy path. Protocol-owned `PolicyOptions(mode=legacy|prefer_v2|require_v2,supported=U64,required=U64)` and `create_policy(credentials,options=...)` / native `SessionPolicy.configure(options)` retain legacy defaults. | acceptance: T06b proves two independent host factories/native callback invocation and rejection with existing inert policies, unchanged default behavior, no startup side effects on failed configuration and full baseline checks; T21b exercises actual opted-in host/native callers, truthful HELLO advertisement, old/new compatibility, stopped exchange and ordered drain barriers. Negotiated success never replays held legacy CONFIG/sensor/exploration effects. | dependency/order: T06b implements/merges these inert generic seams first and passes independently on current main; T21b then rebases before adding runtime injection/use. Core owned codecs/policy work may continue while only caller integration is blocked. No new card or mutually dependent build. | resolution: pending.
- REQ-T21b-2 | target owner: contracts T21b via integrator amendment | exact path: `src/app/runtime.cpp` | reason: the generic native callback permits programmatic callers, but the shipped application currently has no explicit build selection path. | proposed interface: optional `RRV2_PROTOCOL_MODE` compile setting 0 legacy (default), 1 prefer_v2, 2 require_v2; reject other values. Only opt-in builds allocate one static caller-owned NegotiatedState and pass a configure callback to the new six-argument fleetBegin. The callback binds PolicyOptions with supported/required masks zero (no unimplemented owner features advertised), then sets upgrade bit31 and compiled camera bit4 using existing fleetSetCapability only after successful policy configuration. Default builds preserve the original five-argument fleetBegin and exact capabilities/behavior. No global runtime options or secret provisioning changes. | acceptance: native actual-app fake/compile tests prove default path unchanged, explicit selection reachable, truthful bits and rejected configuration prevents startup; all twelve default synthetic build variants pass, plus explicit opt-in compile checks. | dependency/order: implement only after REQ-T21b-1 transport seam is on main and this exact path grant lands; independent protocol work continues. No new card. | resolution: pending.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: Created `task/T21b` from main `558cc95b8c6d4cd9b346655903f46b616a506572` at `/Users/gbernal/dev/RRV2-T21b`. Start commit contains coordination only; no implementation yet.

Integrator annotation: runtime/server.py grant and acceptance authorized3050125. REQ-T21b-1 remains pending T06b independently passing seam merge. Core codecs/policy implementation may proceed; do not use the unmerged transport seam.
