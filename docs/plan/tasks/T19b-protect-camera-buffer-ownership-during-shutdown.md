# T19b – Protect camera buffer ownership during shutdown

Status: ready | Lane: camera | Branch: task/T19b
Depends on: T19a
Original task: 19

Owns (may edit):
- `src/camera/**`
- `include/camera/**`
- `host/tests/camera/test_buffer_ownership.py`
- `host/tests/camera/buffer_harness.cpp`
- `host/tests/camera/test_lifecycle.py`
- `docs/camera/lifecycle.md`
- `docs/plan/tasks/T19b-protect-camera-buffer-ownership-during-shutdown.md`
- `docs/plan/decisions/T19b/DECISIONS.md`

Reads (context only):
- `src/camera/`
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

Goal: Give capture buffers one explicit owner and bounded handoff to delivery. Serialize deinit/reinit with outstanding frames without holding a sensor lock across network sends.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original grab releases camLock before returning a framebuffer to HTTP send; /off can call sleepSensor/deinit while that buffer is outstanding.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test pause, idle timeout, send failure, disconnect, and reinit interleavings with outstanding buffers.
- Assert each frame returned exactly once and no deinit while borrowed driver data is in use.
- Preserve T19a idle timing: time since frame return controls idle shutdown; explicit requestOff/pause queues bounded drain. Prior lifecycle test changes are additive SDK metadata/time adapters only; preserve every existing behavior assertion.
- Bound copies/queue memory and verify both PSRAM and no-PSRAM configurations compile.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T19b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- Integrator REQ-T19b-1 resolution: exact prior camera test/docs paths granted above; no old harness assertion changes or lease-version selector are needed. Preserve idle-after-return semantics; explicit off/pause provides queued drain. REQ-T19b-2 contract/shared fake compatibility is assigned to existing T04a and remains pending its merge.
- None at setup. Format new requests as `REQ-T19b-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T19b` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
