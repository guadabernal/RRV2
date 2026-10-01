# T20c – Prepare camera thermal and recovery qualification

Status: done | Lane: camera | Branch: task/T20c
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

- Done: Added bounded `scripts/camera/qualify.py` interrupt/sustain/matrix commands using existing public camera HTTP/JPEG validation. Reports distinguish reached client abort, missed injection, valid fresh recovery, bounded-window failure, stale IDs and incomplete runs. Added a 96-case pending physical matrix generator, human-operated procedure and header-only external measurement CSV. All 31 focused tests pass; three scenarios each confirm 100 actual partial-response EOFs against a loopback fake (immediate recovery, persistent failure, retry recovery). Additional coverage includes cancellation, output failure/non-overwrite, stale partial-body freshness floor, invalid inputs, 1/2 fps fake-clock pacing and no automatic external requests. Isolated Python 3.12.13 environment installed with `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups`; Node 26.5.0 available. Final exact full host suite: 1427 passed, 16 warnings in 188.07 s. All 12 dummy-credential firmware builds passed in 78.796 s. Coordination 30, ownership 6 paths and diff checks passed.
- Next: Integrator review/rebase/independent gates/merge. Author acceptance/checks are complete and the author is QUIESCENT after this final handoff commit. No outstanding requests; physical evidence remains pending human collection.
- Gotchas: Physical measurements and all 96 matrix cases remain pending human evidence. Client abort is not proof of physical SDK/buffer interruption; HTTP recovery does not establish cause, thermal safety or physical qualification. Frame IDs never prove reboot/authentication. The HTTP API has no numeric temperature/current/device-heap telemetry; reports preserve nulls and separate host RSS high-water from device memory. Planned size/quality/buffer alternatives require human-applied build/config evidence; the tool never configures them. No reset/off/sensor/motion/upload, OS network change, private header/secret read/copy or hardware operation. Plan validation reports only expected author T20c ROADMAP/card mismatch. No outside requests or optional prerequisite.
- Branch state: `task/T20c` at `/Users/gbernal/dev/RRV2-T20c`, base main `c29bf516a81b85a49569da6a2509e1a2f9ec01de`; last implementation commit `41a12dd76fe3fa08f5859cb141abfd14da5043e2`; final HEAD is the commit containing this review handoff. Intended changes are owned script, exact test, two camera docs, own inbox and card only. All test/build sessions exited; no process remains touching this worktree. Clean tracked/untracked state after this handoff commit; logs `/tmp/T20c-pytest.log` and `/tmp/T20c-builds.log`. Ignored isolated environment/build artifacts remain local.

### Exact author checks

- `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` — Python 3.12.13, all 50 locked dependencies installed; `node --version` — v26.5.0.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` — 1427 passed, 16 warnings, exit 0. Focused `host/tests/camera/test_qualification_tools.py` — 31 passed, including 300 confirmed fake partial-response disconnects across three100-cycle scenarios.
- `test ! -e include/robot_local.h` passed. With `RRV2_OTA_PASSWORD=rrv2-build-check-only` and the three exact non-operational `PLATFORMIO_BUILD_FLAGS` from AGENTS.md: `host/.venv/bin/pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest` — 12 succeeded, exit 0. Builds only; no upload or hardware observation.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m unittest discover -s scripts/agent -p 'test_*.py'` — 30 passed. `scripts/agent/check-ownership.sh T20c` — 6 paths allowed. `git diff --check` — passed.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python scripts/agent/validate-plan.py` — expected author-tree result only: `ROADMAP/card metadata mismatch: T20c`. Integrator validates the synchronized ledger; this task does not edit ROADMAP.

## Integrator acceptance

- Accepted source `ba43099110e7f310d29ff6b3ae1f413d5d83722e`; tested main `da41acf5698bcb7a6cefad8b7746379cd441ceca`; merge `3806e4bf0d49decdd58e7275bb5f5e234c47d66d`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T20c.json`. Physical evidence remains pending where applicable.
