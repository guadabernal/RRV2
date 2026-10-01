# T02k – Bind host session policy adapters

Status: in-progress | Lane: foundation | Branch: task/T02k
Depends on: T02j
Original task: 2

Owns (may edit):
- `host/rrv2/protocol/session.py`
- `host/rrv2/protocol/features.py`
- `host/rrv2/protocol/__init__.py`
- `host/rrv2/transport/server.py`
- `host/rrv2/registry/sessions.py`
- `host/rrv2/runtime/**`
- `host/rrv2/control/mission.py`
- `host/rrv2/estimation/state.py`
- `host/rrv2/mapping/state.py`
- `host/rrv2/navigation/service.py`
- `host/tests/foundation/**`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02k-bind-host-session-policy-adapters.md`
- `docs/plan/decisions/T02k/DECISIONS.md`

Reads (context only):
- `docs/plan/ROADMAP.md`
- `docs/plan/DECISIONS.md`
- `docs/plan/INTEGRATION.md`
- `docs/plan/BOUNDARIES.md`
- `docs/plan/SOURCE-MAP.md`
- `contracts/interfaces/gate-adapters.md`
- `contracts/interfaces/types.md`
- `contracts/interfaces/sensors.md`
- `contracts/interfaces/estimation.md`
- `contracts/interfaces/diagnostics.md`
- `contracts/protocol/fleet-v2.md`

Must not edit:
- AGENTS.md
- docs/plan/ROADMAP.md
- docs/plan/DECISIONS.md
- docs/plan/INTEGRATION.md
- scripts/agent/**
- .codex/**
- contracts/**
- include/robot_local.h
- configs/fleet.local.json
- Other task cards/inboxes and any paths outside Owns. Request amendments before outside edits.

Goal: Route host framing and lifecycle effects through the protocol-owned per-session policy and bind typed feature routing to the explicit domain owners. The default preserves v1 bytes, validation, timing and side effects; T21b later implements negotiation entirely inside its protocol ownership.

Baseline findings (source references frozen at accepted T02i `a13a7d3b2a38ad62d6e3f9a36b1ea2c7ae41ec72`; historical baseline `c40581c`):
- host/rrv2/protocol/types.py:1 contains Revision/Result/JSON only; no native types.h exists. gate-adapters.md requires common typed request/event/sample records, so private domain substitutes would conflict.
- host/rrv2/transport/server.py:57 directly encodes Packet and accept uses legacy read_packet; runtime/control split controller start and WELCOME ACK CONFIG/resume effects. T21b does not own these callers.
- src/network/fleet_network.cpp:23 fixes RX to76bytes; receive:86 accepts only v1 command lengths37/39/50. TX is8192bytes with retained partial-write offset. These defaults are compatibility obligations, not proposed fixes.
- REQ-T02j-1/2 found a 900–1400-line combined implementation. Split vocabulary, host executor and native executor serially; every original criterion remains required before T02g.

Acceptance criteria:
- Implement Python create_policy(credentials) and default SessionPolicy against gate-adapters.md, using T02j shared records. Bind begin/received/tick/close, selected header/decode/encode and bounded ordered dispositions in the actual host transport/runtime. Preserve v1 read2s/1s, drain200ms, close300ms, identity/replay checks, authentication and existing successful dispatch ordering.
- Keep credential callbacks private; authenticate before registry replacement, protocol transition or start/resume. Sealed send frames never reach exposed contexts, subscriptions, exceptions or recordings. Add explicit defer/resume of controller creation and WELCOME-ACK CONFIG/sensor/exploration effects, with inert legacy defaults.
- Bind typed received events to control, estimator, mapper, navigation and bounded health subscribers/recorder through their specified narrow callbacks. STATE estimate goes to mapping with the same sample; ToF gets a detached estimate or None. Outbound typed requests/completions use protocol encoding and captured-session fencing; no sockets or broad Session cross domain boundaries.
- Use real transport/runtime fake-policy tests for bounded sends/drain barriers, deferred start/ACK, explicit selected version, failed action stop/close before any later resume, close cleanup, fragmented/coalesced/truncated/oversize frames, wrong identity/session and stale asynchronous completions. Rejected authentication reaches no feature owner; config/authority/reservation reaches exactly one correct owner.
- Prove T21b can implement host negotiation inside its existing protocol Owns without a mandatory transport/runtime patch. Keep default v1 bytes/timeouts/behavior and extraction characterizations unchanged; new handlers return unsupported/None until their behavior cards. Never accept an unreachable adapter or silently weaken existing tests.
- Update SOURCE-MAP and complete handoff/decision notes. Run exact full host pytest and all twelve firmware builds in AGENTS.md; `scripts/agent/check-ownership.sh T02k` must pass. Record meaningful new tests and request resolution SHAs; no physical validation claims.

Tags: extraction no-behavior-change foundation-scaffolding

Session boundary:
- One serial foundation worker/card/worktree at a time. No parallel lanes before T02g. Approximately600 production changed lines/1200 relevant source lines are split triggers, excluding mechanical moves/fixtures. Stop affected work with a concrete request if more scope or outside paths are required.

## Blocked / Requests

- None at creation. This card is the approved serial split of REQ-T02j-2; request exact paths/owner/interface/acceptance/dependency impact before expanding scope.

## Handoff Notes

- Done: Integrator created bounded serial prerequisite; no implementation started.
- Next: Wait for dependencies done on main and exclusive assignment, then implement this card only.
- Gotchas: Preserve default v1 behavior; typed scaffolding is not feature activation or physical validation.
- Branch state: Created `task/T02k` from main `12c9d006e2e55cf11b92ebb39bba30ceddf0040e` at `/Users/gbernal/dev/RRV2-T02k`. Start commit contains coordination only; no implementation yet.
