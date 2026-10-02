# T11c – Add local safety and disconnected autonomy policy

Status: ready | Lane: control | Branch: task/T11c
Depends on: T11b, T13a
Original task: 11

Owns (may edit):
- `src/control/**`
- `include/control/**`
- `host/rrv2/control/**`
- `host/tests/control/test_local_safety.py`
- `host/tests/control/safety_harness.cpp`
- `docs/control/**`
- `docs/plan/tasks/T11c-add-local-safety-and-disconnected-autonomy-policy.md`
- `docs/plan/decisions/T11c/DECISIONS.md`

Reads (context only):
- `src/control/`
- `src/estimation/`
- `contracts/interfaces/`
- `host/rrv2/control/`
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

Goal: Supervise local exploration with sensor freshness, cliff/obstacle checks, wheel faults, and independent controller leases. Define disconnected behavior per mode and shared-space authority.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Existing motor watchdog stops expired remote commands but local exploration does not exist. Front-only sensing makes arbitrary reverse travel unsafe; a disconnected coordinated robot cannot assume reservations persist.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test host loss while manual, local exploration, and reserved-path following; only explicitly authorized local mode may continue.
- Test stale sensors, wheel stall, cliff, controller crash, and expired reservation authority.
- Provide stopping-distance and physical cliff-validation procedures without claiming their results.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T11c` succeeds; handoff and task-scoped decision notes are committed.

Tags: human-in-loop behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T11c-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Physical outcomes remain unvalidated; tooling and procedures only.
- Branch state: `task/T11c` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.

## Integrator Q017 provider request

REQ-T11c-1: Actual app has no local-controller loop/start caller and network loss currently invokes unconditional stop. Existing T21d M18 supplies exact optional local lifecycle/explicit USB LOCAL START/STOP and distinct transport retirement provider (see its authoritative maintenance section). T11c owns actual bounded safety/mode/lease implementation and existing schema-derived safety projection, and must exercise actual accepted callers. No configuration activation or reconnect starts local mode. Inactive task remains blocked until accepted provider SHA; no T11c branch/worktree has been created. No acceptance waived or new card. Physical stopping/cliff outcomes pending.

## M18 accepted provider resolution

Accepted M18 merge **6ae61f7e2f890b40858d9eaa9ace0bf12326376b** supplies the actual optional app/USB/local-loop and distinct transport-retirement provider, with root2949/all12/+2/ownership12. REQ-T11c-1 / Q017 composition is resolved; actual safety remains T11c. The serialized T10a network hold is released; its M17 radio projection and existing exact header-emission grant remain accepted. Work only this card's Owns after explicit assignment/rebase; use contracts/interfaces/control.md and transport.md for exact APIs. No automatic local start or replay implementation is granted. Physical outcomes remain pending.
