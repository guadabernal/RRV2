# T05a – Implement mode and command authority arbitration

Status: ready | Lane: control | Branch: task/T05a
Depends on: T04b, T21b
Original task: 5

Owns (may edit):
- `src/control/**`
- `include/control/**`
- `host/rrv2/control/**`
- `host/tests/control/test_authority.py`
- `host/tests/control/authority_harness.cpp`
- `docs/plan/tasks/T05a-implement-mode-and-command-authority-arbitration.md`
- `docs/plan/decisions/T05a/DECISIONS.md`

Reads (context only):
- `contracts/interfaces/`
- `contracts/protocol/`
- `host/rrv2/control/`
- `src/control/`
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

Goal: Implement explicit modes and a single authority arbiter using leases and generations. Safety overrides all motion; manual takeover suspends missions through an acknowledged transition.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original Session has goal, explorer, resume_explore, and explore_faulted flags. fleetOwnsMotors returns welcomed, which conflates a network session with motion ownership.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test conflicting owners, old-generation commands, manual takeover, OTA, STOP, and owner expiry.
- Assert at most one active owner and no stale re-drive after reconnect or mode change.
- Require explicit compatibility policy rather than silently choosing raw PWM when config is rejected.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T05a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T05a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T05a` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
