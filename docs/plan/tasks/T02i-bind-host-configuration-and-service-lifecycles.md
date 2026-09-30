# T02i – Bind host configuration and service lifecycles

Status: done | Lane: foundation | Branch: task/T02i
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

- Done: Implemented shared immutable values and strict bounded deep-freeze; validated immutable ConfigSnapshot and default-None owner lookup; same snapshot propagation before Session initialization and through synchronous control-owned stopped/session-fenced activation; pure prepare/non-failing commit config binding; inert owner-local navigation/camera/API factories; bounded detached allowlisted subscriptions with isolated failures and redacted optional client reads; unsupported command port; reverse partial-start cleanup; sync-compatible awaited recorder closure. SOURCE-MAP and task decisions document owner invariants. Existing extraction assertions are unchanged. REQ-T02i-1 resolved on main `ad78a9e62f96ec48a441cac939da630799056c20` (D064).
- Next: Author gates complete; worker QUIESCENT for integrator independent rebase/review/gates/merge. T02j follows only after T02i is done on main; T02g still gates parallel lanes.
- Gotchas: Defaults create no subscribers, tasks, threads, queues or endpoints and add no event copy/serialization/clock work without a listener. `prepare_config` must remain pure and its commit callback a non-failing pointer swap; later domain effects must not be added there. Stopped eligibility is legacy telemetry gating, not physical stopping evidence or durable activation. `snapshot_for` remains None; resolver/migration, real services, future command schemas/authority, health/map revisions and protocol negotiation remain future work. All service commands are unsupported at this gate; legacy GUI command behavior is unchanged. No hardware/radio/calibration outcome is claimed.
- Branch state: Original assignment base main `428245e58fcc48882576b005855602f693903820`; resumed/rebased base main `13de090514539f45f368ecd85cb3eb3185d6e28f`. Worktree `/Users/gbernal/dev/RRV2-T02i`, branch `task/T02i`. Last implementation commit `94c62572c81e6fa6f440cbae6af4f6d9d3fa01d6` (531 production lines changed). Final intended dirty/untracked state: clean after committing this handoff; only this owned task card changed since the implementation commit. Outstanding requests: none.

Commands and outcomes (all from assigned worktree):

- `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv` and `/Users/gbernal/.local/bin/uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`: successful isolated Python 3.12.13 environment and all declared dependencies installed.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/foundation/test_host_control_extraction.py host/tests/foundation/test_host_service_extraction.py host/tests/foundation/test_host_transport_extraction.py`: 51 passed unchanged.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/foundation/test_host_lifecycle_seams.py`: 21 passed; covers values/bounds, default clock, activation rejection/atomicity, identity fencing, per-service subscription limits/faults/retained cancellation release, successful dispatch/redaction, factory lifecycle/partial failures/reverse cleanup and delayed recorder drain.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: intermediate full runs 348 passed/16 warnings in 92.68s and 351 passed/16 warnings in 81.12s; final committed-implementation run **352 passed, 16 warnings in 81.87s**.
- Confirmed `include/robot_local.h` absent without reading any private file. `RRV2_OTA_PASSWORD=rrv2-build-check-only PLATFORMIO_BUILD_FLAGS='-DRRV2_WIFI_SSID=\"rrv2-build-check\" -DRRV2_FLEET_TOKEN=\"00000000000000000000000000000000\" -DRRV2_OTA_PASSWORD=\"rrv2-build-check-only\"' pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`: all twelve SUCCESS, 68.331 seconds. Build-only log `/tmp/rrv2-t02i-builds.log`; no upload/motion.
- `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py`: PASS, 64 cards, acyclic dependencies, ownership and metadata (before branch-local review status).
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: 23 tests passed.
- `scripts/agent/check-ownership.sh T02i`: PASS, 22 changed paths within authoritative main Owns; merge base `13de090514539f45f368ecd85cb3eb3185d6e28f`.
- `git diff --check` and staged diff check: clean. No checks skipped or hardware validations inferred.

## Integrator acceptance

- Accepted source commit: `a13a7d3b2a38ad62d6e3f9a36b1ea2c7ae41ec72`; tested against main `66faa9b9deb4374c402fc1723e5c23df8d0bfa61`; merge `34da984b61ed3cc1f653cf8da6f376cbd919677c`.
- Author quiesced; integrator reviewed scope/acceptance and rebased before independent testing. Full host suite and all twelve firmware environments passed (commands in AGENTS.md); ownership check passed and worktree was clean.
- Integration gate detail: `docs/plan/integration/T02i.json`. Physical outcomes remain pending where tagged human-in-loop.
- Next: task complete; successor eligibility is recorded in ROADMAP.

- Independent integration result: **352 passed, 16 warnings**; all12 build environments successful; ownership22 paths. Reviewed shared type bounds/identity, atomic owner preflight, command isolation, successful-event dispatch, partial-start cleanup and retained-cancel release. No submitted-review correction needed.
