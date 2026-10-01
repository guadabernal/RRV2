# T07a – Separate firmware transport and command deadlines

Status: in-progress | Lane: network | Branch: task/T07a
Depends on: T06b, T21b
Original task: 7

Owns (may edit):
- `src/network/**`
- `include/network/**`
- `host/tests/network/test_firmware_liveness.py`
- `host/tests/network/liveness_harness.cpp`
- `host/tests/network/diagnostics_harness.cpp`
- `docs/plan/tasks/T07a-separate-firmware-transport-and-command-deadlines.md`
- `docs/plan/decisions/T07a/DECISIONS.md`

Reads (context only):
- `src/network/`
- `contracts/protocol/`
- `include/protocol/`
- `docs/network/`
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

Goal: Implement distinct connect, handshake, send-progress, and peer-liveness timers using the agreed settings. Leave motion leases and stale-command rejection short.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original fleet_network.cpp:193 uses 1 s TCP connect; :198 uses 2 s welcome from connectionAt; :217 disconnects after 1.5 s queue age. Motor leases max at 350 ms and commands expire at 500 ms.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- REQ-T07a-1 grants only deadline compatibility branches in prior diagnostics_harness.cpp; preserve all other27 scenarios/assertions. Shared native_network_binding.cpp compatibility must land independently through T21c before activation. The explicit version marker retains exact legacy/new expectations and rejects unknown versions.
- Use bounded network-owned settings: defaults5s connect, independent5s handshake,5s no-send-progress and10s peer silence; honor existing active connect_timeout_ms projection. Document which settings are actually applied; JSON write_timeout_ms is not implicitly peer death, and unprojected JSON fields must not be claimed active.
- Add fake-clock tests for progress during a long transfer, 3 s latency spikes, and genuine 5-10 s silence thresholds.
- Any valid inbound packet counts as link activity without renewing motor authority.
- Test independent handshake timing, timer wraparound, and supplementary TCP keepalive setup.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T07a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T07a-1 | target owner: integrator/contracts | required exact paths: `host/tests/foundation/native_network_binding.cpp` and `host/tests/network/diagnostics_harness.cpp` | resolved. These existing characterizations assert the original 1000 ms connect, 2000 ms WELCOME and 1500 ms total queue-age cutoffs that T07a explicitly replaces. Grant only their deadline compatibility branches; preserve all other ordering, identity, bounded-storage, diagnostics, reconnect and policy-budget assertions. Proposed network-owned marker `RRV2_NETWORK_DEADLINES_VERSION=1`: absent selects exact legacy constants; version 1 selects explicit 5000 ms no-progress / 5000 ms independent handshake / configured connect edges, with unknown versions rejected. The foundation fake already returns a 4567 ms PolicyConfig connect budget, so its new handshake assertion uses exactly 4567 ms; its deferred negotiation keeps that existing exact budget. Diagnostics harness uses fallback 5000 ms, checks alive at the edge and disconnected one millisecond later, and retains 2000 ms reconnect delay relative to the new failure instant. Compatibility must pass main independently before behavior activation, preserving all 22 binding and 27 diagnostics scenarios. No production shared contract change or dependency cycle; this is compatibility within the same assigned T07a card. Resolution commit: `4cbb85125a25d3e9c6b50d90708d63ead4655d7a` (T21c shared provider); exact diagnostics harness grant was already on main. All other shared fixture paths remain read-only.

## Handoff Notes

- Done: Implemented distinct 5000 ms connect, independent 5000 ms handshake, 5000 ms send-no-progress and 10000 ms peer-silence defaults. Existing valid matching native connect_timeout_ms is snapshotted separately for connect and handshake. Positive send progress and complete authenticated current-identity newly sequenced input renew only their respective link timers. Phase expiry precedes late connect/WELCOME admission and negotiated drain resume. Added supplementary TCP keepalive, a peer_timeout diagnostic, exact versioned diagnostics fixture branches and 44 sanitizer-backed fake-clock scenarios. Existing focused binding/diagnostics/negotiated callers: 65 passed; new liveness: 44 passed. Coordination: 30 passed; initial ownership check passed. Locked isolated Python 3.12.13 environment installed with `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups`; Node v26.5.0 available.
- Next: Full exact host regression and all twelve dummy-credential firmware builds are running; inspect exit status and final counts, then commit final review handoff and explicitly quiesce. Integrator alone performs final review/rebase/gates/merge.
- Gotchas: Existing motor lease350 ms and command-age500 ms limits stay unchanged. Authenticated newly sequenced v2 domain rejection is link activity, never motion/owner approval; replay, partial framing and failed legacy guard/auth checks are not activity. Native protocol's exclusive negotiation deadline is preserved; legacy network deadlines retain alive-at-edge/expire-one-millisecond-later comparisons. JSON write_timeout_ms and transport_idle_ms are not native projections and do not override these network defaults. Optional future native projection is recorded in T07a-D4 for QUESTIONS.md, not a required new prerequisite. Private header absence was checked before builds; no secrets or hardware action. Branch-local plan validation reports only expected T07a ROADMAP/card status mismatch.
- Branch state: `task/T07a` in `/Users/gbernal/dev/RRV2-T07a`, base main `4f20ec24133bcc0ba92bd70c4c13920b643622f0`; source checkpoint pending this implementation commit. REQ-T07a-1 resolved at `4cbb85125a25d3e9c6b50d90708d63ead4655d7a`; no outstanding requests. Only listed owned source, tests, inbox and card changes; ignored local environment/build outputs remain local. Full host/build logs are `/tmp/T07a-pytest.log` and `/tmp/T07a-builds.log`.

## Integrator provider resolution and resume

REQ-T07a-1 resolved by T21c merge `4cbb85125a25d3e9c6b50d90708d63ead4655d7a` on main. Existing retained branch rebased on main4f20ec2; resume original full acceptance in this worktree. No new card or ownership expansion.
