# T21e – Build reusable network fault simulator

Status: done | Lane: validation | Branch: task/T21e
Depends on: T02g, T21b
Original task: 21

Owns (may edit):
- `host/rrv2/simulation/**`
- `host/tests/system/test_fault_harness.py`
- `scripts/validation/**`
- `docs/validation/system/**`
- `docs/plan/tasks/T21e-build-reusable-network-fault-simulator.md`
- `docs/plan/decisions/T21e/DECISIONS.md`

Reads (context only):
- `host/fleet_sim.py`
- `host/rrv2/simulation/`
- `contracts/protocol/`
- `docs/plan/INTEGRATION.md`
- `docs/plan/BOUNDARIES.md` (Phase 0 interface checklist).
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

Goal: Add deterministic fault injection for delay, loss, bandwidth limits, half-open links, stale ACKs, and reconnect storms. Preserve the baseline simulator and expose faults through public interfaces.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- The 66-test baseline covers several disconnect/lease cases but does not establish tolerance to conference congestion, slow storage, or camera faults.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Self-test the harness with fixed seeds and fake time where possible; assert injected delay/loss matches configuration.
- Support negotiated and legacy simulated devices without importing production private internals.
- Do not install system traffic shaping or alter the host network; use an application proxy/simulator.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T21e` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T21e-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Preserved baseline SimRobot and added bounded fake-time FaultLink, a stopped-only legacy/negotiated ProtocolPeer, loopback-only FaultProxy and reusable system documentation. Delay/jitter/loss/bandwidth, half-open links, stale ACKs, reconnect scripts, current identity/replay rejection and public real host policy/FleetServer compatibility are covered. All 45 focused tests pass, including queue exhaustion, EOF/cancellation, concurrent close, callback-before-first-turn and startup/close/restart races. Isolated Python 3.12.13 environment installed using `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups`. Final exact full host suite: 1268 passed, 16 warnings in 145.92 s (exit 0). All 12 dummy-credential firmware builds passed in 83.474 s; coordination 30, ownership 7 paths and diff checks passed.
- Next: Integrator review/rebase/independent gates/merge. Author work and checks are complete. Author is QUIESCENT after the final handoff commit; all test/build sessions have exited.
- Gotchas: Application frame loss is not TCP packet loss/retransmission. Exact deterministic thresholds use explicit fake monotonic time; live loopback scheduling/accept order is not deterministic. ProtocolPeer only models stopped transport and acquisition stamps, never actuator behavior, calibration, persistent configuration or authority. Logical frame/byte caps exclude bounded Python/asyncio/kernel overhead, documented explicitly. No production private internals, OS network modification, physical device action, secrets read/copied or baseline simulator edits. Plan validator reports only expected T21e ROADMAP/card status mismatch. No outstanding requests.
- Branch state: `task/T21e` in `/Users/gbernal/dev/RRV2-T21e`, base main `749b13b67ece06f88555b696d00a31b6e9d1cdfa`; last implementation commit `c17a380b55ae5951214fe4389a08762ad7add043`; final HEAD is the commit containing this review handoff. Only owned simulation modules, exact system test, docs, inbox and task card changed. Final logs `/tmp/T21e-pytest-final.log` and `/tmp/T21e-builds.log`. Earlier full suite also passed 1266 tests before the final two lifecycle regressions were added; the final run includes all 45 new tests. No active process touches this worktree; tracked/untracked state is clean after this handoff commit. Ignored isolated environment/build outputs remain local; no intended untracked file omitted.

### Exact author checks

- `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` — isolated Python 3.12.13, all 50 declared locked packages installed.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` — final 1268 passed, 16 warnings; exit 0. Focused `host/tests/system/test_fault_harness.py` — 45 passed.
- Private-header absence check `test ! -e include/robot_local.h` passed. Using `RRV2_OTA_PASSWORD=rrv2-build-check-only` and all three exact non-operational `PLATFORMIO_BUILD_FLAGS` from AGENTS.md: `host/.venv/bin/pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest` — 12 succeeded; exit 0. Subsequent lifecycle changes touched only Python simulation/tests, with firmware build inputs unchanged. No upload or physical validation.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m unittest discover -s scripts/agent -p 'test_*.py'` — 30 passed. `scripts/agent/check-ownership.sh T21e` — 7 paths allowed. `git diff --check` — passed.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python scripts/agent/validate-plan.py` — expected branch-local result only: `ROADMAP/card metadata mismatch: T21e`. Integrator validates the synchronized ledger in its gate; task author did not edit ROADMAP.

## Integrator acceptance

- Accepted source `16f95aeb43e00d83393af982eb0e9dbf368852c1`; tested main `493f1ef00d4fc1f61133586ec47d7c8f82057adc`; merge `3d981c638629e078f7f6c67fc04f7b86ea6c5270`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T21e.json`. Physical evidence remains pending where applicable.
