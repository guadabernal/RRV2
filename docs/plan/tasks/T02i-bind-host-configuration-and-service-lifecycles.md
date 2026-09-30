# T02i – Bind host configuration and service lifecycles

Status: in-progress | Lane: foundation | Branch: task/T02i
Depends on: T02h
Original task: 2

Owns (may edit):
- `host/rrv2/runtime/**`
- `host/rrv2/config/runtime.py`
- `host/rrv2/config/snapshot.py`
- `host/rrv2/protocol/types.py`
- `contracts/interfaces/types.md`
- `host/rrv2/estimation/state.py`
- `host/rrv2/mapping/state.py`
- `host/rrv2/control/handles.py`
- `host/rrv2/control/mission.py`
- `host/rrv2/storage/recorder.py`
- `host/rrv2/transport/server.py`
- `host/rrv2/api/client.py`
- `host/rrv2/api/service.py`
- `host/rrv2/navigation/service.py`
- `host/rrv2/camera/service.py`
- `host/rrv2/camera/__init__.py`
- `host/tests/foundation/**`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02i-bind-host-configuration-and-service-lifecycles.md`
- `docs/plan/decisions/T02i/DECISIONS.md`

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
- contracts/** except contracts/interfaces/types.md, limited to the approved Python namespace mapping; existing semantic contracts remain unchanged.
- include/robot_local.h
- configs/fleet.local.json
- Other task cards/decision inboxes and all paths outside Owns. Request contract amendments from the integrator; do not silently redesign T21a.

Goal: Bind immutable configuration inputs and optional host service lifecycles through the T21a gate adapter contract. Defaults remain inert or delegate to unchanged legacy behavior, so later owners can implement their services without taking runtime ownership.

Baseline findings (current extraction snapshot `de7fd71`; historical baseline remains `c40581c`):
- At de7fd71, host/rrv2/runtime/session.py:60 calls MappingState.initialize with only profile.calibrated. Geometry/hash cannot reach the mapper through that boolean; T03b and T12a do not own runtime.
- At de7fd71, host/rrv2/runtime/server.py:216 builds explicit ControlHandle read callbacks, but has no resolved snapshot input or optional owner-service factories.
- At de7fd71, host/rrv2/transport/server.py:112 calls synchronous hooks.closed after listener/stop/socket/task cleanup; Recorder.close is synchronous. T15a needs an awaitable shutdown seam without changing network files.

Acceptance criteria:
- REQ-T02i-1: implement shared immutable Revision, Ok/Error/Code and ReadOnlyJSON/bounded deep-freeze primitives in host/rrv2/protocol/types.py; document that exact namespace in types.md. Test strict field bounds, cycle/nonfinite/oversize rejection, deep detachment and identical shared type identity across consumers; no runtime/GUI dependency or schema-resolution behavior.
- Implement the config snapshot_for(profile) seam with None default and immutable snapshot types only; do not implement T03b resolution/migration. Pass the same snapshot to estimator, mapper and control before initialization and through an explicit stopped activation hook; preserve legacy Session constructor/dataclass/default-call behavior.
- Add inert owner-local navigation/camera/API service factories and frozen narrow RuntimePorts per gate-adapters.md. Wire start/event/close at documented runtime points; factories receive no FleetServer, Session, sockets or mutable domain objects.
- Bound subscriber count and event sizes; return detached redacted inputs; contain/correctly surface failed callbacks and clean up partially started services. Do not create new default subscribers, threads, queues, network endpoints or policies.
- Add Recorder.aclose delegating immediately to legacy close, permit sync or awaitable closed callbacks, and preserve original successful teardown ordering and exceptions. New optional services close in reverse order before recorder closure.
- Add fake-factory tests proving config object identity/immutability, delivery to every consumer, stopped-only update rejection, event ownership/bounds, partial-start cleanup, reverse closure and awaited recorder drain. Full existing extraction characterizations retain their intent.
- Add explicit unsupported command dispatch for future operations; do not arm, allocate authority, or implement persistent API/coordinator/camera workers. Update SOURCE-MAP with owner-local extension points.
- Run exact full host pytest and all twelve firmware builds from AGENTS.md; record results and meaningful new tests. `scripts/agent/check-ownership.sh T02i` must pass.
- Commit complete handoff, task-local decisions and resolved request provenance. Do not claim hardware validation.

Tags: extraction no-behavior-change foundation-scaffolding

Session boundary:
- One serial foundation worker, one card/worktree at a time. No parallel lanes until T02g is done. Aim for one coherent mechanism; if implementation exceeds roughly 600 production lines changed or needs outside paths, stop affected work with a proposed split/request.

## Blocked / Requests

- No unresolved request at creation. This card resolves a missing Phase 0 seam identified by T21a. New requests use REQ-T02i-N with exact paths, owner, interface, reason, acceptance and dependency impact.

## Handoff Notes

- Done: Integrator created this bounded prerequisite after the T21a adapter audit; no implementation started.
- Next: Wait for dependencies to be done on main and exclusive assignment, then implement only this card.
- Gotchas: Defaults must preserve behavior; later feature ownership is not permission to activate those features here.
- Branch state: Created `task/T02i` from main `428245e58fcc48882576b005855602f693903820` at `/Users/gbernal/dev/RRV2-T02i`. Start commit contains coordination only; no implementation yet.
