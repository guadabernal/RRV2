# T02g – Seal Phase 0 boundaries and verify compatibility

Status: ready | Lane: foundation | Branch: task/T02g
Depends on: T02m
Original task: 2

Owns (may edit):
- `src/main.cpp`
- `src/app/**`
- `host/rrv2/runtime/**`
- `host/rrv2/__init__.py`
- `host/rrv2/protocol/map_query.py`
- `host/rrv2/api/client.py`
- `host/rrv2/mapping/query.py`
- `contracts/interfaces/mapping.md`
- `contracts/interfaces/gate-adapters.md`
- `platformio.ini`
- `host/tests/foundation/**`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/PHASE0-REPORT.md`
- `docs/plan/tasks/T02g-seal-phase-0-boundaries-and-verify-compatibility.md`
- `docs/plan/decisions/T02g/DECISIONS.md`

Reads (context only):
- `docs/plan/SOURCE-MAP.md`
- `contracts/interfaces/`
- `docs/plan/ROADMAP.md`
- `platformio.ini`
- `host/tests/test_fleet.py`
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

Goal: Close the final instance-bound map-query port gap with an inert, bounded adapter, then verify that composition and compatibility shims route through the frozen service interfaces and that every future lane can implement its card without editing another lane. Hand ownership of shared contracts and composition to the contracts lane after this gate lands.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Moving files alone does not isolate failures. Later worker and policy changes must be possible through interfaces without concurrent edits to main.cpp, fleet_server.py, or shared tests.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Verify T02h/T02i/T02j/T02k/T02l/T02m concrete gate adapters against contracts/interfaces/gate-adapters.md with reachable fake-factory/policy tests; do not reimplement their scaffolding or waive missing hooks.
- Add architecture/import tests for forbidden reverse imports, clear module ownership, and compatible legacy entry points.
- REQ-T02g-2: Define immutable bounded Readiness/Query/Occupancy/TileRequest/Tile and frozen MapQueryPort in the exact protocol-owned map_query.py path. Follow mapping.md limits and typed Result errors; reject malformed inputs/results without exposing mutable map state. RuntimePorts supplies readiness(robot_key), occupancy(robot_key,Query), tile(robot_key,TileRequest) through a once-per-FleetServer mapping-owned factory with narrow current mapping inputs, never Session/socket/global singleton. Defaults return unsupported with no new workers, grids, rendering or legacy payload changes.
- Prove real optional navigation/API factories receive the correct query port: two FleetServer instances using the same robot ID cannot cross-read; absent/replaced/reset-generation results are rejected before publication, including reset while the map is absent. Test immutable/bounded query values, malformed/failing callbacks and default unsupported behavior. Freeze exact owner-local factory/callback signatures in the granted contract documents; T15c supplies later behavior without API/runtime edits. Keep total new production adapter surface below the existing split trigger.
- Run all 66 baseline cases plus added tests and every listed firmware build; record exact commands/results.
- Verify every interface in BOUNDARIES.md has a documented owner, stable callback/module path, bounded data contract, and compatibility adapter.
- Audit every downstream Owns/Reads path against SOURCE-MAP.md. Any needed card amendment goes through the integrator before marking this gate done.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T02g` succeeds; handoff and task-scoped decision notes are committed.

Tags: extraction no-behavior-change gate

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- Integrator allocation from quiescent audit24b05ec: REQ-T02g-2 exact port paths/acceptance added above; REQ-T02g-3 sensor publication/dependency correction is applied to inactive T11b/T13a cards. Worker must record the amendment SHA after rebase and prove both resolutions before review. No feature activation is authorized.

- None at setup. Format new requests as `REQ-T02g-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T02g` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
