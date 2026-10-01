# T09a – Implement firmware message-aware outgoing queues

Status: ready | Lane: network | Branch: task/T09a
Depends on: T08b
Original task: 9

Owns (may edit):
- `src/network/**`
- `include/network/**`
- `host/tests/network/test_tx_queue.py`
- `host/tests/network/queue_harness.cpp`
- `docs/plan/tasks/T09a-implement-firmware-message-aware-outgoing-queues.md`
- `docs/plan/decisions/T09a/DECISIONS.md`

Reads (context only):
- `src/network/`
- `contracts/protocol/`
- `contracts/interfaces/`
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

Goal: Replace the flat transmit buffer with bounded per-purpose records and reserved control capacity. Coalesce state and drop complete obsolete unsent measurements while preserving partially sent frames.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original fleet_network.cpp:42 appends into 8192 bytes, drops new TOF/IMU/LOG on overflow, and disconnects for STATE/ACK overflow; sent prefixes are not reclaimed until the entire buffer drains.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test partial send/EAGAIN, urgent ACK, full sensor queue, state coalescing, and reconnect cleanup with byte-exact decoding.
- Assert bounded bytes/records and visible acquisition gaps even when transmission sequencing stays contiguous.
- No arbitrary byte removal or replay of stale motor commands.
- Deliver bounded retained T06a diagnostics to the host through the existing redacted LOG channel (or an already approved equivalent preserving original identity), with event/loss identifiers, original boot/session, source/reason/detail/code and bounded metrics. Test reconnect replay, overflow reporting and slow links without recursive diagnostic logging or starvation of reserved control capacity. Current transport envelope identity must not replace historical event identity.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T09a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T09a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T09a` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
