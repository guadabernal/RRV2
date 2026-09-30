# T03a – Define configuration schema and layering contract

Status: done | Lane: foundation | Branch: task/T03a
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

- REQ-T03a-1 | target owner: integrator (serial foundation dependency amendment) | exact path: `host/requirements-fleet.txt` | proposed interface: declare `jsonschema==4.26.0` for the standalone Draft 2020-12 configuration validator using an offline `referencing.Registry`; grant T03a narrow ownership of that file | reason: a maintained validator avoids a bespoke partial schema evaluator and verifies the published schemas independently; no runtime loading activation | acceptance: isolated environment installs declared requirements, all four schemas pass `Draft202012Validator.check_schema`, local reference validation and rejection tests pass without network resolution, full regression/build/ownership gates pass | dependency impact: no graph change; this dependency is needed for T03a validation and later T03b loading | resolution commit: `be0b83a4fed6caa4de64ba55fcee1f603eb098d8` (resolved; narrow ownership/dependency amendment landed on main).
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Four closed Draft 2020-12 document schemas and shared definitions; standalone offline validator and RRV2-PYJSON-1/SHA-256 helpers; hardware → robot → experiment semantics, atomic radio replacement, explicit wire identity/name, transforms/revisions/roles, compiled capability/memory limits, legacy migration disposition and stopped-only activation/persistence/ACK/rollback specification. All four production variants have synthetic unvalidated source/resolved examples; CAM geometry is explicit, never inherited from Plus. Golden canonical bytes/digest and 95 new contract tests are committed. SOURCE-MAP and task decision inbox updated. No runtime loader, resolver, device activation, protocol bytes or legacy algorithms changed.
- Next: Integrator independently reviews acceptance, rebases onto synchronized main, runs the exact full host/build/coordination/ownership gates and merges if accepted. T03b later implements strict lexical parsing (including duplicate-key rejection), source-reference verification, resolution and migration; T04a/T04b own exchange/persistence. Do not start any next card from this worktree.
- Gotchas: Examples are non-operational and every physical/calibration/radio/thermal/memory evidence marker remains unvalidated. Schema validity is not arming authorization or measured safety. The validator receives already parsed detached objects and cannot detect duplicate lexical keys; future parser obligation is explicit. RRV2-PYJSON-1 is Python-specific, not JCS: receivers hash exact transmitted bytes without reserialization. Radio overrides replace the whole object so static/BSSID settings can be cleared. Identity follows the existing wire codec's minimum-12/max-16 lowercase hex spelling. Legacy camera_url migration must preserve through a supported discovery adapter or reject explicitly. No outstanding requests: REQ-T03a-1 resolved on main at `be0b83a4fed6caa4de64ba55fcee1f603eb098d8`.
- Branch state: `task/T03a` at `/Users/gbernal/dev/RRV2-T03a`; originally based on main `ead0863d42a0ccf8a22f1987a505b28742bd2fb5`, rebased by integrator while quiescent onto main `9babbea9636524f33e19026468996cc9e37bffd2`. Last implementation commit: `e3dec24081c53fcbbfe9a4c1817103acb502e778`; this subsequent handoff commit records review status and checks. All intended owned changes committed; no dirty/untracked intended files remain after this handoff. Ignored isolated environment/build outputs only. Author will explicitly quiesce for integration after the final ownership/clean-tree check.

### Validation evidence

- `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv` created isolated CPython 3.12.13 environment; `/Users/gbernal/.local/bin/uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt` passed, including approved `jsonschema==4.26.0`. No other worktree environment used.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/contracts/test_config_schema.py`: **95 passed**. Final full regression includes the subsequent behavioral legacy-loader test refinement.
- Exact full command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: final **283 passed, 16 warnings in 83.78 seconds**. Earlier intermediate full run: 273 passed, 16 warnings; final run includes ten additional identity-boundary cases. No skipped checks or socket/environment failures.
- Confirmed `test ! -e include/robot_local.h` before builds. Used only `RRV2_OTA_PASSWORD=rrv2-build-check-only` and AGENTS.md dummy `PLATFORMIO_BUILD_FLAGS` (SSID rrv2-build-check, all-zero fleet token, dummy OTA password). Sequential `pio run -e <environment>` passed for **rrv2, rrv2_wt901, rrv2_cam, rrv2_cam_nocam, rrv2_ota, rrv2_wt901_ota, rrv2_cam_ota, rrv2_cam_nocam_ota, bringup, conntest, tofinit, camtest**. Build logs `/tmp/T03a-pio-<environment>.log` contain only these non-operational settings. No upload/hardware operation.
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **23 passed**.
- `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py`: **PASS**, 61 cards/DAG/metadata/ownership, while card and local ledger were in-progress. Integrator reruns on synchronized tree after review status transfer.
- `scripts/agent/check-ownership.sh T03a`: **PASS**, 30 changed paths within authoritative main Owns; rerun after this handoff commit. `git diff --check`: **PASS**.

## Integrator acceptance

- Accepted source commit: `9930bfe0b874df379598628d3594448065fa1a09`; tested against main `bbd95b7d30234c1a78e8a054e37e677b3f4cc2f8`; merge `49cfb066958ad52c736f214d52dfee9d325c32db`.
- Author quiesced; integrator reviewed scope/acceptance and rebased before independent testing. Full host suite and all twelve firmware environments passed (commands in AGENTS.md); ownership check passed and worktree was clean.
- Integration gate detail: `docs/plan/integration/T03a.json`. Physical outcomes remain pending where tagged human-in-loop.
- Next: task complete; successor eligibility is recorded in ROADMAP.

- Independent acceptance review: checked closed schemas, local-only references, canonical identity compatibility, bounded finite values, calibrated inventory/transforms, policy and memory relationships, precedence/radio clearing, canonical golden bytes, and legacy-loader independence. Full host suite: **283 passed, 16 warnings**; all twelve builds and ownership passed after rebase. No correction cycle required.
