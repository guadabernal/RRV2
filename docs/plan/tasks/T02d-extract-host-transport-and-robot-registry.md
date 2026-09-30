# T02d – Extract host transport and robot registry

Status: ready | Lane: foundation | Branch: task/T02d
Depends on: T02c
Original task: 2

Owns (may edit):
- `host/fleet_server.py`
- `host/rrv2/__init__.py`
- `host/rrv2/transport/**`
- `host/rrv2/registry/**`
- `host/tests/foundation/test_host_transport_extraction.py`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02d-extract-host-transport-and-robot-registry.md`
- `docs/plan/decisions/T02d/DECISIONS.md`

Reads (context only):
- `host/fleet_server.py:72`
- `host/fleet_server.py:128`
- `host/fleet_server.py:155`
- `host/fleet_server.py:182`
- `host/fleet_protocol.py`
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
- Anything not explicitly listed in Owns, including parents' `__init__.py` files outside the owned subtree.

Goal: Extract sessions, connections, and packet dispatch into transport and registry modules. Retain the FleetServer import/API adapter and current duplicate-session behavior.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- fleet_server.py:198 rejects active duplicate IDs; :231 uses a 1 s read timeout; :155 uses a 200 ms drain deadline. Session currently contains both transport and mission/map fields.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add characterization tests for session registration, teardown, and independent robot dispatch.
- Keep existing test_fleet.py imports and behavior intact.
- Document ownership of each extracted field and callback; do not implement new recovery policy.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T02d` succeeds; handoff and task-scoped decision notes are committed.

Tags: extraction no-behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T02d-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T02d` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
