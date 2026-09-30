# T02e – Extract host control navigation and configuration models

Status: done | Lane: foundation | Branch: task/T02e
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

- Done: Extracted profile/config, odometry/telemetry, waypoint guidance, reactive exploration and mission policy into their owned modules. Legacy imports retain identity; Session retains its constructor/field surface over explicit ControlState and EstimationState owners. MissionControl receives narrow ControlHandles, detached/read-only inputs and named effects; a read-only live PoseReader preserves pre-await pose identity. Lifecycle, ACK and STATE control policy have explicit hooks. SOURCE-MAP and T02e-D1–D4 document placement and staged T02f composition.
- Next: Integrator review, rebase onto main, rerun acceptance/ownership/full host suite/all twelve builds, merge and mark done. Author is QUIESCENT after this committed submission; do not start T02f or edit during integration.
- Gotchas: Group explore still uses the first config; reset while moving remains permitted; halt disables sensors; CONFIG ACK automatically resumes exploration. Mapping/recording composition remains for T02f, and PoseReader must preserve old-object behavior when odometry is replaced during an await. No secrets read/copied and no hardware operated. No outstanding requests.
- Branch state: `task/T02e` at `/Users/gbernal/dev/RRV2-T02e`, base main `4fb9ce0f22384225f74d1db6c5904f8b64cdca60`. Last implementation commit `d8c191064fd8b939f92847f359e87801fb29a076`; this subsequent handoff commit records final passing checks and review status. All intended changes are owned and committed; `git status --porcelain` was empty before this handoff-only edit and is required empty after its commit. Only ignored `host/.venv` / PlatformIO outputs and external `/tmp/rrv2-T02e-build-*.log` build logs are generated. No intended dirty/untracked files remain.
- Final validation: isolated Python 3.12 venv created with `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv`, dependencies installed with `uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`. Existing fleet/transport target: 51 passed; new foundation target: 22 passed. Exact full `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: 172 passed, 16 warnings in 78.17 s on the final implementation (earlier run 172 passed in 90.14 s). AST comparison: 21 mechanically extracted models/algorithms unchanged. `scripts/agent/check-ownership.sh T02e`: PASS; `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: 23 passed. `git diff --check`: clean. Plan validator belongs to the integrator synchronized tree.
- Firmware validation: confirmed `include/robot_local.h` absent. With `RRV2_OTA_PASSWORD=rrv2-build-check-only` and `PLATFORMIO_BUILD_FLAGS='-DRRV2_WIFI_SSID=\"rrv2-build-check\" -DRRV2_FLEET_TOKEN=\"00000000000000000000000000000000\" -DRRV2_OTA_PASSWORD=\"rrv2-build-check-only\"'`, each `pio run -e <env>` returned 0: `rrv2`, `rrv2_wt901`, `rrv2_cam`, `rrv2_cam_nocam`, `rrv2_ota`, `rrv2_wt901_ota`, `rrv2_cam_ota`, `rrv2_cam_nocam_ota`, `bringup`, `conntest`, `tofinit`, `camtest`. Build only; no uploads. No environmental blockers.

## Integrator acceptance

- Accepted source commit: `86d879ea412656b723ed2a6815981dd72f8b0a8a`; tested against main `528627883e54baf1ec05398b1fe52e198f0cfd3b`; merge `52870907a5d5a3bb0af54eec195153131d1a3d17`.
- Author quiesced; integrator reviewed scope/acceptance and rebased before independent testing. Full host suite and all twelve firmware environments passed (commands in AGENTS.md); ownership check passed and worktree was clean.
- Integration gate detail: `docs/plan/integration/T02e.json`. Physical outcomes remain pending where tagged human-in-loop.
- Next: task complete; successor eligibility is recorded in ROADMAP.
- Independent acceptance review: 21 extracted model/algorithm ASTs match prior main exactly; reviewed explicit state/handle boundaries, command generation and lifecycle ordering. Await-sensitive pose identity and post-STOP rechecks are characterized. Post-rebase full suite: 172 passed, 16 warnings; all twelve builds passed. Pre-submission review notes were addressed; no failed-submission correction cycle required.
