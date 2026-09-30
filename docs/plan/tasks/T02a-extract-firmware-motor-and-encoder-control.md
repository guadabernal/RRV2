# T02a – Extract firmware motor and encoder control

Status: done | Lane: foundation | Branch: task/T02a
Depends on: T01a
Original task: 2

Owns (may edit):
- `src/main.cpp`
- `src/control/**`
- `include/control/**`
- `platformio.ini`
- `host/tests/foundation/test_motor_extraction.py`
- `host/tests/foundation/motor_harness.cpp`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02a-extract-firmware-motor-and-encoder-control.md`
- `docs/plan/decisions/T02a/DECISIONS.md`

Reads (context only):
- `src/main.cpp:153`
- `src/main.cpp:203`
- `src/main.cpp:913`
- `include/fleet_network.h`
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

Goal: Move the existing motor loop, encoder access, leases, and callbacks into control modules. Keep timing, channel ordering, mutex behavior, constants, and externally visible commands unchanged.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- src/main.cpp:217 contains the 100 Hz speed loop; :260 accepts wheel targets; :279 stops motors; :913 enforces leases independently of the main loop. Motor arrays are right/left while the profile is left/right.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add characterization tests for side order, signs, stop/lease boundaries, and unchanged callback behavior using a native harness.
- Keep main.cpp as the composition caller and preserve USB/fleet entry points.
- Build all variants and update SOURCE-MAP.md with moved symbols.
- For REQ-T02a-1, append `+<control/>` to the production source filter so the extracted translation unit builds; preserve inherited board flags and all bench filters. This is build discovery for the same behavior, not a runtime change.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T02a` succeeds; handoff and task-scoped decision notes are committed.

Tags: extraction no-behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T02a-1 | integrator (Phase 0 build composition) | `platformio.ini`, `[env:rrv2].build_src_filter` | Add `+<control/>` to the existing production source filter so `src/control/*.cpp` builds once in all eight inherited production/OTA environments. Current explicit filter excludes the extraction destination; including implementation from main would defeat the module boundary. Bench filters remain unchanged. Acceptance: all twelve build environments pass with the extracted module separately compiled in production; dependency impact: T02a and successors wait for resolution on main. Resolution: `f0ffffb` on main grants the narrow build-filter edit to T02a.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Extracted motor PWM, encoder ISRs/reads, 100 Hz PI controller, motor leases/mutex/timer and fleet callbacks into `src/control/motors.cpp` with `include/control/motors.h`. Main retains USB parsing/ACKs, fleet callback wiring, fault log text and original startup/loop ordering. Added the authorized `+<control/>` production filter; bench filters unchanged. Updated SOURCE-MAP and task decisions. Eight native scenarios characterize setup, PWM/side order, encoder transitions, leases/wraparound, speed signs, fault reporting, mode transitions and PI limits. The same harness passed all eight scenarios against temporary adapters around the original `c40581c` motor functions (not committed duplicate production code).
- Next: Integrator review, rebase and repeat required gates, then merge if accepted. Worker is quiescent after this review handoff; do not start T02b until this card is done on main and separately assigned.
- Gotchas: Preserve single-wheel MOT retaining speed mode; CONFIG retains opposed-motion duration; active speed refresh retains faults; diagnostic reads remain unlocked; timer expires leases before speed updates; zero deadline maps to one. No physical robot operation or safety qualification. REQ-T02a-1 resolved by main `f0ffffb2bdc8153956431a1d4042b44b2af3c189`; no outstanding requests or environmental blockers. Plan validator is intentionally reserved for the integrator synchronized main tree.
- Branch state: Initial main base `db4cba54cf3244a20a14537eed95b7e342ac87ad`; rebased onto prerequisite-resolution main `f0ffffb2bdc8153956431a1d4042b44b2af3c189`. Branch `task/T02a`, worktree `/Users/gbernal/dev/RRV2-T02a`; last implementation commit `81154b07273773f1680f1e8a698b32e6ec446cf4`. The following review-evidence commit contains this card. All intended changes committed; no dirty/untracked intended files. Ignored `host/.venv` and `.pio` are local validation outputs only.

Validation (2026-09-30, worktree root):

- Confirmed `include/robot_local.h` absent before builds; used only AGENTS.md dummy Wi-Fi/token/OTA build credentials. Never uploaded hardware.
- `uv venv --python 3.12 host/.venv` and `uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`: passed; isolated CPython 3.12.13 environment.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/foundation`: **8 passed** in 0.57 s. C++11 compiler flags `-Wall -Wextra -Werror`; real production module compiled separately with fake Arduino/timer/board headers.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **74 passed, 16 warnings** in 81.50 s, including loopback simulator tests; no skipped gates.
- `pio run -e rrv2`, `pio run -e rrv2_wt901`, `pio run -e rrv2_cam`, `pio run -e rrv2_cam_nocam`, `pio run -e rrv2_ota`, `pio run -e rrv2_wt901_ota`, `pio run -e rrv2_cam_ota`, `pio run -e rrv2_cam_nocam_ota`, `pio run -e bringup`, `pio run -e conntest`, `pio run -e tofinit`, `pio run -e camtest`: **all 12 passed**. Production logs show separate `src/control/motors.cpp.o` compilation. Temporary logs `/tmp/T02a-build-<env>.log` are supplemental local output, not required task artifacts.
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **23 passed** in 12.380 s.
- `scripts/agent/check-ownership.sh T02a`: **PASS**, all 9 changed paths within main's amended Owns list; repeated after final handoff commit. `git diff --check`: passed. Final `git status --porcelain`: empty.

## Integrator acceptance

- Accepted source commit: `9fac72b3e6437305c26d2073d7212fa9dfad8199`; tested against main `7a59d45e735757c922059a5b78c2cd6b488521d0`; merge `23ba3e7fb28f963bc82bccbf29ef79c721369b44`.
- Author quiesced; integrator reviewed scope/acceptance and rebased before independent testing. Full host suite and all twelve firmware environments passed (commands in AGENTS.md); ownership check passed and worktree was clean.
- Integration gate detail: `docs/plan/integration/T02a.json`. Physical outcomes remain pending where tagged human-in-loop.
- Next: task complete; successor eligibility is recorded in ROADMAP.

- Integrator review additionally compared all eleven moved core function bodies to the prior main implementation: identical. Independently rerun host suite: **74 passed**, including eight native motor scenarios.
