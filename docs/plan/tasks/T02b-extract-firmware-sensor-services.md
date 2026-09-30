# T02b – Extract firmware sensor services

Status: done | Lane: foundation | Branch: task/T02b
Depends on: T02a
Original task: 2

Owns (may edit):
- `src/main.cpp`
- `src/tof_multi.cpp`
- `src/imu_bno085.cpp`
- `src/imu_wt901.cpp`
- `src/sensors/**`
- `include/sensors/**`
- `include/tof_multi.h`
- `include/imu_bno085.h`
- `host/tests/foundation/test_sensor_extraction.py`
- `docs/plan/SOURCE-MAP.md`
- `platformio.ini`
- `docs/plan/tasks/T02b-extract-firmware-sensor-services.md`
- `docs/plan/decisions/T02b/DECISIONS.md`

Reads (context only):
- `src/main.cpp:434`
- `src/main.cpp:1095`
- `src/main.cpp:1120`
- `src/main.cpp:1266`
- `src/tof_multi.cpp`
- `include/board_config.h`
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

Goal: Move acquisition, payload construction, power policy, and bring-up code behind sensor interfaces. Preserve the existing scheduling and power behavior; moving acquisition to its own worker is T11b.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- src/main.cpp:1128 ties acquisition to fleetSensorsWanted or USB streaming. :1166 creates the bring-up task, but :1428 still reads ranging data in the main loop. :1413 explicitly closes the fleet session during a recovery path.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add characterization tests for power-policy inputs, sample envelopes, and topology selection.
- Keep retry limits, timestamps, frame bytes, and recovery side effects unchanged.
- Update build filters for moved files and prove every board variant still builds.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T02b` succeeds; handoff and task-scoped decision notes are committed.

Tags: extraction no-behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None. No unresolved requests or human questions. No hardware was operated; physical sensor/radio behavior remains unqualified.

## Handoff Notes

- Done: Extracted sensor lifecycle, bring-up/recovery, power policy, payload construction, IMU forwarding and main-loop acquisition into `src/sensors/service.cpp` with explicit hooks and status accessors in `include/sensors/service.h`. Moved all three drivers and both API headers byte-for-byte; legacy include shims and `tofinit` build compatibility retained. Main keeps USB command parsing/LED callbacks. Source map and T02b decision inbox document concrete interfaces and preserved quirks. Added 25 native characterization cases executing production service/ToF code with fake hardware; complete v1 payload bytes independently checked for 16/64 zones and one/two targets.
- Next: Integrator reviews commit `3d3f1b8`, rebases onto current main, reruns required full host/build/ownership gates, and merges if accepted. Worker is quiescent after the handoff commit; no successor task is started.
- Gotchas: `configuration()` and `primary()` preserve synchronous USB compatibility, not concurrency or safe snapshot semantics. `collecting()` preserves original short-circuit evaluation; acquisition stays on the main loop after fleet polling. Keep STREAM's existing acquisition gate, serialization-time timestamps, separate sensor sequences, B/C-before-A order, 1 s idle delay, 10/250 ms IMU rates, timeout/kill/backoff limits, Wire replacement and session-stop-before-retry side effects. Initial development checks caught missing main banner constants and a wrong test expectation for the decoder's intermediate bit transition; both were corrected before final gates. No production behavior bug was fixed.
- Branch state: `/Users/gbernal/dev/RRV2-T02b`, `task/T02b`; base main `cb7ab1e06247d9714d7586950118f37f26eac817`; last implementation commit `3d3f1b8` (handoff follows as a separate commit). All intended owned changes committed; no dirty/untracked intended files remain after handoff. Ignored worktree-local `host/.venv` and `.pio` outputs remain. No unresolved requests. Author explicitly quiescent for integration.

### Validation evidence (2026-09-30)

- Environment: isolated `host/.venv`, CPython 3.12.13 via `uv venv --python 3.12 host/.venv`; installed repository requirements using `uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`. No other worktree environment was used or changed.
- Exact full host command: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` — **99 passed, 16 warnings in 86.33 s**, including all 25 new native sensor cases. Log: `/tmp/T02b-pytest.log`.
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'` — **23 passed in 8.068 s**. Log: `/tmp/T02b-coordination.log`. Plan validator belongs to the integrator's synchronized main tree and was not run on this branch-local review state.
- `scripts/agent/check-ownership.sh T02b` — **PASS**, all changed paths within authoritative main Owns. `git diff --check` — **PASS**. Direct byte comparisons against base main proved three moved driver implementations and two moved API headers unchanged.
- Confirmed `include/robot_local.h` absent before build. Exported only the AGENTS.md dummy `RRV2_OTA_PASSWORD=rrv2-build-check-only` and `PLATFORMIO_BUILD_FLAGS` for SSID `rrv2-build-check`, all-zero fleet token and dummy OTA password. Exact build operations were `/Users/gbernal/.platformio/penv/bin/pio run -e <environment>` for each environment below, no upload targets. Logs: `/tmp/T02b-<environment>.log`.

| Environment | Result | Seconds |
|---|---|---:|
| rrv2 | PASS | 6.609 |
| rrv2_wt901 | PASS | 6.623 |
| rrv2_cam | PASS | 6.216 |
| rrv2_cam_nocam | PASS | 6.017 |
| rrv2_ota | PASS | 6.048 |
| rrv2_wt901_ota | PASS | 5.991 |
| rrv2_cam_ota | PASS | 6.345 |
| rrv2_cam_nocam_ota | PASS | 5.935 |
| bringup | PASS | 3.327 |
| conntest | PASS | 3.441 |
| tofinit | PASS | 4.028 |
| camtest | PASS | 3.308 |

## Integrator acceptance

- Accepted source commit: `c34cc99d276628f32abf7e44252f62d265251226`; tested against main `87a7b2f5843d5279ef71cd58564c6121cd95d8fd`; merge `b1450fdb5f26122007f329d038c604913ac3b225`.
- Author quiesced; integrator reviewed scope/acceptance and rebased before independent testing. Full host suite and all twelve firmware environments passed (commands in AGENTS.md); ownership check passed and worktree was clean.
- Integration gate detail: `docs/plan/integration/T02b.json`. Physical outcomes remain pending where tagged human-in-loop.
- Next: task complete; successor eligibility is recorded in ROADMAP.

- Integrator independently verified **99 host tests passed** and all twelve builds. Moved driver sources were byte-identical; payload/configuration/bring-up/recovery bodies preserve prior behavior with logging/banner callback substitution.
