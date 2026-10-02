# T14c – Evaluate pose-graph backend and freeze adapter

Status: deferred | Lane: mapping | Branch: task/T14c
Depends on: T14b
Original task: 14

Owns (may edit):
- `docs/mapping/**`
- `host/rrv2/mapping/graph/adapter.py`
- `host/tests/mapping/test_graph_adapter.py`
- `docs/plan/tasks/T14c-evaluate-pose-graph-backend-and-freeze-adapter.md`
- `docs/plan/decisions/T14c/DECISIONS.md`

Reads (context only):
- `host/rrv2/mapping/registration/`
- `contracts/interfaces/`
- `pyproject.toml`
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

Goal: Evaluate a bounded pose-graph backend against recorded/synthetic constraints and specify a backend-neutral adapter. This is a decision/adapter session, not a new SLAM solver implementation.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Current scan matching only accumulates a correction transform and cannot redistribute drift across historical submaps. The original plan did not select a graph solver.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add a fake-backend contract test for nodes, constraints, uncertainties, gauge fixing, and rejected constraints.
- Record an evidence-based backend choice, dependency/license/resource needs, and benchmark protocol in task-scoped DECISIONS.md.
- If a new dependency/shared interface is required, block and request a contracts follow-up; T14d cannot proceed until that lands.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T14c` succeeds; handoff and task-scoped decision notes are committed.

Tags: research

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T14c-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T14c` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.

## User-directed deferral — teleop stopping point

Deferred by the user until a later run. Do not start or resume this card during the T11c → T18a → T18b delivery. Dependencies, acceptance and requests remain unchanged; this is not a completion or technical failure.
