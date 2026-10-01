# T12b – Implement time domains odometry gaps and frames

Status: ready | Lane: mapping | Branch: task/T12b
Depends on: T12a, T21b, T21d
Original task: 12

Owns (may edit):
- `host/rrv2/estimation/**`
- `host/rrv2/mapping/**`
- `host/tests/mapping/test_time_frames.py`
- `docs/plan/tasks/T12b-implement-time-domains-odometry-gaps-and-frames.md`
- `docs/plan/decisions/T12b/DECISIONS.md`

Reads (context only):
- `host/rrv2/estimation/odometry.py`
- `host/rrv2/mapping/live_map.py`
- `contracts/interfaces/`
- `host/rrv2/estimation/`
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

Goal: Implement boot-aware time unwrapping, bounded interpolation, odometry gap handling, and explicit map/odom/base/sensor transforms. Expose uncertainty and discontinuities rather than silently anchoring invalid samples.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original Odometry rejects dt >2 s; odom_at clamps outside its pose history; reconnect resets previous counts and yaw; TOF millis is generated during payload construction.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test wraparound, reboot, long gaps, out-of-order observations, IMU gaps, and measurements outside interpolation limits.
- Prove local odometry stays continuous while map corrections may jump.
- Persist frame/boot identity through the declared record envelope and mark unknown motion through gaps.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T12b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T12b-1 | target owner: existing contracts T21d, with integrator/control T05a coordination for barrier issuance | pending; no resolution SHA.
  - Exact requested paths: `contracts/interfaces/estimation.md`, `contracts/interfaces/storage.md`, `contracts/interfaces/control.md`; inert values in `host/rrv2/protocol/types.py` (ResetBarrier) and `host/rrv2/protocol/features.py` (Record); runtime hooks in `host/rrv2/runtime/server.py`; new provider tests `host/tests/foundation/test_estimation_record_ports.py`. No timestamp hook, wire changes, legacy fixture edits or private state access is requested. These are proposals, not permission for T12b to edit those paths.
  - Missing values: frozen structural `ResetBarrier(id: U64, old_revision: Revision)` with nonzero ID, and frozen `Record(identity: Identity | LegacyIdentity, stamp: Stamp, event: Id, payload: bytes, revision: Revision | None, reset_epoch: U64)` as already specified. Record owns at most65536 immutable payload bytes; identity must equal stamp.identity and revision must equal stamp.revision; event is bounded ASCII. Construction starts no work and grants no authority. Preserve the original immutable Stamp, including unknown time fields; never synthesize device boot, acquisition time or UTC.
  - Missing initial-state semantics: clarify `Estimator.snapshot() -> Estimate | None` before the first admitted sample (also after an origin reset with no subsequent sample). No synthetic Stamp from ConfigSnapshot or local clock. EstimationState.snapshot_estimate retains its existing optional shape.
  - Reset proof: a structural ResetBarrier is **not** evidence of stopped motion or permission to reset. Proposed backward-compatible factory addition is `create_estimator(config, *, validate_reset: Callable[[ResetBarrier], Result[None]] | None = None)`. The optional callback is bound by the trusted control owner, verifies its current issued barrier and revision, and never comes from a network/client-supplied object. `reset`/`activate` reject with `Error(Code.NOT_READY)` when the callback is absent, preserve all pose/config/time/history/epoch state on any failed proof or preflight, and never invent a barrier. A successful callback alone is not a durability claim. T12b tracks consumption and rejects repeated IDs; the control owner retains issuance/proof semantics. Integrator must reconcile the exact proof callback with T05a before freezing it; T12b will not privately define authority.
  - Actual runtime reset guard: before the existing reset closure rotates `_map_query_generation`, assigns Odometry, or resets MappingState, an active configured path without an owner-supplied proven reset must fail closed with a fixed error through the existing legacy error path. Preserve the unconfigured legacy reset behavior exactly. Do not reinterpret the current `MissionControl.reset_map` STOP/send sequence as proof of a stopped barrier and do not let an ignored Result report reset success. A fixed `ValueError` from this old synchronous callback is an acceptable fail-closed compatibility path until a real typed control barrier path is supplied. The provider must prove no estimator/map/query epoch mutation or reset success event on rejection. No speculative typed reset callback is requested before proof semantics are agreed.
  - Missing recording seam: `_receive_feature` delivers typed Samples directly and never reaches `_record_received`; currently only typed health is recorded. Proposed optional owner method is `bind_record_sink(write: Callable[[Record], Result[None]]) -> None` on estimation/mapping state, bound once by `_create_session` when the method exists. Existing owners lacking this method remain unchanged, so provider passes independently. The bound callback captures this session, verifies it is still the current connected registry entry and exact Record identity matches the current negotiated identity (or exact LegacyIdentity when no negotiated identity exists), and rejects invalid/stale/closed submissions with the corresponding fixed Error before any write. It serializes the immutable Record envelope and explicit payload bytes to the existing Recorder.write using stable field names/hex bytes, preserving Stamp, revision and reset provenance. Successful write returns `Ok(None)`; write failure returns `Error(Code.FAILED)` with no exception text. This is the existing synchronous JSONL write/flush outcome, **not** fsync durability, a new queue or a nonblocking guarantee. T12b owns construction of redacted decoded observation/frame payloads, not HELLO/COMMAND bytes. A callback supplies no Recorder, Session or socket handle to the domain.
  - Reconnect scope (owned implementation; **no shared carry hook requested**): use conservative explicit connection discontinuity. Typed state ignores the legacy uptime heuristic as evidence and does not inherit its anchors/continuity claim. T12b allocates nonreused owner-local odom epochs for estimator instances within the host lifetime and records that truthful host/source/capture namespace in the owned Record payload; no continuity is inferred across host restarts/capture files. Epoch exhaustion fails closed. No hidden estimator state on Odometry or fabricated device boot is permitted. This replaces the initially considered carry hook; no registry/transport or reconnect wiring change is requested.
  - Acceptance: provider fake-owner tests exercise real runtime construction and the actual JSONL file, matching all original immutable identity/Stamp/revision/reset/payload fields; a stale owner callback, mismatched identity, disconnected session, malformed record and failed writer cannot report success. Unknown acquisition/boot/time remains unknown. Default owners start no new recording or work. Typed reset without control proof leaves odometry, map, history and query generation unchanged and propagates failure; unconfigured reset remains compatible. No reconnect hook is added; obsolete owner record callbacks remain fenced. T12b tests connection discontinuity, nonreused host-scoped frame epochs and explicit source namespace without asserting boot continuity. T12b then adds actual estimator/mapper caller tests, wrap/reboot/gap/interpolation/correction cases and record provenance checks using the independently landed provider.
  - Dependency impact: required for T12b persistence/reset/frame acceptance before affected implementation. Existing T21d only; no new card. Integrator requested this committed precise handoff before camera priority resumes.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Read AGENTS/ROADMAP/card, current contracts, accepted T12a geometry and owner state, runtime typed/legacy sample dispatch, reconnect/reset paths, storage callback, SOURCE-MAP/BOUNDARIES/PHASE0 report, DECISIONS and INTEGRATION. Confirmed negotiated Samples already contain original host receipt Stamp; no timestamp hook is needed. Found required Record/barrier/recording/reset gaps and recorded REQ-T12b-1 before implementing around them. No production/test edits.
