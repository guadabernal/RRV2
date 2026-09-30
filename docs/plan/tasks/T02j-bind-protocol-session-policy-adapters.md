# T02j – Define bounded protocol feature vocabulary

Status: in-progress | Lane: foundation | Branch: task/T02j
Depends on: T02i
Original task: 2

Owns (may edit):
- `host/rrv2/protocol/types.py`
- `host/rrv2/protocol/features.py`
- `include/protocol/types.h`
- `include/protocol/features.h`
- `contracts/interfaces/types.md`
- `host/tests/foundation/**`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02j-bind-protocol-session-policy-adapters.md`
- `docs/plan/decisions/T02j/DECISIONS.md`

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
- contracts/** except contracts/interfaces/types.md for namespace mapping only; no semantic redesign.
- include/robot_local.h
- configs/fleet.local.json
- Other task cards/inboxes and any paths outside Owns. Request amendments before outside edits.

Goal: Define the shared bounded values and callback vocabulary required by the T21a protocol policy contract in Python and C++. This is inert type scaffolding only; real host and firmware caller binding belongs to T02k and T02l, and live negotiation remains T21b.

Baseline findings (source references frozen at accepted T02i `a13a7d3b2a38ad62d6e3f9a36b1ea2c7ae41ec72`; historical baseline `c40581c`):
- host/rrv2/protocol/types.py:1 contains Revision/Result/JSON only; no native types.h exists. gate-adapters.md requires common typed request/event/sample records, so private domain substitutes would conflict.
- host/rrv2/transport/server.py:57 directly encodes Packet and accept uses legacy read_packet; runtime/control split controller start and WELCOME ACK CONFIG/resume effects. T21b does not own these callers.
- src/network/fleet_network.cpp:23 fixes RX to76bytes; receive:86 accepts only v1 command lengths37/39/50. TX is8192bytes with retained partial-write offset. These defaults are compatibility obligations, not proposed fixes.
- REQ-T02j-1/2 found a 900–1400-line combined implementation. Split vocabulary, host executor and native executor serially; every original criterion remains required before T02g.

Acceptance criteria:
- Implement shared Identity/LegacyIdentity, Revision/Result, Stamp, Pose2, Velocity and Submit primitives in the canonical protocol types modules; reuse existing Python Revision/Result identity. Define only the required closed FeatureRequest/FeatureEvent records, Sample/Estimate, SampleStamp/StateSample, FeatureHooks and bounded reply/disposition values from gate-adapters.md. Document exact namespaces in types.md without redesigning semantic contracts.
- Use immutable detached Python records with strict scalar domains (bool excluded for integers), finite numeric data, closed tags, subtype-unused fields, identity/revision checks and documented payload/string/collection limits. Native equivalents use explicit lengths and caller-owned fixed storage/borrowed call-lifetime views; no dynamic allocation, hidden large stack arrays or socket/runtime/GUI dependency.
- Enforce max8 reply/actions and4096 combined encoded-byte budgets without claiming queue admission means active/persisted. Test overflow/invalid union/oversize/cycle or nonfinite inputs and failed publication leaves outputs unchanged. Borrowed native data may not outlive its callback; async callers must copy within their own budgets.
- Include STATE in Sample.kind per the approved sensors.md clarification: sensor_id0 in the state stream namespace and exact legacy STATE payload under the common stamp. Test state/tof/imu identity and metadata without inventing acquisition IDs, timestamps, calibration or readiness.
- Add Python and separately compiled native tests for shared vocabulary bounds, immutable detachment, consistent identity/revision use, fixed-capacity failure and allocation-free native values. Do not implement parser selection, network/domain wiring, negotiation, authority, config persistence or future algorithms. Declaration-only work is sufficient only for this vocabulary card, never for T02k/T02l or the gate.
- Update SOURCE-MAP and complete handoff/decision notes. Run exact full host pytest and all twelve firmware builds in AGENTS.md; `scripts/agent/check-ownership.sh T02j` must pass. Record meaningful new tests and request resolution SHAs; no physical validation claims.

Tags: extraction no-behavior-change foundation-scaffolding

Session boundary:
- One serial foundation worker/card/worktree at a time. No parallel lanes before T02g. Approximately600 production changed lines/1200 relevant source lines are split triggers, excluding mechanical moves/fixtures. Stop affected work with a concrete request if more scope or outside paths are required.

## Blocked / Requests

- No unresolved request at creation. This card resolves a missing Phase 0 seam identified by T21a. New requests use REQ-T02j-N with exact paths, owner, interface, reason, acceptance and dependency impact.

## Handoff Notes

- Done: Integrator created this bounded prerequisite after the T21a adapter audit; no implementation started.
- Next: Wait for dependencies to be done on main and exclusive assignment, then implement only this card.
- Gotchas: Defaults must preserve behavior; later feature ownership is not permission to activate those features here.
- Branch state: Created `task/T02j` from main `2ad1487b8d93726b9ffabcfbbad1f53bebec4a91` at `/Users/gbernal/dev/RRV2-T02j`. Start commit contains coordination only; no implementation yet.
