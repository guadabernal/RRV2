# T09b – Implement host writer and subscription backpressure

Status: ready | Lane: network | Branch: task/T09b
Depends on: T09a
Original task: 9

Owns (may edit):
- `host/rrv2/transport/**`
- `host/rrv2/registry/**`
- `host/tests/network/test_backpressure.py`
- `docs/plan/tasks/T09b-implement-host-writer-and-subscription-backpressure.md`
- `docs/plan/decisions/T09b/DECISIONS.md`

Reads (context only):
- `host/rrv2/transport/`
- `contracts/interfaces/`
- `host/rrv2/storage/`
- `host/rrv2/api/`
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

Goal: Use bounded per-robot writers and consumer subscriptions with explicit overload policies. Ensure STOP bypasses ordinary pending work and slow consumers cannot starve transport.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original _send rejects at eight pending ACKs and awaits drain in the caller; any pending command suppresses further drive. Mapping and recording consumers currently share receive execution.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test slow reader, slow mapper subscription, ACK backlog, STOP priority, and independent robot throughput.
- Drop/coalesce only contract-approved data classes and expose queue age/loss counters.
- Make admission capacity configurable for 4/8/16 simulated robots while preserving the legacy default of four; add limit/rejection tests.
- Use storage/mapper interfaces; do not edit their implementations.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T09b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T09b-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T09b` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
