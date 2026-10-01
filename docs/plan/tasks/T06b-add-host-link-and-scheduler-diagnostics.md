# T06b – Add host link and scheduler diagnostics

Status: ready | Lane: network | Branch: task/T06b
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

- Integrator assigns network-owned portion of REQ-T21b-1 (request983ca9f): exact native paths above and existing transport owner implement inert generic selection. T21b owns policy/options/runtime consumer; this card compiles and merges independently against existing main SessionPolicy.

- None at setup. Format new requests as `REQ-T06b-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T06b` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
