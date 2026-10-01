# T02l – Define native session policy and owned action storage

Status: in-progress | Lane: foundation | Branch: task/T02l
Depends on: T02k
Original task: 2

Owns (may edit):
- `include/protocol/session.h`
- `include/protocol/features.h`
- `contracts/interfaces/types.md`
- `contracts/interfaces/gate-adapters.md`
- `host/tests/foundation/**`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02l-bind-firmware-session-policy-adapters.md`
- `docs/plan/decisions/T02l/DECISIONS.md`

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
- contracts/** except the two exact interface documents in Owns
- include/robot_local.h
- configs/fleet.local.json
- Other task cards/inboxes and any paths outside Owns. Request amendments before outside edits.

Goal: Define the inert header-only native SessionPolicy and fixed-capacity deep-owned action/reply storage before the real caller binding. Verify these independently without changing running firmware; T02m must prove actual network/application reachability before T02g. Keep credentials private and establish the explicit bounded configuration projection needed by native policy.

Baseline findings (source references frozen at accepted T02i `a13a7d3b2a38ad62d6e3f9a36b1ea2c7ae41ec72`; historical baseline `c40581c`):
- host/rrv2/protocol/types.py:1 contains Revision/Result/JSON only; no native types.h exists. gate-adapters.md requires common typed request/event/sample records, so private domain substitutes would conflict.
- host/rrv2/transport/server.py:57 directly encodes Packet and accept uses legacy read_packet; runtime/control split controller start and WELCOME ACK CONFIG/resume effects. T21b does not own these callers.
- src/network/fleet_network.cpp:23 fixes RX to76bytes; receive:86 accepts only v1 command lengths37/39/50. TX is8192bytes with retained partial-write offset. These defaults are compatibility obligations, not proposed fixes.
- REQ-T02j-1/2 found a 900–1400-line combined implementation. Split vocabulary, host executor and native executor serially; every original criterion remains required before T02g.

Acceptance criteria:
- Implement header-only C++ SessionPolicy/CredentialHooks/ProtocolContext using T02j records and gate-adapters.md. Expose selected receive capacity/header/decode/encode, begin/received/tick/close, version selection, feature binding and typed dispatch/event/measurement operations. Defaults remain v1, RX76, command lengths37/39/50, empty legacy dispositions and unsupported typed operations. No runtime caller changes or negotiation activation.
- Provide fixed-capacity deep-owned storage for <=8 actions/replies and <=4096 full encoded bytes; copy/rebase every borrowed Frame payload, Sample stream/payload, reservation path/zone and diagnostic metric view. Forbid unsafe container copy/move; reject invalid/oversize admission atomically and clear sensitive storage on release. Test producer poisoning/reuse, all union alternatives, exact bounds, allocation traps and object/stack budgets.
- Define protocol::PolicyConfig in the shared native feature header as a bounded protocol-only projection: robot_id, Revision, ConfigReadiness and connect_timeout_ms (100..60000). ProtocolContext.config is optional by-value PolicyConfig; this is not a full device configuration or activation proof. ConfigReadiness names mirror types.md; active requires nonzero matching robot/revision/hash, unknown remains absent. Add a read_config callback to native FeatureHooks (default false, output unchanged); existing read_revision retains its exact role. T02m binds this to a control-owned inert readPolicyConfig output callback. No defaults or readiness are invented from schema validity.
- Document this explicit projection in types.md and gate-adapters.md, including that full resolved device fields remain owned by configuration/control and future expansion uses contracts. Context connect budget takes the validated projection's value when present, otherwise an explicitly labelled 5000ms policy fallback; this never changes legacy runtime deadlines. Credential layout selection remains protocol-owned so future codecs need no network edits.
- Native fake-hook/unit tests demonstrate credential privacy, selected-version rejection, context/config validation, unsupported defaults, unchanged v1 encoding and atomic borrowed-output failure semantics. Preserve all existing extraction characterizations. No statement of actual network binding is valid until T02m real-caller tests pass.
- Update SOURCE-MAP and task handoff/decision notes. Run the exact full host pytest, all twelve firmware builds and scripts/agent/check-ownership.sh T02l; report precise results and request resolution SHA. No physical validation claims.

Tags: extraction no-behavior-change foundation-scaffolding

Session boundary:
- One serial foundation worker/card/worktree at a time. No parallel lanes before T02g. Approximately600 production changed lines/1200 relevant source lines are split triggers, excluding mechanical moves/fixtures. Stop affected work with a concrete request if more scope or outside paths are required.

## Blocked / Requests

- None at creation. This card was narrowed by REQ-T02l-1; cumulative native caller criteria move intact to T02m; request exact paths/owner/interface/acceptance/dependency impact before expanding scope.

## Handoff Notes

- Done: Integrator created bounded serial prerequisite; no implementation started.
- Next: Wait for dependencies done on main and exclusive assignment, then implement this card only.
- Gotchas: Preserve default v1 behavior; typed scaffolding is not feature activation or physical validation.
- Branch state: Created `task/T02l` from main `241af111051cc5ccfe312f3a02ca23c678966789` at `/Users/gbernal/dev/RRV2-T02l`. Start commit contains coordination only; no implementation yet.
