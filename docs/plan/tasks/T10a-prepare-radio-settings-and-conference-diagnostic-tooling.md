# T10a – Prepare radio settings and conference diagnostic tooling

Status: ready | Lane: network | Branch: task/T10a
Depends on: T09b
Original task: 10

Owns (may edit):
- `src/network/**`
- `include/network/**`
- `scripts/radio/**`
- `docs/network/**`
- `host/tests/network/test_radio_settings.py`
- `docs/plan/tasks/T10a-prepare-radio-settings-and-conference-diagnostic-tooling.md`
- `docs/plan/decisions/T10a/DECISIONS.md`

Reads (context only):
- `STATUS.md`
- `platformio.ini`
- `contracts/config/`
- `src/network/`
- `docs/plan/DECISIONS.md`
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

Goal: Implement validated radio-setting application and read-only measurement tooling for controlled experiments. Supply procedures for power save, HT20, TX power, addressing, antenna verification, and host uplink isolation; do not run physical experiments.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Current fleet_network.h defaults sleep off, TX 11 dBm and 25 ms batching; some robots lack that firmware. NODELAY is already enabled both sides; static addresses and fixed BSSID are not proven cures.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add mocked API tests for valid settings, driver return codes, fallback scan, and unsupported configurations.
- Provide a matrix isolating camera load, host uplink, AP distance, congestion, and supply conditions with raw-data fields.
- Mark every physical outcome unvalidated; do not change router settings or flash robots.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T10a` succeeds; handoff and task-scoped decision notes are committed.

Tags: human-in-loop behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T10a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Physical outcomes remain unvalidated; tooling and procedures only.
- Branch state: `task/T10a` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
