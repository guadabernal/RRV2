# T07b – Separate host liveness freshness and writes

Status: in-progress | Lane: network | Branch: task/T07b
Depends on: T07a, T21d, T05a
Original task: 7

Owns (may edit):
- `src/network/fleet_network.cpp`
- `host/tests/network/test_host_heartbeat_native.py`
- `host/rrv2/transport/**`
- `host/rrv2/registry/**`
- `host/tests/network/test_host_liveness.py`
- `docs/plan/tasks/T07b-separate-host-liveness-freshness-and-writes.md`
- `docs/plan/decisions/T07b/DECISIONS.md`

Reads (context only):
- `host/rrv2/transport/`
- `contracts/interfaces/`
- `host/rrv2/control/`
- `host/rrv2/estimation/`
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

Goal: Keep connections alive through transient delay and publish independent link, STATE, and sensor freshness. Move per-robot writer deadlines behind the transport interface without extending motion validity.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original fleet_server.py:231 times out packet reads at 1 s; :155 drains in 200 ms; controller faults STATE older than 350 ms. Odometry separately rejects gaps over 2 s.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- REQ-T07b-2 grants fleet_network.cpp only truthful bit5 HELLO advertisement and capability-approved legacy transport keepalive consumption, independent of motor/config/sensor state. Preserve initial welcome and old peers, short motion bounds and existing T07a timers; native actual-source tests belong to test_host_heartbeat_native.py. No other firmware refactor. Implement only after T21d maintenance resolves the shared heartbeat provider.
- REQ-T07b-3 requires independently accepted T05a ACK-timeout separation before this card starts behavior work.
- Add fragmented slow-packet, active-IMU/stale-STATE, silent-peer, and stalled-writer integration tests.
- Assert stale STATE prevents new remote drive while a healthy transport remains available.
- Use the estimator gap contract rather than editing estimation from this lane.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T07b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- **REQ-T07b-1 — generous default deadline characterization** | target: contracts owner through integrator amendment | exact provider path: `host/tests/foundation/test_host_transport_extraction.py`, only `test_fake_connection_identity_sequence_and_teardown_order` deadline expectations.
  - Reason: this behavior card must tolerate several-second congestion by default. Its current shared characterization pins initial HELLO2s and drain200ms (`reads == [2.0,1.0,1.0]`, `deadlines == [.2,.2,.3]`). Keeping200ms solely to pass that fixture would retain the issue. No fixture or production edit has been made.
  - Proposed compatibility: optional public production `HOST_DEADLINES_VERSION` in network-owned `rrv2.transport.server`; absent/0 selects the exact current assertions,1 selects `[5.0,1.0,1.0]` and `[5.0,5.0,.3]`, any other value fails. Retain every existing writer trace, identity/replay, pending sequence, controller cancellation, STOP ordering, status and disconnect assertion. Provider must pass old main independently before T07b declares version1.
  - Consumer policy after approval: initial HELLO5s, complete valid peer activity10s default, bounded write operation5s default. One-second policy ticks preserve negotiation's independent total budget and keep a pending fragmented read intact. Document a host `drain()` deadline as a bounded host write operation, not proof of physical send progress or peer death. Existing validated per-robot network settings may tighten these distinct budgets; never extend the350ms remote lease/STATE gate or500ms native observation age. Bound concurrent outstanding writes and preserve captured identity/assigned receipts; transport failure closes only its captured writer.
  - Acceptance: actual fragmented packet remains pending through a3s delay; default writer drain survives3s but times out at its5s bound; another robot keeps reading/writing; valid IMU never refreshes STATE or motion authority. The compatibility fixture passes both declared versions and rejects unknown markers. Dependency: blocks changed production default deadlines/full gate until provider merge SHA is recorded. Resolution: **pending**.

