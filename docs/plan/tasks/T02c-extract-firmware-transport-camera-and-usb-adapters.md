# T02c – Extract firmware transport camera and USB adapters

Status: ready | Lane: foundation | Branch: task/T02c
Depends on: T02b
Original task: 2

Owns (may edit):
- `src/main.cpp`
- `src/app/**`
- `src/fleet_network.cpp`
- `src/camera_stream.cpp`
- `src/network/**`
- `src/camera/**`
- `src/protocol/**`
- `include/network/**`
- `include/camera/**`
- `include/protocol/**`
- `include/fleet_network.h`
- `include/camera_stream.h`
- `include/fleet_wire.h`
- `platformio.ini`
- `host/tests/foundation/test_firmware_adapters.py`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02c-extract-firmware-transport-camera-and-usb-adapters.md`
- `docs/plan/decisions/T02c/DECISIONS.md`

Reads (context only):
- `src/main.cpp:302`
- `src/main.cpp:587`
- `src/main.cpp:1002`
- `src/main.cpp:1295`
- `src/fleet_network.cpp`
- `src/camera_stream.cpp`
- `include/fleet_wire.h`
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

Goal: Move remaining production firmware concerns into network, camera, protocol, and app directories, leaving a thin setup/loop entry point. Preserve existing camera failure behavior and network timeouts for later behavior cards.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- src/main.cpp has 1,487 lines; fleet_network.cpp has 244 and camera_stream.cpp 230. USB framing is independent of fleet framing; camera startup currently depends on successful begin at main.cpp:1377.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add adapter/import or native compile checks proving original public callbacks and wire bytes remain compatible.
- Retain bench sketches and existing PlatformIO environment names; adjust source filters only.
- Record source destinations and entry-point ownership in SOURCE-MAP.md.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T02c` succeeds; handoff and task-scoped decision notes are committed.

Tags: extraction no-behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T02c-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T02c` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
