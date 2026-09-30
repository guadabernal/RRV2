# T21a – Define fleet version capabilities and service contracts

Status: ready | Lane: foundation | Branch: task/T21a
Depends on: T03a
Original task: 21

Owns (may edit):
- `contracts/protocol/**`
- `contracts/interfaces/**`
- `include/protocol/**`
- `include/fleet_wire.h`
- `host/fleet_protocol.py`
- `host/rrv2/protocol/**`
- `host/tests/contracts/**`
- `host/tests/fixtures/wire/**`
- `host/tests/fleet_wire_test.cpp`
- `docs/FLEET_PROTOCOL.md`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T21a-define-fleet-version-capabilities-and-service-contracts.md`
- `docs/plan/decisions/T21a/DECISIONS.md`

Reads (context only):
- `include/fleet_wire.h`
- `host/fleet_protocol.py`
- `docs/FLEET_PROTOCOL.md`
- `host/fleet_server.py:155`
- `src/fleet_network.cpp:71`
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

Goal: Freeze the version/capability, boot/session identity, config transaction, command authority, health, measurement, map, and service-interface contracts needed by the lanes. Add codecs and golden vectors without enabling new behavior on existing v1 links.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Fleet v1 uses a 26-byte header, 4096-byte payload bound, per-connect session, 350 ms maximum lease, and 500 ms maximum motion age. Commands echo last STATE uptime; v1 has no boot identity or camera capability.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add Python/C++ golden-vector tests, malformed/oversize tests, and documented unsupported-version behavior.
- Specify authoritative IDs, time domains, freshness, sequence/wrap rules, authority epochs, config ACK hashes, and message queue/drop classes.
- Materialize the named interface documents in BOUNDARIES.md; distinguish wire types from in-process types and document factories/callback ownership.
- Specify callable interfaces for local safety/sensors, estimator, coordinator, map storage/query, camera health, and host clients; preserve v1 bytes/default behavior.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T21a` succeeds; handoff and task-scoped decision notes are committed.

Tags: protocol-change contract-only

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T21a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T21a` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