- **REQ-T07b-2 — safe periodic host liveness, negotiated and legacy interoperability** | target: contracts owner plus integrator's exact native-network consumer grant; no private wire workaround | proposed exact shared paths: `contracts/interfaces/transport.md`, `contracts/protocol/fleet-v2.md`, `host/rrv2/protocol/contracts.py`, `host/rrv2/protocol/session.py`, `host/rrv2/protocol/negotiation.py`, `include/protocol/contracts.h`, `include/protocol/policy_options.h`, `include/protocol/session.h`, `include/protocol/device_policy.h`, `src/app/runtime.cpp`; tests `host/tests/contracts/test_transport_heartbeat.py` and `host/tests/fixtures/wire/transport_heartbeat.cpp`. Proposed exact T07b native grant (not yet owned): `src/network/fleet_network.cpp`, solely advertisement/legacy keepalive admission and no-control handling, plus a new `host/tests/network/test_host_heartbeat_native.py` actual-source fake. Integrator/provider should narrow the amendment to the approved design before implementation.
  - Existing behavior, verified from source: host idle controller sends no periodic frame. Native T07a `lastPeerAt` advances only on a complete authenticated current-identity newly sequenced frame, and closes after10s; TCP keepalive does not advance it. Legacy WELCOME falls through `legacyReceive` to `applyStop`. Active v2 WELCOME routes to the control feature; unsupported requests, including host-to-native HEALTH/ACK/LOG used as a fake heartbeat, cause `NegotiatedState::reject` to emit STOP+ACK. None is an existing harmless heartbeat. Do not send one speculatively.
  - Proposed existing-layout mechanism for provider approval: reserve negotiated feature bit9 for **transport-only keepalive**, and a distinct legacy HELLO capability bit5 for the same implementation. Use canonical existing COMMAND/WELCOME framing (zero ancillary/authority/config/state fields, zero lease) only after the matching capability is established and normal welcome/negotiation has completed. First legacy WELCOME and peers lacking the capability retain exact old behavior; no unknown opcode or version is probed. Explicit old-host/new-native case: an old host cannot originate the capability-aware heartbeat, so the existing native10s idle expiry/reconnect can still occur. Compatibility must test and document that limit; it must not claim sustained idle interoperability or silently disable the native peer deadline. A provider may choose another reviewed mechanism, but must update this resolution before the consumer is implemented.
  - Proposed narrow policy operation: `heartbeat(context: ProtocolContext, command_seq: U32) -> Result[Frame]`, returning UNSUPPORTED when the current peer/mode lacks the capability and NOT_READY before activation. Transport reserves the actual sequence through its normal serialized path, seals with existing credentials, and schedules at most one bounded keepalive exchange at a time (proposed1s cadence, no catch-up/backlog). Shared policy validates/consumes its bounded correlated ACK without routing it through legacy welcome/config/controller effects. Native policy consumes the admitted keepalive and produces a correlated ACK without invoking control/sensor/config callbacks or changing a lease, authority epoch, stop/readiness or acquisition state. Policy context and ACK are connection/generation fenced. Negotiated transport feature advertisement belongs to the provider/composition owner, independent of control's mask3/mask15 feature declaration.
  - Mandatory tests: real native/host policy exchange remains connected for multiple10s silence windows while idle and receiving telemetry; both legacy capability-off and negotiated feature-off send no heartbeat and retain old bytes/behavior; optional/required feature selection is exact. Heartbeats and their ACKs neither STOP nor renew/acquire authority, change motor output/demand, refresh STATE/acquisition time, or grant readiness. Exercise an already-held authority, config-only peer, malformed/replayed/wrong-identity keepalive, lost/late ACK, partial writer and reused-ID replacement; bounded single exchange and no late callback to a successor. No unsupported/control STOP heartbeat is acceptable. Dependency: required before claiming interoperable idle host/native liveness; no production heartbeat implementation exists on this branch. Resolution: **pending**.

