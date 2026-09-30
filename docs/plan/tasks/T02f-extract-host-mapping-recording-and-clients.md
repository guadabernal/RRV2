# T02f – Extract host mapping recording and clients

Status: ready | Lane: foundation | Branch: task/T02f
Depends on: T02e
Original task: 2

Owns (may edit):
- `host/fleet_server.py`
- `host/fleet_map.py`
- `host/fleet_gui.py`
- `host/fleet_web.py`
- `host/fleet_sim.py`
- `host/rrv2/runtime/**`
- `host/rrv2/mapping/**`
- `host/rrv2/storage/**`
- `host/rrv2/api/**`
- `host/rrv2/clients/**`
- `host/rrv2/simulation/**`
- `host/tests/foundation/test_host_service_extraction.py`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02f-extract-host-mapping-recording-and-clients.md`
- `docs/plan/decisions/T02f/DECISIONS.md`

Reads (context only):
- `host/fleet_server.py:53`
- `host/fleet_server.py:268`
- `host/fleet_server.py:588`
- `host/fleet_server.py:631`
- `host/fleet_map.py`
- `host/fleet_gui.py:21`
- `host/fleet_web.py:107`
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

Goal: Move map, recorder, simulator, client, and launcher code to explicit owners and leave compatibility shims. Preserve synchronous execution in this extraction; worker isolation is assigned to storage, mapping, and network behavior tasks.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Recorder.write flushes every JSONL event; receive invokes LiveMap.add_frame directly; web map rendering is synchronous. GUI embeds server lifecycle and bench clients often create a second listener.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add launch/import characterization checks for headless, simulator, Tk wrapper, and web routes without operating hardware.
- Keep existing snapshot and capture formats unchanged.
- Document public service boundaries and preserve all existing command-line entry points.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T02f` succeeds; handoff and task-scoped decision notes are committed.

Tags: extraction no-behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T02f-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T02f` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