- Next: Integrator reconciles the minimal request with existing T21d and control T05a, lands provider independently, records its resolution SHA, then explicitly resumes this same card. Integrator selected conservative connection discontinuity, eliminating the proposed carry hook. Implement boot-aware time domains, bounded strict interpolation, gap uncertainty, independent map/odom transforms and actual persisted provenance. Complete every acceptance criterion and full gates before review; no partial acceptance claimed.
- Gotchas: The legacy reset callback is not a proven stopped barrier. Never mint ResetBarrier or fake boot/acquisition metadata in runtime/estimator; absence of proof must fail before any epoch/pose/map mutation. Keep prior legacy behavior assertions and configured T12a geometry binding. No-sample snapshot is None, not synthetic identity. T20b remains QUIESCENT at `d58d57ff0fac831eb6dbab56678e36020ca3fb31`; camera has priority on provider resolution. No hardware/private configuration access.
- Checks: Fresh isolated `uv venv --python 3.12 host/.venv` uses Python3.12.13; `uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt` completed. No implementation tests/full suite/build matrix run or claimed passed in this investigation-only checkpoint.
- Branch state: `task/T12b`, `/Users/gbernal/dev/RRV2-T12b`, base main `7aaa755ed2d0f94414d81553036d8377c22fbf86`, startup `36a5142`. Initial request `d96d221` followed by the narrowed request/handoff commit changes only the owned card and inbox. No implementation commit yet; clean after commit, no running task-owned processes. **QUIESCENT**, blocked on REQ-T12b-1 and explicit integrator resume.

## Integrator provider resolution

REQ-T12b-1 resolved by independently accepted T21d merge `65a9718cbc29fd110d01ffa2d062f8aed0f48138`. Shared values, real caller provider tests and contracts are on main. Existing retained task/T12b worktree awaits an available worker; ready for explicit resumption, do not create another tree. Conservative connection discontinuity/no carry hook remains required.
