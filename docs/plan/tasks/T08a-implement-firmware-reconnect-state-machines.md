# T08a – Implement firmware reconnect state machines

Status: ready | Lane: network | Branch: task/T08a
Depends on: T07b
Original task: 8

Owns (may edit):
- `src/network/**`
- `include/network/**`
- `host/tests/network/test_reconnect_policy.py`
- `host/tests/network/reconnect_harness.cpp`
- `host/tests/network/diagnostics_harness.cpp`
- `host/tests/network/liveness_harness.cpp`
- `docs/plan/tasks/T08a-implement-firmware-reconnect-state-machines.md`
- `docs/plan/decisions/T08a/DECISIONS.md`

Reads (context only):
- `src/network/`
- `contracts/protocol/`
- `contracts/interfaces/`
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

Goal: Separate Wi-Fi and TCP retry ownership with capped exponential backoff and jitter. Publish boot identity independently of reconnect session identity.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original disconnect uses a fixed 2 s retry; WiFi.setAutoReconnect(true) delegates radio retries. TCP failure already avoids explicit Wi-Fi teardown and that separation must remain.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add seeded retry tests for distribution, cap/reset, AP missing, IP restored, and TCP refused.
- Prove only one radio retry owner exists and old sockets close before new attempts.
- Test reconnect changes session ID while reboot changes boot ID.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T08a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T08a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T08a` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.

## Integrator pre-assignment compatibility audit

- Read-only owner audit found exact historical fixed2s retry assertions in diagnostics_harness.cpp:126,145,203,227,231–232 and liveness_harness.cpp:115,197. These two existing network-owned harnesses are additionally granted only for retry timing assertions/setup required by this card. Preserve diagnostics causes/identities/STOP counts, all liveness and motion deadlines, and session/boot invariants. New retry policy must independently prove exact seeded distribution/cap/reset/attempt ownership; do not replace assertions with unchecked sleeps or remove reconnect evidence.
- Shared foundation native_network_binding.cpp:194,226,234,258,261 advances2s before later work, but a first bounded retry may already satisfy these scenarios. Reproduce against actual chosen policy before requesting any contracts migration; these paths remain read-only. Existing test_native_network_binding.py SDK supplies deterministic esp_random, WiFi state/events, begin and setAutoReconnect(bool); no SDK blocker or wire identity change was demonstrated.
- This amendment grants ownership for future assignment only. T07b must first be independently accepted; no T08a implementation has started and no new prerequisite card is created.
