# T02f – Extract host mapping recording and clients

Status: done | Lane: foundation | Branch: task/T02f
Depends on: T02e
Original task: 2

Owns (may edit):
- `host/fleet_server.py`
- `host/fleet_map.py`
- `host/fleet_gui.py`
- `host/fleet_web.py`
- `host/fleet_sim.py`
- `host/rrv2/runtime/**`
- `host/rrv2/mapping/**`
- `host/rrv2/storage/**`
- `host/rrv2/api/**`
- `host/rrv2/clients/**`
- `host/rrv2/simulation/**`
- `host/tests/foundation/test_host_service_extraction.py`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02f-extract-host-mapping-recording-and-clients.md`
- `docs/plan/decisions/T02f/DECISIONS.md`

Reads (context only):
- `host/fleet_server.py:53`
- `host/fleet_server.py:268`
- `host/fleet_server.py:588`
- `host/fleet_server.py:631`
- `host/fleet_map.py`
- `host/fleet_gui.py:21`
- `host/fleet_web.py:107`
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

Goal: Move map, recorder, simulator, client, and launcher code to explicit owners and leave compatibility shims. Preserve synchronous execution in this extraction; worker isolation is assigned to storage, mapping, and network behavior tasks.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Recorder.write flushes every JSONL event; receive invokes LiveMap.add_frame directly; web map rendering is synchronous. GUI embeds server lifecycle and bench clients often create a second listener.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add launch/import characterization checks for headless, simulator, Tk wrapper, and web routes without operating hardware.
- Keep existing snapshot and capture formats unchanged.
- Document public service boundaries and preserve all existing command-line entry points.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T02f` succeeds; handoff and task-scoped decision notes are committed.

Tags: extraction no-behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None. No ownership or external prerequisite requests were needed.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Extracted unchanged map algorithms into `rrv2.mapping.live_map`, Recorder into `rrv2.storage.recorder`, simulator into `rrv2.simulation.robot`, and Tk/web clients into their owned packages. `rrv2.runtime` now owns Session/FleetServer composition, launcher and repository-root defaults. All five legacy modules retain identity imports; the original fleet_server command-line entry point remains valid. MappingState owns map/trajectory/latest-ToF fields with explicit pose/anchor inputs. Runtime supplies frozen client read/command adapters; synchronous map/render/record execution, captures, snapshots, reset/reconnect order and GUI lifecycle remain preserved. Updated SOURCE-MAP and four task-local decision proposals. Added 16 service characterization cases.
- Next: Integrator independently reviews, rebases onto current main, reruns the required full suite/build matrix/ownership gates, and merges only after acceptance. Author is quiescent after this committed submission; do not start a successor from this worktree.
- Gotchas: ClientAPI is an in-process adapter, not the T18a/T18c persistent service. The legacy web page remains unauthenticated and synchronous; Dashboard still owns its embedded runtime worker. `FleetServer.snapshot()` retains its original shallow compatibility structure while the client adapter detaches nested buffers. No timeouts, control policies, map math, frame bytes, recorder worker behavior or physical operation were changed. Initial targeted test run had one fixture missing required Session constructor fields (15 passed/1 failed); correcting the fixture produced 16 passes. No physical devices or actual Tk windows were opened. No unresolved human questions or requests arose on this tooling-only extraction.
- Branch state: Worktree `/Users/gbernal/dev/RRV2-T02f`, branch `task/T02f`; base main `90f2f8a6c7a48a66f8a535d7e659bb67f47b3df1`; startup commit `4412305`; last implementation commit `3cc97f89759a087ec62e09d844fc9e22c1ae9720`. This documentation-only handoff follows that implementation. All intended owned changes are committed and the final ownership/status checks require no dirty or untracked intended files. Ignored `host/.venv/` and `.pio/` are local verification outputs. Build logs are `/tmp/T02f-build-<environment>.log`.

Validation from this worktree:

```bash
/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv
/Users/gbernal/.local/bin/uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt
# PASS: isolated Python 3.12.13 environment; all 18 declared/resolved packages installed.

PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/foundation/test_host_service_extraction.py
# PASS: 16 passed in 1.44s after correcting the test fixture.

PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests
# PASS at final implementation commit: 188 passed, 16 warnings in 79.96s.
# Earlier complete checkpoints: 172 passed/16 warnings (existing suite),
# then 188 passed/16 warnings before the final Session annotation preservation.

PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python host/fleet_server.py --help
# PASS: exit 0; existing options and help text retained.

PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'
# PASS: 23 tests in 7.400s.

PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py
# EXPECTED TASK-LOCAL MISMATCH, NOT A PASS: ROADMAP/card metadata mismatch: T02f.
# This branch's card is ahead of its read-only ROADMAP copy; the integrator runs
# the validator on the synchronized ledger during integration.

scripts/agent/check-ownership.sh T02f
# PASS: 30 changed paths within main's Owns list; merge base is the base main SHA above.
git diff --check
# PASS: no whitespace errors.
```

Private `include/robot_local.h` absence was asserted before builds without reading
any secret. A Python subprocess loop invoked each of the following exact build
commands with the stated environment, writing one log per environment:

```bash
export RRV2_OTA_PASSWORD=rrv2-build-check-only
export PLATFORMIO_BUILD_FLAGS='-DRRV2_WIFI_SSID=\"rrv2-build-check\" -DRRV2_FLEET_TOKEN=\"00000000000000000000000000000000\" -DRRV2_OTA_PASSWORD=\"rrv2-build-check-only\"'
pio run -e rrv2
pio run -e rrv2_wt901
pio run -e rrv2_cam
pio run -e rrv2_cam_nocam
pio run -e rrv2_ota
pio run -e rrv2_wt901_ota
pio run -e rrv2_cam_ota
pio run -e rrv2_cam_nocam_ota
pio run -e bringup
pio run -e conntest
pio run -e tofinit
pio run -e camtest
# PASS: all 12 environments; no upload target and no environmental failures.
```

Additional extraction audit: AST comparison against base-main source confirmed
all five map definitions, both simulator definitions, and Recorder are identical
apart from module location/imports. This is software preservation evidence only.

## Integrator acceptance

- Accepted source commit: `6abbdcbf11b85e149fe82a1ba022ca22a5316b6c`; tested against main `c3c6a184d6a2e1743ba87d495ce005179e626e2a`; merge `1c1a2c243d08102af83b2d47cec8f2919302f0ad`.
- Author quiesced; integrator reviewed scope/acceptance and rebased before independent testing. Full host suite and all twelve firmware environments passed (commands in AGENTS.md); ownership check passed and worktree was clean.
- Integration gate detail: `docs/plan/integration/T02f.json`. Physical outcomes remain pending where tagged human-in-loop.
- Next: task complete; successor eligibility is recorded in ROADMAP.
- Independent acceptance review: eight map/simulator/recorder definitions are AST-identical to prior main; run/main match after import-path normalization; web PAGE bytes unchanged. Reviewed mapping partial-update/reset/carryover order, immutable client adapter, legacy imports/root defaults and 16 new service cases. Post-rebase suite: 188 passed, 16 warnings; all twelve builds and ownership passed. No failed-submission correction cycle required.
