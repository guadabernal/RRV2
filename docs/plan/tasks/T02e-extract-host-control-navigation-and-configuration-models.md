# T02e – Extract host control navigation and configuration models

Status: ready | Lane: foundation | Branch: task/T02e
Depends on: T02d
Original task: 2

Owns (may edit):
- `host/fleet_server.py`
- `host/fleet_navigation.py`
- `host/fleet_explore.py`
- `host/rrv2/control/**`
- `host/rrv2/navigation/**`
- `host/rrv2/config/**`
- `host/rrv2/estimation/**`
- `host/tests/foundation/test_host_control_extraction.py`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02e-extract-host-control-navigation-and-configuration-models.md`
- `docs/plan/decisions/T02e/DECISIONS.md`

Reads (context only):
- `host/fleet_server.py:373`
- `host/fleet_server.py:399`
- `host/fleet_server.py:511`
- `host/fleet_navigation.py`
- `host/fleet_explore.py`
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

Goal: Separate profile models, odometry, mission control, exploration, and waypoint guidance into their target modules. Preserve current control policies and expose legacy imports as shims.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- fleet_server.py:399 reuses cfg across robots in a group; :478 resets odometry without a motion gate; :487 disables sensors on halt. These are known behavior issues for T05b, not extraction fixes.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add characterization coverage around legacy imports, group configuration, and stop/reset policy so later intentional changes are explicit.
- Retain current command generation, odometry errors, and automatic explore resume.
- Keep config models in config, odometry in estimation, and planning/guidance in navigation; update SOURCE-MAP.md.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T02e` succeeds; handoff and task-scoped decision notes are committed.

Tags: extraction no-behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T02e-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T02e` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
