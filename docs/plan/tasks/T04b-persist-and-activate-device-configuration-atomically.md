# T04b – Persist and activate device configuration atomically

Status: in-progress | Lane: control | Branch: task/T04b
Depends on: T02g, T04a, T03b
Original task: 4

Owns (may edit):
- `src/control/**`
- `include/control/**`
- `host/rrv2/control/**`
- `host/tests/control/test_config_activation.py`
- `host/tests/control/config_harness.cpp`
- `docs/plan/tasks/T04b-persist-and-activate-device-configuration-atomically.md`
- `docs/plan/decisions/T04b/DECISIONS.md`

Reads (context only):
- `contracts/config/`
- `contracts/interfaces/config.md`
- `src/control/`
- `platformio.ini`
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

Goal: Apply the config transaction through stopped-only atomic activation and a known-good NVS fallback. Use the agreed hash/revision on both host arming checks and device state.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original configureSpeed at main.cpp:271 applies only signs/gains immediately. Configuration is lost on reboot and no whole-profile hash is acknowledged.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add simulated power-loss tests at receipt, validation, persistence, and activation boundaries.
- Test incompatible board, missing calibration, checksum failure, and retry idempotency.
- Inspect partition/NVS capacity without changing platformio.ini; request contract-owner changes if needed.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T04b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T04b-1 | target owner: active contracts T21b | exact paths: `host/rrv2/runtime/server.py`, `host/tests/contracts/test_config_publication.py` (new owned contracts test), `contracts/protocol/config-transaction.md` | resolved by T21b main merge `c32478e195de7fb4cda435ebf146d08635930c08` (provider semantics documented below).
  - Reason: the existing `ControlHandle.activate_config()` closure reloads only the source candidate via `config_runtime.snapshot_for(profile)`, with epoch zero/readiness validated. T04b can correlate an authenticated `ConfigResult` and construct the existing immutable `ConfigSnapshot`, but cannot publish that active revision to Session/estimator/mapper through the current no-argument closure. Calling it would discard the device's activation proof; mutating runtime state directly violates ownership.
  - Proposed interface: retain no-argument `activate_config()` behavior; extend the same closure to `activate_config(snapshot=None, identity=None)`. Supplying an existing `ConfigSnapshot` requires readiness `active`, matching robot, a nonzero active epoch, and a supplied existing protocol `Identity` for which `transport.current(s, identity)` is true. Supplying identity without snapshot is invalid. Validate everything and the current stopped/publication barrier before mutation; return existing typed `Error` on failure. Reuse `Session.bind_config(snapshot)` and config event publication on success; no await between checks and publication. No new record, codec, network setting, automatic motion, or candidate/result matching in runtime. T04b remains responsible for requested-hash/transaction correlation and only calls this path after a current authenticated durable-active RESULT.
  - Acceptance: actual runtime callback tests preserve no-argument behavior; exact same immutable active snapshot reaches Session, estimator and mapper; wrong robot, absent/stale/replaced identity, moving/not-ready, publication reentrancy and prepare failure leave all prior snapshots unchanged. Capture the callback/identity before an asynchronous completion, replace or disconnect its session, then prove delayed publication is stale and leaves the replacement untouched; test failure during domain preparation rolls back atomically before any commit. No unmerged T04b APIs required: existing ControlHandle Callable and ConfigSnapshot/Identity types suffice. Document the additive callback in the transaction contract. T21b must pass independently before this task consumes it.
  - Dependency impact: blocks T04b host active-publication/arming acceptance; other lanes unchanged, no new card or broad ownership requested. Author explicitly QUIESCENT for integrator coordination/amendment/rebase.

