# T20a – Provide adaptive independent JPEG capture delivery

Status: ready | Lane: camera | Branch: task/T20a
Depends on: T19b
Original task: 20

Owns (may edit):
- `src/camera/**`
- `include/camera/**`
- `host/tests/camera/test_capture_delivery.py`
- `host/tests/camera/test_lifecycle.py`
- `docs/camera/**`
- `docs/plan/tasks/T20a-provide-adaptive-independent-jpeg-capture-delivery.md`
- `docs/plan/decisions/T20a/DECISIONS.md`

Reads (context only):
- `src/camera/`
- `contracts/config/`
- `contracts/interfaces/`
- `src/camera/camera_stream.cpp`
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

Goal: Deliver independent bounded JPEG captures with frame ID, timestamp, deadlines, and configurable low rates. Start at 1-2 fps with latest-frame semantics and adapt to sustained backpressure.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original stream is fixed at 10 fps and exits on frame/send failure; the viewer has no recovery loop. Two PSRAM framebuffers can capture continuously even when HTTP delivery is slow.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- REQ-T20a-1 grants only additive prior test_lifecycle.py SDK send_wait_timeout, CAMERA_GRAB_WHEN_EMPTY and httpd_resp_set_status support; preserve every old assertion, scenario, frame byte and default PSRAM buffer count. Shared SDK compatibility REQ-T20a-2 must land through T21b before this card is integrated.
- Test interrupted bodies, invalid JPEG/oversize payloads, slow clients, rate adaptation, and fresh next-frame recovery.
- Evaluate single-buffer/on-demand settings without promising thermal improvement from delivery rate alone.
- Bound retries and preserve camera/fleet failure isolation.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T20a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T20a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T20a` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
