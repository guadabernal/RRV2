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

- REQ-T02i-1 (resolved; target owner: integrator / contracts foundation): The required shared `Revision`, `Result` (`Ok`/`Error`/`Code`) and `ReadOnlyJSON` types exist only in `contracts/interfaces/types.md`; no Python implementation or approved namespace exists. Add an integrator-approved shared module at `host/rrv2/protocol/types.py` and document that namespace in `contracts/interfaces/types.md`. Proposed interface: frozen `Revision(config_epoch:int, calibration_revision:int, active_hash:bytes)` with u32/32-byte validation; frozen generic `Ok(value)` and `Error(code:Code, detail:str)` with the existing closed Code vocabulary and redacted bounded details; recursive `ReadOnlyJSON` plus a bounded deep-freeze helper validating string-key JSON, rejecting nonfinite/cyclic/unsupported data and retaining no caller-owned mutable values. `rrv2.config.snapshot.ConfigSnapshot` will reference that same Revision and own immutable resolved/canonical values; `rrv2.api.client` owns RuntimePorts/ServiceEvent and the control owner owns ServiceCommand. Grant this exact shared module to T02i or land it as an integrator prerequisite; do not place private duplicate records in domain owners. Reason: consumers and T02j need identical contract records, while current Owns excludes all protocol paths and contract docs. Acceptance: immutable detached values, strict scalar/size checks, no runtime/GUI imports, and same type identity across snapshot/service consumers tested under owned foundation tests. Dependency impact: T02i remains blocked and T02j/T02g remain gated until the approved change is on main; no other lane can start. Resolution SHA: `ad78a9e62f96ec48a441cac939da630799056c20` (D064; exact protocol/types.py grant and namespace-only types.md mapping).

## Handoff Notes

- Done: Read AGENTS, ROADMAP, assigned card, context contracts, DECISIONS, INTEGRATION, SOURCE-MAP and relevant host implementations. Confirmed Session lazy domain construction, existing narrow ControlHandle/ClientAPI, synchronous recorder teardown, and absence of required shared Python value records. Recorded REQ-T02i-1 before source implementation.
- Next: Integrator resolves REQ-T02i-1 on main with approved type namespace and exact ownership/prerequisite. Resume only after resolution SHA is recorded; then bind snapshot/lifecycle seams and run full acceptance.
- Gotchas: Preserve Session positional/dataclass/default-clock calls. Snapshot activation must reject unknown/stale/moving state, validate robot identity, and commit without await or mixed consumer state. Default subscriptions must avoid serialization/copy/extra clock work. No source implementation, tests or builds have been run or claimed passed.
- Branch state: Base main `428245e58fcc48882576b005855602f693903820`; assigned worktree `/Users/gbernal/dev/RRV2-T02i`, branch `task/T02i`. Last implementation commit: none; existing assignment commit `87cef08`. This request commit changes only this task card and its decision inbox. After commit intended dirty/untracked state is clean. Read-only commands: `git status --short` (clean), `git log -2 --oneline`, `rg --files`, `rg` type inventory, and `cat`/`sed` context reads completed successfully. Outstanding request: REQ-T02i-1. Worker QUIESCENT for integrator amendment; no source, other worktree, main, secret or hardware changes.
