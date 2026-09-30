# T02j – Bind protocol session policy adapters

Status: ready | Lane: foundation | Branch: task/T02j
Depends on: T02i
Original task: 2

Owns (may edit):
- `host/rrv2/protocol/session.py`
- `host/rrv2/protocol/__init__.py`
- `include/protocol/session.h`
- `include/protocol/features.h`
- `host/rrv2/protocol/features.py`
- `host/rrv2/transport/server.py`
- `host/rrv2/registry/sessions.py`
- `host/rrv2/runtime/**`
- `host/rrv2/control/mission.py`
- `host/rrv2/estimation/state.py`
- `host/rrv2/mapping/state.py`
- `src/app/runtime.cpp`
- `include/control/service.h`
- `src/control/service.cpp`
- `include/navigation/service.h`
- `src/navigation/service.cpp`
- `host/rrv2/navigation/service.py`
- `include/sensors/service.h`
- `src/sensors/service.cpp`
- `src/network/fleet_network.cpp`
- `include/network/fleet_network.h`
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
- Other task cards/decision inboxes and all paths outside Owns. Request contract amendments from the integrator; do not silently redesign T21a.

Goal: Route framing and lifecycle decisions through the protocol-owned per-session policy seam frozen by T21a. The default policy preserves v1 bytes, validation, timing and side effects; live negotiation remains T21b.

Baseline findings (current extraction snapshot `de7fd71`; historical baseline remains `c40581c`):
- At de7fd71, host/rrv2/transport/server.py:56 directly calls Packet.encode; lines75/90 directly call legacy read_packet. Runtime starts the controller during _started and WELCOME ACK can issue CONFIG, so a later negotiation policy needs reachable defer/resume hooks.
- At de7fd71, src/network/fleet_network.cpp:23 fixes rx to HEADER_SIZE + MAX_COMMAND (76 bytes); receive at line86 accepts only v1 command lengths37/39/50. T21b owns protocol files, not this caller. Receive capacity, selected framing, authenticated dispatch and queued frame formation need protocol-owned seams with legacy defaults.
- Current transport limits remain 2s first HELLO, 1s subsequent read, 200ms drain, 300ms close; firmware disconnect/retry/queue logic is unchanged by this refactor.

Acceptance criteria:
- Implement the T21a bounded typed FeatureHooks dispatch/read seam: config/authority/motion reach only control, measurement metadata reaches only its estimator/mapper owners, and firmware sample stamps refer to the exact emitted acquisition. Default handlers return unsupported/None without changing v1 effects; no fabricated timestamp/calibration/authority. Prove real caller reachability with fakes.
- Provide default host/C++ session policies matching gate-adapters.md, with explicit credential boundary, authenticated context, bounded dispositions and selected framing. Keep the existing v1 CommandGuard and all v1 malformed/replay handling unchanged.
- Wire begin/receive/tick/close, framing/capacity/encoding and ordered effects into real network/runtime paths. Preserve default read/write deadlines, frame limits, queue behavior, motor callbacks and ACK ordering; no v2 advertisement/negotiation enabled.
- Use injected fake policies to prove legacy start/ACK effects can be deferred, bounded sends/drain barriers occur in order, parser changes require explicit selected state, and failures stop/close before later actions. Exercise actual Python transport and native firmware adapters, not only pure policy methods.
- Test fragmented/coalesced input, truncated/oversize frames, wrong identity/session, partial writes and policy teardown with the default policy and representative fake dispositions. No secret bytes may enter exposed contexts, events or logs.
- Ensure T21b can implement selection inside its existing Owns without another mandatory transport/runtime patch; identify unresolved hooks through a committed request instead of accepting a decorative adapter.
- Update SOURCE-MAP and record future feature activation explicitly. Keep live negotiation, config transaction handling and new authority behavior out of this card.
- Run exact full host pytest and all twelve firmware builds from AGENTS.md; record results and meaningful new tests. `scripts/agent/check-ownership.sh T02j` must pass.
- Commit complete handoff, task-local decisions and resolved request provenance. Do not claim hardware validation.

Tags: extraction no-behavior-change foundation-scaffolding

Session boundary:
- One serial foundation worker, one card/worktree at a time. No parallel lanes until T02g is done. Aim for one coherent mechanism; if implementation exceeds roughly 600 production lines changed or needs outside paths, stop affected work with a proposed split/request.

## Blocked / Requests

- No unresolved request at creation. This card resolves a missing Phase 0 seam identified by T21a. New requests use REQ-T02j-N with exact paths, owner, interface, reason, acceptance and dependency impact.

## Handoff Notes

- Done: Integrator created this bounded prerequisite after the T21a adapter audit; no implementation started.
- Next: Wait for dependencies to be done on main and exclusive assignment, then implement only this card.
- Gotchas: Defaults must preserve behavior; later feature ownership is not permission to activate those features here.
- Branch state: Not started. Record base main SHA, last implementation commit, exact dirty/untracked state, commands/results and requests before stopping.
