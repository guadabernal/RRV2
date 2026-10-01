# T20c – Prepare camera thermal and recovery qualification

Status: in-progress | Lane: camera | Branch: task/T20c
Depends on: T20b
Original task: 20

Owns (may edit):
- `scripts/camera/**`
- `docs/camera/**`
- `host/tests/camera/test_qualification_tools.py`
- `docs/plan/tasks/T20c-prepare-camera-thermal-and-recovery-qualification.md`
- `docs/plan/decisions/T20c/DECISIONS.md`

Reads (context only):
- `STATUS.md`
- `docs/camera/`
- `contracts/interfaces/`
- `host/rrv2/camera/`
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

Goal: Build tooling and procedures for repeated interrupted captures and sustained low-rate thermal/memory measurement. Clearly separate fake-server automation from tests requiring a real robot and external temperature/power measurements.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- STATUS.md records OV3660 delivering no frames and improved Wi-Fi/ToF on camera-free firmware. These observations do not establish whether the cause is software, power, heat, or hardware.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Exercise at least 100 interrupted requests against a fake camera and verify tooling reports recovery/failure accurately.
- Provide a physical matrix for 1/2 fps, frame size/quality, buffer mode, ToF load, supply, temperature, and current.
- All physical measurements remain pending until a human supplies evidence.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T20c` succeeds; handoff and task-scoped decision notes are committed.

Tags: human-in-loop tooling

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T20c-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Added bounded `scripts/camera/qualify.py` interrupt/sustain/matrix commands using existing public camera HTTP/JPEG validation. Reports distinguish reached client abort, missed injection, valid fresh recovery, bounded-window failure, stale IDs and incomplete runs. Added a96-case pending physical matrix generator, human-operated procedure and header-only external measurement CSV. All31 focused tests pass; three scenarios each confirm100 actual partial-response EOFs against a loopback fake (immediate recovery, persistent failure, retry recovery). Additional coverage includes cancellation, output failure/non-overwrite, stale partial-body freshness floor, invalid inputs,1/2fps fake-clock pacing and no automatic external requests. Isolated Python3.12.13 environment installed with `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups`; Node26.5.0 available. Coordination30 and ownership6-path checks passed.
- Next: Await exact full host suite and all12 dummy-credential firmware builds, inspect final outcomes, then commit review handoff and explicitly quiesce. Integrator alone reviews/rebases/gates/merges.
- Gotchas: Physical measurements and all96 matrix cases remain pending human evidence. Client abort is not proof of physical SDK/buffer interruption; HTTP recovery does not establish cause, thermal safety or physical qualification. Frame IDs never prove reboot/authentication. The HTTP API has no numeric temperature/current/device-heap telemetry; reports preserve nulls and separate host RSS high-water from device memory. Planned size/quality/buffer alternatives require human-applied build/config evidence; the tool never configures them. No reset/off/sensor/motion/upload, OS network change, private header/secret read/copy or hardware operation. Plan validation reports only expected author T20c ROADMAP/card mismatch. No outside requests or optional prerequisite.
- Branch state: `task/T20c` at `/Users/gbernal/dev/RRV2-T20c`, base main `c29bf516a81b85a49569da6a2509e1a2f9ec01de`; implementation checkpoint is this commit. Intended changes are owned script, exact test, two camera docs, own inbox and card only. Full host/build processes remain active at this checkpoint; logs `/tmp/T20c-pytest.log` and `/tmp/T20c-builds.log`. Ignored isolated environment/build artifacts remain local.