- REQ-T04b-2 | target owner: active contracts T21b (or integrator-designated existing T21c if already closing T21b) | exact paths: `src/app/runtime.cpp`, `host/rrv2/runtime/server.py`, `contracts/protocol/config-transaction.md`, `host/tests/contracts/test_config_publication.py`, `host/tests/contracts/test_protocol_compatibility.py` (or an owner-local contracts test exercising the actual app) | resolved by T21b main merge `c32478e195de7fb4cda435ebf146d08635930c08` (provider semantics documented below).
  - Reason: shipped opted-in app policy supports feature mask zero, so no actual caller can negotiate configuration bit1 plus its stamped-measurement bit0 dependency. Host runtime routes typed STATE only to the currently inert estimator, so the control publication barrier loses fresh stopped evidence after upgrade. The current control handle also lacks a current negotiated identity input. T04b must not report a tests-only transaction implementation as reachable activation.
  - Native additive interface: in the existing opted-in `configureProtocol`, OR a narrowly named `RRV2_CONTROL_CONFIG_FEATURES` declaration from `control/service.h` into `PolicyOptions.supported` when defined; absent declaration means zero and `required` stays zero. T04b will declare exactly bits0|1 only after implementing truthful raw STATE capture (zero revision before activation), configuration and its tests. Current main has no declaration, so this seam passes independently with truthful zero support; default mode0 remains legacy. Provider tests may use an explicit fake owner declaration to verify actual app selection, without altering production feature declarations or pretending the inert current owner is implemented.
  - Host additive interface: expose `transport.negotiated_identity(s)` through the existing bounded control reader key `protocol_identity`, returning the immutable current Identity or None. T04b owns adding its optional ControlInputs property. Offer already-authenticated/decoded typed STATE Sample to the existing `control.receive_feature` callback before normal estimator routing; preserve existing estimator behavior when the control hook is unsupported. Runtime must fence the captured session and event Identity with `transport.current` and negotiated identity before invoking the possibly awaited control callback, then recheck after that await before touching estimator/mapping or returning success. A stale completion returns `Error(STALE)` and never routes into the replacement. T04b's callback itself must recheck current identity after its own awaits before mutating owner state. `Ok(None)` is successful control admission; `Error(UNSUPPORTED)` preserves the original estimator dispatch; other control errors return explicitly without estimator dispatch; malformed callback results/exceptions are failures. After successful control admission, the existing estimator path remains unchanged except that `Error(UNSUPPORTED)` may return the prior control `Ok(None)` for raw STATE delivery. Other estimator errors remain errors, and no calibrated estimate is invented. Raw control admission is distinct from successful calibrated estimation. No chassis transform, invented geometry or global Session mutation is required. T04b owns raw stopped-evidence storage, freshness/current-identity checks, candidate/result correlation and retrying active publication only after matching post-activation STATE.
  - Acceptance: actual app default/opted-in paths prove absent declaration advertises zero; explicit fake owner bits0|1 reach supported policy options without changing required bits. Actual host runtime routes pre-activation zero-revision STATE and post-activation real-revision STATE to the captured control owner; wrong/replaced identities cannot freshen it; unsupported control preserves existing estimator dispatch. Reader follows replacement/closed negotiation state. Pause a control callback, replace/disconnect its captured session, resume it and verify STALE with no estimator/mapping calls or replacement mutation; exercise unsupported, other Error, malformed result, exception and success return cases. Keep REQ-T04b-1 atomic active publication and stopped constraints. T04b's eventual real-owner integration test must negotiate bits0|1, send BEGIN/CHUNK/COMMIT, observe RESULT and matching STATE, then publish the active snapshot without relying on legacy freshness or fabricating an active configuration in advance.
  - Dependency impact: blocks final T04b actual host/device activation integration and final review, not independent native persistence checks. No new card/dependency or broad ownership request. Author quiesces after the accompanying safe native checkpoint so the integrator can coordinate exact existing-owner acceptance.

## Handoff Notes

