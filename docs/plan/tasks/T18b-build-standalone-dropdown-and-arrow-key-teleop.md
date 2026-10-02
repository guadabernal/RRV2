# T18b – Build standalone dropdown and arrow-key teleop

Status: ready | Lane: control | Branch: task/T18b
Depends on: T18a
Original task: 18

Owns (may edit):
- `host/rrv2/clients/teleop/**`
- `host/tests/control/test_teleop.py`
- `docs/control/**`
- `docs/plan/tasks/T18b-build-standalone-dropdown-and-arrow-key-teleop.md`
- `docs/plan/decisions/T18b/DECISIONS.md`

Reads (context only):
- `contracts/interfaces/`
- `host/rrv2/api/`
- `host/rrv2/clients/teleop/`
- `docs/control/`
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

Goal: Create a separately launched manual-control window with robot selection, ownership state, bounded speed, and arrow-key motion. Use only the fleet client API and control exactly one robot at a time.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- STATUS.md says earlier manual WASD UI was removed. The existing Tk dashboard has a queue/thread adapter but does not supply independent manual ownership.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add input-state tests for simultaneous arrows, auto-repeat, release, focus loss, close, and stale client heartbeat.
- Test robot switch stops/releases the old owner before enabling the next.
- Integration tests verify mapping/recording remain subscribed and other robots remain unaffected; document manual visual QA.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T18b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T18b-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T18b` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.

## Integrator preflight before assignment

Use accepted T18a's public remote Client only: Tk main thread and one asynchronous I/O owner, bounded latest-intent/status transfer, no FleetServer import or robot socket. Selection is not arming. Capture selected robot/current connection generation and Grant; start stopped, require explicit arm, never implicit takeover or reconnect rearm.

The UI's own pulse must expire motion/renewal independently of the API client's automatic heartbeat, so a frozen Tk thread cannot leave the background worker driving. Keep one motion operation in flight and replace old intent rather than queue commands. T11c can clip a requested300ms motion lease to the original pose acquisition plus100ms checked horizon, or less with age/configuration. Choose a suitable bounded attempted cadence and show failures; never promise smooth motion over stalled links. Front-only reverse/pivot may be rejected.

Release/focus loss/switch/close latch stopped state, clear keys and fence delayed completions. Robot switch must finish old STOP/release before enabling a new owner; cleanup uncertainty remains disarmed. Repeated presses are idempotent; handle platform release/press auto-repeat without retaining a genuinely released key. Test opposing/simultaneous arrows, delayed acquire/drive/renew, frozen UI with live API heartbeat, stale replacement, one in-flight operation/no backlog, and actual endpoint/runtime independence of other robots plus mapping/recording. Live Tk visual QA remains explicitly pending unless actually performed. No outside-path prerequisite was demonstrated by this read-only review.