- **REQ-T07b-3 — control ACK timeout is not peer death** | target: current control owner T05a through integrator amendment | exact consumer path: `host/rrv2/control/mission.py`, `_controller` pending-ACK timeout branch and its bounded fault handling only; existing owner test path `host/tests/control/test_authority.py`; shared semantic clarification `contracts/interfaces/control.md` / `contracts/interfaces/transport.md` if needed.
  - Reason: `_controller` currently treats pending age>1.5s as a fault, awaits `halt`, calls `s.close()` and returns. Thus a3s write/ACK delay still kills a healthy link even if transport allows5s and IMU/STATE traffic proves connectivity. Changing pending timestamps or fabricating STATE freshness from this lane would hide the problem.
  - Proposed owner behavior: keep the short motion/observation/authority checks; a missed operation/ACK deadline pauses/faults remote motion once and prevents new drive. Best-effort STOP remains available, but must not repeat every50ms, create an unbounded pending backlog, renew a grant or automatically resume on a late ACK. Retain bounded correlation for delayed replies. Transport alone decides link expiry from its independent peer/write bounds; absence of one command ACK is not sufficient to close an otherwise live peer. Preserve explicit resume/acquire semantics and current-generation fencing. No private control-state mutation or hook is requested for transport.
  - Acceptance: through actual runtime with an active IMU/STATE stream, delay an admitted write/ACK3s: motion still expires/pauses within existing short limits, no new drive is sent, bounded STOP attempts occur, and the same connection survives until independent transport failure. Late ACK clears only its own operation and cannot resume motion or affect a replacement. A genuinely silent/stalled peer still closes by the bounded transport policy. Dependency: blocks complete default congestion resilience; transport changes alone cannot satisfy it. Resolution: **pending**.

Q011 is optional and deferred: current shared contract plus `host/tests/contracts/test_authority_provider.py::test_cancel_during_async_policy_seal_has_no_late_receipt_or_write` explicitly preserve omitted-callback cancellation. No rollback/reuse of sequences or private protocol mutation will be introduced. Required assigned-receipt behavior remains unchanged.

## Handoff Notes

- Done: Read AGENTS/ROADMAP/card, current contracts/decisions/integration/source map, T07a/T21d acceptance, actual host/native transport, control, estimation and shared assertions. Identified three concrete cross-owner blockers above. No production/test implementation was started and no outside-owned path was changed. The initial idea to retain200ms by default was rejected during investigation because it would not meet the requested default resilience; no such workaround was implemented.
- Next: Integrator routes exact amendments to existing owners, without new cards. Resolve heartbeat/legacy semantics and control ACK behavior with independently passing providers; record main SHAs here, then resume this same task. Implement bounded owner-local freshness snapshots, complete-frame liveness, generous independent write limits, periodic approved keepalive and actual runtime/fault tests. Then run full host/all12/coordination/ownership before review.
- Gotchas: Legacy and current v2 WELCOME/unsupported HEALTH are not safe heartbeats. No transport activity may refresh STATE, estimator time, authority or motion. Existing estimator rejects encoder intervals>2s; use that owner contract and preserve its assertions rather than integrating a large jump or editing estimation. Shared deadlines/receipt tests cannot be weakened silently. T05a is an active separate owner; this branch does not edit its source/card. No hardware/private files or physical validation.
- Checks: Fresh isolated `uv venv --python 3.12 host/.venv` created with Python3.12.13. Installed current declared requirements using `uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt` (28 packages). Full host tests, firmware builds and coordination tests have **not** been run on this request-only branch and are not claimed passed. `scripts/agent/check-ownership.sh T07b`: **PASS**,2 owned paths; `git diff --check`: **PASS** before handoff commit.
- Branch state: `task/T07b`, existing `/Users/gbernal/dev/RRV2-T07b`; base main `ccde4059e900304085a59d1202a99e33b97b6f71`, startup `8db7ecddafe837ef4724e50eff797a37b716d35c`. No implementation commit. This request/handoff commit is the final intended change; clean tree after commit, no untracked intended output or running task-owned processes. **BLOCKED / QUIESCENT** pending REQ-T07b-1/2/3 provider amendments and explicit integrator resume.

## Provider resolution (integrator)

- Accepted main merge `ef55489b4c1b3e677031f4752ea5b5318df9b4ff`: REQ-T07b-1/-2 shared deadline/heartbeat provider is resolved. Native legacy consumer and host scheduler are still this card's implementation; remain blocked on REQ-T07b-3 until T05a independently lands. No independent implementation or physical validation is waived.

- Accepted main merge `62da0a362c659894ece1cb040adff2671308f698`: REQ-T07b-3 resolved by independently accepted T05a. All three requests now resolved; resume existing branch after rebase. Network still owns actual long-delay transport integration; no acceptance waived. Current typed estimator gap contract is500ms (T12b), not the historical legacy2s baseline.
