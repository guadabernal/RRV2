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

- REQ-T02l-1 — Native ownership/executor sizing split (resolved on main `fcc6dcfd4e72455376f0dcabb353a46174bdfe3c`).
  - Target owner: integrator for serial foundation allocation; contracts/foundation for shared native interfaces.
  - Audit: current directly affected production surface is 1155 lines across the assigned existing files; session/control-service files do not yet exist. A readable implementation needs approximately 150–190 lines of policy/credentials/context, 130–180 lines of deep-owned bounded action/event storage, 260–330 lines of real network executor/framing/typed completion/measurement binding, and 60–80 lines of application/domain hooks: 600–780 production lines before validation refinements. Tests additionally need separate real-network SDK and app-caller harnesses. Borrowed Frame payloads, Sample payload/stream, reservation path/zones, and diagnostic metrics must all survive producer reuse and drain barriers.
  - Proposed split: narrow T02l to the independently verifiable header-only policy and bounded native ownership primitives in `include/protocol/session.h`, `include/protocol/features.h`, foundation native tests, SOURCE-MAP, and its task/inbox. Add serial T02m after T02l for the existing network/app/domain paths from this card, foundation caller tests, SOURCE-MAP and a new task/inbox; T02g depends on T02m. The policy/storage card must expose the complete callable surface needed by T02m, without enabling negotiation or changing running firmware.
  - Proposed interface: `SessionPolicy(CredentialHooks)`, selected RX capacity/header/decode/encode, begin/received/tick/close, validated version selection, typed dispatch/event/measurement encoding and feature binding; fixed-capacity deep-copy storage for <=8 actions or replies and <=4096 encoded bytes. Ownership copies rebase every pointee, forbid copying/moving their own internal-pointer containers accidentally, and clear sensitive data on release. Policy header retains credential-layout selection, so T21b can extend auth/seal without network edits. ProtocolContext exposes detached identity/auth/stopped/time/connect-budget/config/capabilities without secrets. The audit must settle the currently absent native ConfigSnapshot representation using the bounded parsed-device equivalent allowed by types.md, within a contracts-owned header.
  - Acceptance: T02l native unit tests poison/reuse producer buffers for all view-bearing unions, exercise exact bounds/atomic rejection, trap allocation, assert object/stack budgets, verify default v1 policy capacity76 and codecs, and verify default unsupported typed operations. T02m retains every current real network/app fake-policy, order/drain/failure, identity/auth/session, coherent/exact metadata, default ABI/guard/cadence, full regression and twelve-build requirement. Neither card declares the cumulative seam complete before T02m real-caller verification; no acceptance is dropped.
  - Reason: independently testable storage and policy form a coherent prerequisite, whereas combining those ownership proofs with network partial-write lifecycle and application routing exceeds the explicit split trigger and risks unreadable compression.
  - Dependency impact: serial foundation becomes T02k → T02l → T02m → T02g. All post-gate lanes remain blocked until T02g. No outside path edited. Resolution: main `fcc6dcfd4e72455376f0dcabb353a46174bdfe3c` narrows this card, adds T02m, and approves PolicyConfig and exact interface-document ownership.

## Handoff Notes

- Done: Read assigned rules/card/contracts and audited native scope. No production or test implementation. Committed REQ-T02l-1 proposes a serial policy/ownership prerequisite and native caller successor without dropping cumulative acceptance.
- Next: Implement narrowed policy/owned-storage criteria; T02m later binds real callers.
- Gotchas: Preserve default v1 RX76/TX8192, Guard STOP+ACK failures, exact legacy callback ABI and all deadlines. Frame/event publication currently copies records only. Native ConfigSnapshot has no concrete definition yet; use only an explicitly approved bounded contracts-owned equivalent.
- Branch state: `task/T02l`, worktree `/Users/gbernal/dev/RRV2-T02l`, base main `241af111051cc5ccfe312f3a02ca23c678966789`. Last implementation commit: none. Only this card and own decision inbox changed for the request; no intended untracked files. No tests/builds run: coordination/design request only. Author resumed after integrator rebase onto `fcc6dcfd4e72455376f0dcabb353a46174bdfe3c`; request resolved before implementation.
