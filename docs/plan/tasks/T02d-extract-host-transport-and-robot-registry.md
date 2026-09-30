# T02d – Extract host transport and robot registry

Status: done | Lane: foundation | Branch: task/T02d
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

- Done: Extracted TransportSession/RobotRegistry and ConnectionServer/TransportHooks; retained legacy Session/FleetServer imports, all constructor arguments, writable server aliases and baseline lifecycle/packet behavior. Added 13 characterization cases and documented every field/callback owner plus staged T02e/T02f domain movement in SOURCE-MAP. Implementation and task-local decisions committed at `62be385e1b58ff4657fd97bd47a5030603727f55`.
- Next: Integrator independently reviews, rebases on main, reruns full pytest/all 12 builds/ownership, merges and records done. Author is quiescent after this evidence commit; no successor task started. No requests or human questions.
- Gotchas: Session remains an application compatibility subclass pending T02e/T02f explicit domain handles; transport/registry import no application domains and never inspect the profile handle. Constructor shim preserves all optional positional arguments and positional pattern matching despite inherited link fields. Preserve callback await/order and existing deadlines; active duplicates still reject, STATE alone refreshes command uptime, and reconnect carryover remains <60 seconds without decreased uptime. No physical testing, upload or motion occurred.
- Branch state: `/Users/gbernal/dev/RRV2-T02d`, `task/T02d`, base main `f6a60b6fb3b81c6e93b5b7e0e6e5fe1455380795`; startup coordination `c34633c2183e347006f654603745d6cefd6d0722`; last implementation `62be385e1b58ff4657fd97bd47a5030603727f55`. This final handoff commit follows implementation. All intended owned files committed; no dirty/untracked intended files. Ignored isolated `host/.venv` and `.pio` build output remain local. Plan validator belongs to integrator's synchronized main and was not run against branch-local review status.

Validation from the worktree root:

- Environment: `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv` created isolated CPython 3.12.13; `/Users/gbernal/.local/bin/uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt` installed all declared dependencies. No external worktree environment used.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/foundation/test_host_transport_extraction.py`: **13 passed** in 0.46 s. The first fixture run had four teardown-order failures because its fake read did not yield to the controller; adding the real-read scheduling point to the fake resolved them without changing production behavior.
- Exact full command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **150 passed, 16 warnings** in 79.95 s after implementation and new tests. Earlier pre-new-tests extraction check: 137 passed, 16 warnings in 88.62 s. Real loopback sockets succeeded without environmental permission failures.
- Confirmed `include/robot_local.h` absent using `test ! -e include/robot_local.h`. Set only AGENTS.md's dummy `RRV2_OTA_PASSWORD=rrv2-build-check-only` and `PLATFORMIO_BUILD_FLAGS` (`RRV2_WIFI_SSID=rrv2-build-check`, zero demo token, dummy OTA password). Executed build-only commands below, all **SUCCESS**; no private header copied or read. Logs are temporary `/tmp/RRV2-T02d-<environment>.log`.

| Command | Result |
|---|---|
| `pio run -e rrv2` | SUCCESS, 6.545 s |
| `pio run -e rrv2_wt901` | SUCCESS, 6.147 s |
| `pio run -e rrv2_cam` | SUCCESS, 6.530 s |
| `pio run -e rrv2_cam_nocam` | SUCCESS, 6.016 s |
| `pio run -e rrv2_ota` | SUCCESS, 6.254 s |
| `pio run -e rrv2_wt901_ota` | SUCCESS, 6.109 s |
| `pio run -e rrv2_cam_ota` | SUCCESS, 6.469 s |
| `pio run -e rrv2_cam_nocam_ota` | SUCCESS, 8.263 s |
| `pio run -e bringup` | SUCCESS, 3.799 s |
| `pio run -e conntest` | SUCCESS, 3.549 s |
| `pio run -e tofinit` | SUCCESS, 4.206 s |
| `pio run -e camtest` | SUCCESS, 3.342 s |

- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **23 tests, OK**, 7.949 s.
- `scripts/agent/check-ownership.sh T02d`: **PASS**, all 10 changed paths within main's Owns; repeated after final handoff commit.
- `git diff --check`: **PASS**. No unresolved requests or blocked checks. Author acceptance is review only; integration and done remain the integrator's responsibility.

## Integrator acceptance

- Accepted source commit: `b35f97f88c7956fe5bbff28fa125875f9d1f8ca0`; tested against main `d2d5382a7ab589d3dd1d68cdbc4f7d69d618af96`; merge `52099056dc9ab76afce7181e1c74b0ab8f32e95a`.
- Author quiesced; integrator reviewed scope/acceptance and rebased before independent testing. Full host suite and all twelve firmware environments passed (commands in AGENTS.md); ownership check passed and worktree was clean.
- Integration gate detail: `docs/plan/integration/T02d.json`. Physical outcomes remain pending where tagged human-in-loop.
- Next: task complete; successor eligibility is recorded in ROADMAP.
- Independent acceptance review: verified admission and reconnect mutation order, unchanged packet-handler statements, command sequence/drain ordering, and controller-cancel/STOP/offline/close sequence against the prior implementation. Reviewed 13 new loopback/fake-adapter cases. Post-rebase full suite: 150 passed, 16 warnings; no review correction required.
