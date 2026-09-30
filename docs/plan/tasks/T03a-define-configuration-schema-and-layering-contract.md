# T03a – Define configuration schema and layering contract

Status: blocked | Lane: foundation | Branch: task/T03a
Depends on: T02f
Original task: 3

Owns (may edit):
- `contracts/config/**`
- `contracts/interfaces/config.md`
- `configs/hardware/**`
- `configs/robots/examples/**`
- `configs/experiments/examples/**`
- `host/rrv2/config/schema.py`
- `host/requirements-fleet.txt`
- `host/tests/contracts/test_config_schema.py`
- `host/tests/fixtures/config/**`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T03a-define-configuration-schema-and-layering-contract.md`
- `docs/plan/decisions/T03a/DECISIONS.md`

Reads (context only):
- `host/fleet_navigation.py:17`
- `configs/fleet.example.json`
- `include/boards/plus.h`
- `include/boards/cam.h`
- `host/fleet_map.py:35`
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
- Anything not explicitly listed in Owns, including parents' `__init__.py` files outside the owned subtree.

Goal: Define versioned JSON schemas for hardware defaults, robot calibration, experiment overrides, and resolved configuration. Specify units, sensor transforms, calibration revisions, validation limits, secrets separation, and hash canonicalization; do not activate runtime loading.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Current profiles are flat JSON and validate geometry/signs, but MapConfig and SENSOR_MOUNT_DEG are independent defaults. Robot 4 has A at 35 degrees right and B at 35 degrees left, unlike the mapper defaults.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add positive/negative schema tests for missing fields, unknown keys, non-finite values, transforms, signs, and incompatible versions.
- Define precedence hardware -> robot -> experiment and explicit array/override semantics with no arbitrary pin overrides.
- Include fleet capacity, transport deadlines, stream rates, camera budgets, footprint, and per-sensor calibration; distinguish transport liveness from motion safety limits.
- Add redacted examples and specify atomic stopped-only activation; existing loading behavior stays unchanged.
- Pin jsonschema==4.26.0 in host/requirements-fleet.txt for offline Draft 2020-12 validation and schema meta-validation only; no unrelated dependency changes (REQ-T03a-1).
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T03a` succeeds; handoff and task-scoped decision notes are committed.

Tags: protocol-change contract-only

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T03a-1 | target owner: integrator (serial foundation dependency amendment) | exact path: `host/requirements-fleet.txt` | proposed interface: declare `jsonschema==4.26.0` for the standalone Draft 2020-12 configuration validator using an offline `referencing.Registry`; grant T03a narrow ownership of that file | reason: a maintained validator avoids a bespoke partial schema evaluator and verifies the published schemas independently; no runtime loading activation | acceptance: isolated environment installs declared requirements, all four schemas pass `Draft202012Validator.check_schema`, local reference validation and rejection tests pass without network resolution, full regression/build/ownership gates pass | dependency impact: no graph change; this dependency is needed for T03a validation and later T03b loading | resolution commit: pending.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Read assignment/context/contracts; drafted strict shared definitions and four schema entry points. No validator, loader, canonicalizer, examples, or tests implemented yet. Raised REQ-T03a-1 at integrator direction.
- Next: Integrator resolves dependency/ownership amendment on main; rebase and record its SHA, then implement maintained-validator checks, documented deterministic Python canonical JSON/hash contract with golden bytes, synthetic examples and acceptance tests.
- Gotchas: Schema draft is not validated or final. No runtime behavior changes. Hardware variants are distinct from robot labels; CAM transforms must be explicit. No physical measurements are claimed.
- Branch state: Base main `ead0863d42a0ccf8a22f1987a505b28742bd2fb5`; last implementation commit is this request/draft commit (record its SHA from Git after commit). Draft schema files and card are all intended changes. Isolated Python 3.12 environment created with `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv`; declared host/fleet requirements installed successfully. No tests/builds run yet. Outstanding request REQ-T03a-1. Author quiescent pending main amendment; no other dirty/untracked intended files.
