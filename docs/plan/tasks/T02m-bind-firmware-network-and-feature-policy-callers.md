# T02m – Bind firmware network and feature policy callers

Status: in-progress | Lane: foundation | Branch: task/T02m
Depends on: T02l
Original task: 2

Owns (may edit):
- `include/protocol/session.h`
- `include/protocol/features.h`
- `src/network/fleet_network.cpp`
- `include/network/fleet_network.h`
- `src/app/runtime.cpp`
- `include/control/service.h`
- `src/control/service.cpp`
- `include/navigation/service.h`
- `src/navigation/service.cpp`
- `include/sensors/service.h`
- `src/sensors/service.cpp`
- `host/tests/foundation/**`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02m-bind-firmware-network-and-feature-policy-callers.md`
- `docs/plan/decisions/T02m/DECISIONS.md`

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

Goal: Route firmware framing, queue formation and ordered lifecycle effects through a protocol-owned session policy and bind application feature/sample callbacks. Defaults preserve v1 CommandGuard, bytes, receive capacity, timing and motor effects; T21b later activates negotiated behavior.

Baseline findings (source references frozen at accepted T02i `a13a7d3b2a38ad62d6e3f9a36b1ea2c7ae41ec72`; historical baseline `c40581c`):
- host/rrv2/protocol/types.py:1 contains Revision/Result/JSON only; no native types.h exists. gate-adapters.md requires common typed request/event/sample records, so private domain substitutes would conflict.
- host/rrv2/transport/server.py:57 directly encodes Packet and accept uses legacy read_packet; runtime/control split controller start and WELCOME ACK CONFIG/resume effects. T21b does not own these callers.
- src/network/fleet_network.cpp:23 fixes RX to76bytes; receive:86 accepts only v1 command lengths37/39/50. TX is8192bytes with retained partial-write offset. These defaults are compatibility obligations, not proposed fixes.
- REQ-T02j-1/2 found a 900–1400-line combined implementation. Split vocabulary, host executor and native executor serially; every original criterion remains required before T02g.

Acceptance criteria:
- Use T02l header-only SessionPolicy/CredentialHooks and bounded owned actions; refine only the existing policy seam if required by real callers. Bind begin/receive/tick/close and selected capacity/header/decode/encode into real firmware network code. Default v1 receive capacity remains76bytes, TX8192bytes, command lengths37/39/50 and all CommandGuard/token/replay results remain unchanged.
- Copy borrowed frame/event/payload backing content into bounded owned storage before deferral, producer reuse or drain barriers; test poisoned/reused producer storage after admission. Execute actions in order across native partial writes: sends must drain before version switch/resume, failure stops/closes and suppresses later actions. Policy state—not an untrusted byte—selects parser version and bounded capacity. Preserve existing coalescing, queue overflow/drop rules, retry/read/control deadlines, ACK ordering and motor callbacks.
- Add optional application-lifetime FeatureHooks binding while retaining existing fleetBegin compatibility. Config/authority/motion reach only control, reservations only navigation. Bind readRevision/captureState/sampleStamp and outbound typed completions to the protocol owner; defaults unsupported/false preserve v1 effects. No fabricated sample stamp: metadata lookup is for the exact emitted acquisition and absent metadata cannot masquerade as valid v2.
- Use real native network/application caller tests with fake policies/services and SDK to verify dispatch reachability, rejected authentication reaches no owner, identity/session fences, ordered partial-write barriers and teardown, explicit parser selection, fragmented/coalesced/truncated/oversize input and coherent sample metadata. Preserve all existing extraction characterizations and use allocation/stack budget assertions for bounded callback storage.
- Keep secret-bearing auth/seal frames private and expose only typed redacted contexts/events. Prove T21b can later implement native selection/negotiation within its existing protocol Owns; no v2 advertisement, config transaction persistence, authority behavior or algorithm activation in this card.
- Update SOURCE-MAP and complete handoff/decision notes. Run exact full host pytest and all twelve firmware builds in AGENTS.md; `scripts/agent/check-ownership.sh T02m` must pass. Record meaningful new tests and request resolution SHAs; no physical validation claims.

Tags: extraction no-behavior-change foundation-scaffolding

Session boundary:
- One serial foundation worker/card/worktree at a time. No parallel lanes before T02g. Approximately600 production changed lines/1200 relevant source lines are split triggers, excluding mechanical moves/fixtures. Stop affected work with a concrete request if more scope or outside paths are required.

## Blocked / Requests

- Created by REQ-T02l-1 serial split. All original native caller acceptance remains here; policy/storage prerequisite is T02l. No unresolved request at creation.

## Handoff Notes

- Done: Integrator created bounded serial prerequisite; no implementation started.
- Next: Wait for dependencies done on main and exclusive assignment, then implement this card only.
- Gotchas: Preserve default v1 behavior; typed scaffolding is not feature activation or physical validation.
- Branch state: Created `task/T02m` from main `c53aab35bcc8b2427a70ae3088648c4b25775e79` at `/Users/gbernal/dev/RRV2-T02m`. Start commit contains coordination only; no implementation yet.
