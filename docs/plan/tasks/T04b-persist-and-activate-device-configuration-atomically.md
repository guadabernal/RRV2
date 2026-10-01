# T04b – Persist and activate device configuration atomically

Status: blocked | Lane: control | Branch: task/T04b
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

- REQ-T04b-1 | target owner: active contracts T21b | exact paths: `host/rrv2/runtime/server.py`, `host/tests/contracts/test_config_publication.py` (new owned contracts test), `contracts/protocol/config-transaction.md` | unresolved; no resolution SHA yet.
  - Reason: the existing `ControlHandle.activate_config()` closure reloads only the source candidate via `config_runtime.snapshot_for(profile)`, with epoch zero/readiness validated. T04b can correlate an authenticated `ConfigResult` and construct the existing immutable `ConfigSnapshot`, but cannot publish that active revision to Session/estimator/mapper through the current no-argument closure. Calling it would discard the device's activation proof; mutating runtime state directly violates ownership.
  - Proposed interface: retain no-argument `activate_config()` behavior; extend the same closure to `activate_config(snapshot=None, identity=None)`. Supplying an existing `ConfigSnapshot` requires readiness `active`, matching robot, a nonzero active epoch, and a supplied existing protocol `Identity` for which `transport.current(s, identity)` is true. Supplying identity without snapshot is invalid. Validate everything and the current stopped/publication barrier before mutation; return existing typed `Error` on failure. Reuse `Session.bind_config(snapshot)` and config event publication on success; no await between checks and publication. No new record, codec, network setting, automatic motion, or candidate/result matching in runtime. T04b remains responsible for requested-hash/transaction correlation and only calls this path after a current authenticated durable-active RESULT.
  - Acceptance: actual runtime callback tests preserve no-argument behavior; exact same immutable active snapshot reaches Session, estimator and mapper; wrong robot, absent/stale/replaced identity, moving/not-ready, publication reentrancy and prepare failure leave all prior snapshots unchanged. Capture the callback/identity before an asynchronous completion, replace or disconnect its session, then prove delayed publication is stale and leaves the replacement untouched; test failure during domain preparation rolls back atomically before any commit. No unmerged T04b APIs required: existing ControlHandle Callable and ConfigSnapshot/Identity types suffice. Document the additive callback in the transaction contract. T21b must pass independently before this task consumes it.
  - Dependency impact: blocks T04b host active-publication/arming acceptance; other lanes unchanged, no new card or broad ownership requested. Author explicitly QUIESCENT for integrator coordination/amendment/rebase.

## Handoff Notes

- Done: Read current AGENTS, ROADMAP, card, configuration/transaction/types/control contracts, decisions, integration/source/boundary map, native control/sensor/runtime hooks and host publication adapters. Inspected installed Arduino ESP32 partition CSV/NVS public API read-only. Both production 8 MB and 16 MB tables allocate NVS at 0x9000 with size 0x5000 (20 KiB); CAM canonical fixture is 4,016 bytes. No implementation or hardware action yet. Committed REQ-T04b-1 describes the required existing-owner host publication amendment.
- Next: Integrator assigns REQ-T04b-1 to current T21b, lands independently passing amendment, records resolution SHA and rebases/resumes this same task. Then implement bounded native staging/ledger, canonical validation, stopped persistence/rollback and host correlation using that seam; run required gates. No new scaffold task.
- Gotchas: 64 KiB is the wire maximum, not a proven admitted device capacity. Choose/test a smaller explicit document bound, total internal-memory workspace/ledger budget, and runtime NVS-space admission before BEGIN; retain known-good slot and reserve storage maintenance headroom. Ledger must never evict admitted identities within a boot. Existing motor STOP callback can invalidate incomplete staging without identifying STOP as a disconnect; committed active configuration must survive STOP. Use a nullable owner-local motor STOP observer bound by control::bindFeatureEmitter so shared motor characterization continues linking motors.cpp alone; native adapter tests currently fake control::service and need no new source/SDK link. T04b owned harness will compile actual new config/service/NVS sources with SDK fakes; no production test fallback. Sensors/estimation currently expose no active firmware geometry, so do not fabricate acquisition stamps or claim physical calibration from tests. No secrets/header contents were read or copied.
- Branch state: `/Users/gbernal/dev/RRV2-T04b`, `task/T04b`, base main `0322f68b4c0090ec892d86d26c155a683caed65c`; start commit `65c79fc390f8a189c266c36bd3efa24ffd7e8897`; no implementation commit. This request/handoff commit edits only card and task decision inbox. No running commands, no intended untracked files. Outstanding request REQ-T04b-1. Full pytest/all twelve builds are NOT RUN (implementation blocked); no passes claimed. Checks: scripts/agent/check-ownership.sh T04b PASS (two owned documentation paths); PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p test_*.py PASS (30 tests). Plan validator reports only expected ROADMAP/card metadata mismatch: T04b (branch blocked status ahead of integrator ROADMAP); no other errors. QUIESCENT after request commit; next action belongs to integrator/contracts owner.

Integrator assignment: REQ-T04b-1 provider work is assigned to existing T21b by main63dd0be; resolution remains pending its merge. This branch rebased ontoab6afc1. Native persistence/staging and independent owned tests may proceed now; do not consume the unmerged host publication API or claim complete acceptance. No new card.
