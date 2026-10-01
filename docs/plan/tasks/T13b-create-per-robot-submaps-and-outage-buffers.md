# T13b – Create per-robot submaps and outage buffers

Status: ready | Lane: mapping | Branch: task/T13b
Depends on: T13a
Original task: 13

Owns (may edit):
- `host/rrv2/mapping/**`
- `src/estimation/**`
- `include/estimation/**`
- `host/tests/mapping/test_submaps.py`
- `docs/plan/tasks/T13b-create-per-robot-submaps-and-outage-buffers.md`
- `docs/plan/decisions/T13b/DECISIONS.md`

Reads (context only):
- `contracts/interfaces/`
- `host/rrv2/mapping/`
- `src/estimation/`
- `host/rrv2/storage/`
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

Goal: Replace the fixed world array with bounded submaps and observation identities. Add bounded outage buffering at the estimator boundary and explicit gap records when retention is exceeded.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original LiveMap has a fixed extent, 600 poses and 8000 path points; map continuity is tied to a live Session. There is no durable per-robot submap identity.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Complete Q015 owner isolation: bounded typed/legacy mapping ingestion preserves original identity/time/config/reset fences and immediate safety/state observations while stalled mapping processing cannot block ACK/control or another robot ingress. Test the actual runtime binding and bounded queue/worker shutdown; cooperative scheduling of an arbitrary synchronous heavy callback alone is not isolation. Request exact runtime/shared provider changes through contracts rather than editing outside Owns.
- Test travel beyond 6 m, submap rollover, buffer exhaustion, fresh-data priority, and ordered replay after reconnect.
- Every submap records robot/boot identity, config revision, frame, resolution, and sequence interval.
- Do not promise unbounded offline recording or alter the transport queues.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T13b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T13b-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T13b` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
