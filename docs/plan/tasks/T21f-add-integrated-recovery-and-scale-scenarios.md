# T21f – Add integrated recovery and scale scenarios

Status: deferred | Lane: validation | Branch: task/T21f
Depends on: T21e, T10a, T18e, T15c, T17c, T20c, T21d
Original task: 21

Owns (may edit):
- `host/rrv2/simulation/**`
- `host/tests/system/**`
- `scripts/validation/**`
- `docs/validation/system/**`
- `docs/plan/tasks/T21f-add-integrated-recovery-and-scale-scenarios.md`
- `docs/plan/decisions/T21f/DECISIONS.md`

Reads (context only):
- `contracts/interfaces/`
- `host/rrv2/simulation/`
- `docs/plan/ROADMAP.md`
- `docs/plan/tasks/`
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

Goal: Exercise integrated public services under congestion, worker faults, teleop takeover, reconnect, map replay, and camera interruptions. Benchmark 4/8/16 simulated robots and multiple viewers with bounded resource assertions.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Current max_robots is limited to four and GUI columns are fixed at four. Raising a limit alone does not demonstrate scalability.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add scenarios for 100 ms-3 s delays, brief outages, slow storage/mapper, and one stalled robot while others continue.
- Verify lease stops, stale-session fencing, deterministic map replay, subscription survival, and camera recovery.
- Record CPU/memory/queue-age distributions and honest failures; request production fixes from owners instead of editing them.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T21f` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T21f-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T21f` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.

## User-directed deferral — teleop stopping point

Deferred by the user until a later run. Do not start or resume this card during the T11c → T18a → T18b delivery. Dependencies, acceptance and requests remain unchanged; this is not a completion or technical failure.
