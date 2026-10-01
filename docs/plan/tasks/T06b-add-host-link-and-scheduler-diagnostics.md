# T06b – Add host link and scheduler diagnostics

Status: in-progress | Lane: network | Branch: task/T06b
Depends on: T06a
Original task: 6

Owns (may edit):
- `host/rrv2/transport/**`
- `host/rrv2/registry/**`
- `include/network/fleet_network.h`
- `src/network/fleet_network.cpp`
- `host/tests/network/test_host_diagnostics.py`
- `docs/network/**`
- `docs/plan/tasks/T06b-add-host-link-and-scheduler-diagnostics.md`
- `docs/plan/decisions/T06b/DECISIONS.md`

Reads (context only):
- `host/rrv2/transport/`
- `host/rrv2/registry/`
- `contracts/interfaces/`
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

Goal: Measure per-session packet gaps, ACK latency, byte rates, queue age, and event-loop delay through the diagnostic contract. Correlate simultaneous failures without asserting a hardware root cause.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original server counts packets and sequence gaps but Recorder flush and mapping run on the event loop. STATUS.md records coincident robot drops and host Ethernet address loss.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Provide REQ-T21b-1 generic policy-selection seams using current main types only: optional keyword-only ConnectionServer policy_factory(None preserves dynamically resolved legacy factory), plus six-argument fleetBegin configurePolicy(SessionPolicy&) callback after feature binding and before any startup; old overloads use nullptr, false disables startup. Test independent host factories, native callback/rejection and unchanged defaults. This seam must pass independently before T21b consumes it; no T21b-only method calls or negotiated behavior in this card.
- Add deterministic clock-based tests for gap/latency counters, reconnect epochs, and metric reset behavior.
- Test a stalled peer does not suppress other robots diagnostics.
- Provide a read-only host-interface diagnostic procedure without router reconfiguration.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T06b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T06b-1 | target owner: contracts, via integrator-coordinated existing owner amendment | exact path: `contracts/interfaces/diagnostics.md` | reason: the frozen shared `Event` requires `Identity|BootIdentity`, nonzero robot boot ID and DeviceUs; legacy transport exposes only `LegacyIdentity`, while packet gaps/ACK latency/byte rates/queue age/event-loop delay have no IDs in the frozen 1–17 device metrics. Host diagnostics cannot fabricate device boot/time or silently redefine shared Event/Metric. | proposed interface: add a host-local subsection authorizing separately named immutable `HostEpoch(identity:LegacyIdentity|Identity,generation:U64)` and `HostEvent`/`HostHealth` in `rrv2.transport.diagnostics`; use host `MonoNs` timestamps, explicit monotonically allocated connection generation, and separate measurement-reset epoch. HostHealth contains bounded numeric packet/gap counts, rx/tx bytes and rates, correlated ACK latency/count/unknown-or-lost correlation, pending queue bytes/age/high water, last/max event-loop delay, connected state and reset/start timestamps. HostEvent retains original HostEpoch, increasing connection-scoped event ID, host timestamp, numeric category/reason/source and bounded host-only metric fields; no arbitrary strings, credential/raw-packet data or invented device boot identity. `create_diagnostics(limits)` starts no task/socket; owner lifecycle explicitly starts/stops a loop probe. Permit explicit `host_snapshot(epoch)` / `host_replay(epoch,after_id,limit)` operations with bounded retention/loss, leaving existing shared device Event/Metric/wire serialization unchanged and device-ring delivery with T09a/T21b. A reset clears measurement counters/correlation and advances measurement epoch without erasing old event identity; reconnect allocates a new host connection generation even if wire session repeats. | acceptance: deterministic fake-clock proof of host vs device time, unknown legacy boot, reset/reconnect fencing, bounded loss/retention, stalled writer isolation and complete unchanged policy suite. | dependency impact: no new card/dependency; clarification blocks T06b implementation until main resolution. | resolution: c61cfa44bbbc30faf0f6de800c99ed9439949797 (accepted T04a host-local diagnostics contract).
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Read current transport/registry, runtime measurement call sites and diagnostics/transport/shared types contracts. Transport owns all required observation sites; no app or shared-test edit appears necessary. Identified host-record/time-domain contract gap before implementation.
- Next: Integrator routes REQ-T06b-1 to existing contracts owner, lands clarification, then resumes this same card for bounded host diagnostics and actual-transport tests.
- Gotchas: Shared protocol Event cannot represent legacy boot-unknown host measurements; never fabricate robot boot IDs, mix host monotonic ns with device us, or relabel retained historical epochs. Existing network policies and timeouts remain unchanged. Firmware ring export remains T09a.
- Branch state: `task/T06b` at `/Users/gbernal/dev/RRV2-T06b`, base main `b894515893133e1350ec36b8b64446e540e77116`. Request-only commit; no production implementation, test run or intended untracked file. REQ-T06b-1 pending. Author explicitly QUIESCENT for contract resolution.

Integrator resume annotation: requests resolved on main as specified above; branch rebased onto3618ef8. Original request-only handoff above is historical. Next: implement the existing acceptance criteria within the authoritative main Owns list, then replace handoff with exact implementation/check state. No new card or ownership widening authorized.
