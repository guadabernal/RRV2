# T02a – Extract firmware motor and encoder control

Status: blocked | Lane: foundation | Branch: task/T02a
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

- REQ-T02a-1 | integrator (Phase 0 build composition) | `platformio.ini`, `[env:rrv2].build_src_filter` | Add `+<control/>` to the existing production source filter so `src/control/*.cpp` builds once in all eight inherited production/OTA environments. Current explicit filter excludes the extraction destination; including implementation from main would defeat the module boundary. Bench filters remain unchanged. Acceptance: all twelve build environments pass with the extracted module separately compiled in production; dependency impact: T02a and successors wait for resolution on main. Resolution: pending.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Read required coordination/context; confirmed task/T02a and T01a done on main. Identified production build filter excluding the assigned extraction directory; no implementation edits yet.
- Next: Integrator resolves REQ-T02a-1 on main; rebase and record resolution SHA before extraction.
- Gotchas: Keep current array ordering, leases, lock scope, timer cadence, and single-wheel MOT behavior unchanged. No tests/builds run yet; request is not a passed gate.
- Branch state: Base main `db4cba54cf3244a20a14537eed95b7e342ac87ad`; branch `task/T02a`, worktree `/Users/gbernal/dev/RRV2-T02a`. This request-only commit follows the startup commit; no implementation, dirty or untracked intended files beyond this card.
