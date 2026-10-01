# T21e – Build reusable network fault simulator

Status: ready | Lane: validation | Branch: task/T21e
Depends on: T02g, T21b
Original task: 21

Owns (may edit):
- `host/rrv2/simulation/**`
- `host/tests/system/test_fault_harness.py`
- `scripts/validation/**`
- `docs/validation/system/**`
- `docs/plan/tasks/T21e-build-reusable-network-fault-simulator.md`
- `docs/plan/decisions/T21e/DECISIONS.md`

Reads (context only):
- `host/fleet_sim.py`
- `host/rrv2/simulation/`
- `contracts/protocol/`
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

Goal: Add deterministic fault injection for delay, loss, bandwidth limits, half-open links, stale ACKs, and reconnect storms. Preserve the baseline simulator and expose faults through public interfaces.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- The 66-test baseline covers several disconnect/lease cases but does not establish tolerance to conference congestion, slow storage, or camera faults.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Self-test the harness with fixed seeds and fake time where possible; assert injected delay/loss matches configuration.
- Support negotiated and legacy simulated devices without importing production private internals.
- Do not install system traffic shaping or alter the host network; use an application proxy/simulator.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T21e` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T21e-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T21e` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