- Done: Native implementation checkpoint `cbf1507cd3bc2c46ed129adfb1e56332313ea891`: bounded transaction engine, generated closed schema/native semantic validation, exact-byte SDK SHA, dual-slot NVS/selector, stopped motor barrier, STOP tombstones, immutable active owner snapshot, truthful zero-revision raw STATE before activation and active revision afterward. SDK-backed source harness covers actual service/motor/NVS caller paths; 4,608-byte admission and 32 retained identities, modeled six maximum-size updates with 24 preexisting NVS entries. Required host publication and real negotiated reachability remain incomplete; requests REQ-T04b-1/-2 are committed rather than worked around.
- Next: Integrator amends existing T21b with precise REQ-T04b-2, then lands the independently passing provider together with REQ-T04b-1. Record exact provider merge SHA, rebase/resume this same task, implement bounded host candidate/result/STATE correlation and arming checks, declare actual owner bits0|1 only when complete, and test real negotiated config transport through active snapshot publication. Rerun exact full host/all12/ownership after integration. Do not mark review yet.
- Gotchas: Never consume the unmerged provider API. The current default/opted-in app cannot yet advertise this configuration owner, and host typed STATE routing is still missing; direct native tests are not a deployment claim. Native STOP invalidates staging without claiming disconnect identity; committed active config survives. Selected configuration rejects legacy raw/speed/single-wheel/configure calls pending T05a authority. Unreadable NVS stays disarmed; no partition erase/reconfiguration. Side swapping is explicitly unsupported. Evidence validation checks metadata only, never physical calibration. Firmware consumers with inert sensor/estimator implementations must not invent calibrated stamps. Existing shared boundary-test failure is the known T21b REQ4 provider prerequisite, already fixed in provider checkpoint `d0a2c11` under main grant `c6d7c51`, still pending merge here; no assertion changed or failure waived.
- Branch state: `/Users/gbernal/dev/RRV2-T04b`, `task/T04b`; rebased base main `ab6afc11dc7188d1528a5a0bbdf422eafa942baf`; resumed annotation `bfa7f773bc2718227e74f4c02ce0da1b69d610a8`; last implementation `cbf1507cd3bc2c46ed129adfb1e56332313ea891`. This handoff/request commit adds only task card and decision inbox. After commit, no dirty/intended-untracked files or running sessions; author explicitly QUIESCENT for provider amendment/rebase. Outstanding REQ-T04b-1 assigned by main `63dd0be` (merge resolution pending), new REQ-T04b-2 unresolved. Precise next action belongs to integrator/contracts owner.
- Checks: isolated `host/.venv` created with `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv`; installed repository-declared `host/requirements.txt` and `host/requirements-fleet.txt`. `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -xq -p no:cacheprovider --disable-warnings host/tests/control/test_config_activation.py host/tests/foundation/test_motor_extraction.py`: 65 passed. Exact full command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **844 passed, 1 failed, 16 warnings**, 136.54 s; only failure is the known provider-owned T21b transport grant characterization in `test_phase0_boundaries.py:155`, reproduced individually. All twelve `pio run` environments from AGENTS pass with absent `include/robot_local.h` and the prescribed non-operational credentials; combined build 72.51 s. No uploads. `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p test_*.py`: 30 passed. `scripts/agent/check-ownership.sh T04b`: passes 17 owned paths. `git diff --check`: passes. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py`: PASS (67 cards, metadata/DAG/ownership; no mismatch at this checkpoint); no full-suite pass or acceptance completion claimed.

Integrator provider assignment: main3a59ef046a16f1703a4110bad7fae0dc28964521 assigns REQ2 exact existing-owned app/runtime/contracts acceptance to T21b. Clean rebase completed. REQ1/2 remain unresolved until provider merge; independent host transaction/correlation core may proceed using already-declared types and owned tests, but final real caller integration must wait for main provider SHA. No feature declaration claiming absent functionality.

### Host core checkpoint (2026-10-01)

- Done: implemented independent owner-local `ConfigTransactions` with existing shared immutable types and injected composition callbacks. Bounds: 16 peers, one candidate/send per peer, 4,608 document bytes, 1,024 tree nodes, 32 non-evicting ID/hash entries per current session, 8 MiB logical retained admission charge. Correlated durable RESULT plus matching fresh stopped raw STATE are required for publication; receipt-before-drain is supported without optimistic activation. Explicit COMMIT-only retry recovers lost RESULT/STATE or bounded send expiry, ABORT permits a fresh ID, and delayed retired replies cannot mutate the replacement. Valid operation failures remain admitted events with typed status/begin outcome; malformed/stale correlations remain typed rejection. Added deterministic clock, stalled-peer, replacement, bounded storage, malformed payload and publication failure tests. No provider API consumed and no native feature declaration enabled.
- Next: integrator merges T21b, rebases this clean branch, records REQ1/2 resolution SHA and resumes author. Then reread resolved runtime/app/contract interface, bind current identity/raw STATE/ConfigResult/config command in owned host control, enable truthful bits0|1 in owned native header, and add actual runtime/transport tests including connected/retryable NACK, timeout and publication-not-ready. Run exact full host suite, all twelve firmware builds (plus relevant opted-in caller proof), ownership/diff/coordination checks before review.
- Gotchas: current callbacks are independently tested injection points only; real caller integration and complete acceptance remain pending. Raw STATE is not calibrated estimation. `matches` is config eligibility, never authority. Retired historical transaction IDs cannot be reused within the current host session; native per-boot ledger remains authoritative across reconnects. Deadline default10s (allowed0.01–60s); status/receipt expires reply waiting without an autonomous background task. No physical calibration, hardware operation or uploading occurred. Known old-base shared foundation ownership characterization remains provider-owned T21b REQ4; no assertion changed or failure waived.
- Branch state: `/Users/gbernal/dev/RRV2-T04b`, `task/T04b`; base main `3a59ef046a16f1703a4110bad7fae0dc28964521`; resumed annotation `c5484c298b4588e9f49b9d55b34bc157d0d5a8e8`; last implementation `e71937d60ba446745910c14b01a58bf21a965a48`. This subsequent commit changes only this handoff. No dirty/intended-untracked files or running sessions remain after commit; author explicitly QUIESCENT for provider rebase. REQ-T04b-1 and REQ-T04b-2 remain unresolved until the provider merge SHA; card stays blocked, not review.
- Checks: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -xq -p no:cacheprovider --disable-warnings host/tests/control/test_config_activation.py host/tests/foundation/test_motor_extraction.py`: **98 passed**,7.82s. `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **30 passed**,19.174s (its printed merge is disposable test-fixture work only). `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py`: PASS67cards. `scripts/agent/check-ownership.sh T04b`: PASS18ownedpaths/base3a59ef0. `git diff --check`: PASS. Full suite/all12 not repeated for this independent host-only checkpoint at integrator direction; prior native checkpoint outcomes above remain historical, not final acceptance. Exact full suite and firmware matrix are required after provider integration.

## Provider resolutions and resume

REQ-T04b-1 and REQ-T04b-2 are resolved by independently verified T21b merge c32478e195de7fb4cda435ebf146d08635930c08 (931 host tests, all12 default and2 opt-in builds). Clean rebase onto main4f846ed completed. Actual provider APIs now exist on main; implement real owner integration/declaration and end-to-end transaction/state correlation, then full final gates. Prior known shared boundary assertion also resolved by this merge.
