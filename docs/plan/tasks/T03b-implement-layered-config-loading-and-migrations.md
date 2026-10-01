# T03b – Implement layered config loading and migrations

Status: ready | Lane: contracts | Branch: task/T03b
Depends on: T02g
Original task: 3

Owns (may edit):
- `host/rrv2/config/**`
- `configs/hardware/**`
- `configs/robots/examples/**`
- `configs/experiments/examples/**`
- `host/tests/contracts/test_config_loader.py`
- `docs/plan/tasks/T03b-implement-layered-config-loading-and-migrations.md`
- `docs/plan/decisions/T03b/DECISIONS.md`

Reads (context only):
- `contracts/config/`
- `contracts/interfaces/config.md`
- `host/rrv2/config/`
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
- Anything not explicitly listed in Owns, including parents' `__init__.py` files outside the owned subtree.

Goal: Implement the agreed precedence, validation, canonical hash, and legacy fleet JSON migration. Return immutable resolved configuration with subsystem calibration status.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original load_profiles at fleet_server.py:33 only accepts a robots object; Profile at fleet_navigation.py:17 mixes geometry, control, sensor selection, and display fields.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add tests for precedence, no mutation of source layers, deterministic hashes, rejected invalid overrides, and legacy migration.
- Fail closed for incompatible hardware/calibration while permitting read-only telemetry.
- Expose the resolved snapshot through the agreed interface without changing network or mapping files.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T03b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T03b-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T03b` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
