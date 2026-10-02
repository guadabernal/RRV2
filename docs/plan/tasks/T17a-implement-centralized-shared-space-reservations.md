# T17a – Implement centralized shared-space reservations

Status: deferred | Lane: navigation | Branch: task/T17a
Depends on: T16c, T21b
Original task: 17

Owns (may edit):
- `host/rrv2/navigation/**`
- `host/tests/navigation/test_reservations.py`
- `docs/navigation/**`
- `docs/plan/tasks/T17a-implement-centralized-shared-space-reservations.md`
- `docs/plan/decisions/T17a/DECISIONS.md`

Reads (context only):
- `contracts/interfaces/`
- `host/rrv2/navigation/`
- `host/rrv2/registry/`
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

Goal: Implement time-bounded grants for narrow corridors/critical zones behind the coordinator interface. Inflate dynamic robot occupancy for uncertainty and retain disconnected robots conservatively.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- There is currently no collision coordinator or shared world pose. Removing an offline robot from the map would incorrectly free occupied space.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test crossing paths, single-width corridor, stale pose, grant expiry, and invalid authority generation.
- Assert conflicting grants never coexist and disconnected robots remain conservatively represented.
- Local collision avoidance remains mandatory even with a valid reservation.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T17a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T17a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T17a` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.

## Integrator follow-up Q012

Read docs/navigation/goal-readiness.md and QUESTIONS Q012. T16a readiness requires actual bounded acquisition-age evidence and named transform availability before production activation. Existing runtime has no timing provider; fake test conversion is not production proof. Consume an approved boot/generation-fenced public provider or request its exact binding through contracts when needed. Preserve original Stamp fields and unknowns; this does not add a new card or authorize outside edits.

## User-directed deferral — teleop stopping point

Deferred by the user until a later run. Do not start or resume this card during the T11c → T18a → T18b delivery. Dependencies, acceptance and requests remain unchanged; this is not a completion or technical failure.
