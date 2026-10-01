# T12b – Implement time domains odometry gaps and frames

Status: in-progress | Lane: mapping | Branch: task/T12b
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

- REQ-T12b-1 | target owner: existing contracts T21d, with integrator/control T05a coordination for barrier issuance | resolved by `65a9718cbc29fd110d01ffa2d062f8aed0f48138`.
  - Exact requested paths: `contracts/interfaces/estimation.md`, `contracts/interfaces/storage.md`, `contracts/interfaces/control.md`; inert values in `host/rrv2/protocol/types.py` (ResetBarrier) and `host/rrv2/protocol/features.py` (Record); runtime hooks in `host/rrv2/runtime/server.py`; new provider tests `host/tests/foundation/test_estimation_record_ports.py`. No timestamp hook, wire changes, legacy fixture edits or private state access is requested. These are proposals, not permission for T12b to edit those paths.
  - Missing values: frozen structural `ResetBarrier(id: U64, old_revision: Revision)` with nonzero ID, and frozen `Record(identity: Identity | LegacyIdentity, stamp: Stamp, event: Id, payload: bytes, revision: Revision | None, reset_epoch: U64)` as already specified. Record owns at most65536 immutable payload bytes; identity must equal stamp.identity and revision must equal stamp.revision; event is bounded ASCII. Construction starts no work and grants no authority. Preserve the original immutable Stamp, including unknown time fields; never synthesize device boot, acquisition time or UTC.
  - Missing initial-state semantics: clarify `Estimator.snapshot() -> Estimate | None` before the first admitted sample (also after an origin reset with no subsequent sample). No synthetic Stamp from ConfigSnapshot or local clock. EstimationState.snapshot_estimate retains its existing optional shape.
  - Reset proof: a structural ResetBarrier is **not** evidence of stopped motion or permission to reset. Proposed backward-compatible factory addition is `create_estimator(config, *, validate_reset: Callable[[ResetBarrier], Result[None]] | None = None)`. The optional callback is bound by the trusted control owner, verifies its current issued barrier and revision, and never comes from a network/client-supplied object. `reset`/`activate` reject with `Error(Code.NOT_READY)` when the callback is absent, preserve all pose/config/time/history/epoch state on any failed proof or preflight, and never invent a barrier. A successful callback alone is not a durability claim. T12b tracks consumption and rejects repeated IDs; the control owner retains issuance/proof semantics. Integrator must reconcile the exact proof callback with T05a before freezing it; T12b will not privately define authority.
  - Actual runtime reset guard: before the existing reset closure rotates `_map_query_generation`, assigns Odometry, or resets MappingState, an active configured path without an owner-supplied proven reset must fail closed with a fixed error through the existing legacy error path. Preserve the unconfigured legacy reset behavior exactly. Do not reinterpret the current `MissionControl.reset_map` STOP/send sequence as proof of a stopped barrier and do not let an ignored Result report reset success. A fixed `ValueError` from this old synchronous callback is an acceptable fail-closed compatibility path until a real typed control barrier path is supplied. The provider must prove no estimator/map/query epoch mutation or reset success event on rejection. No speculative typed reset callback is requested before proof semantics are agreed.
  - Missing recording seam: `_receive_feature` delivers typed Samples directly and never reaches `_record_received`; currently only typed health is recorded. Proposed optional owner method is `bind_record_sink(write: Callable[[Record], Result[None]]) -> None` on estimation/mapping state, bound once by `_create_session` when the method exists. Existing owners lacking this method remain unchanged, so provider passes independently. The bound callback captures this session, verifies it is still the current connected registry entry and exact Record identity matches the current negotiated identity (or exact LegacyIdentity when no negotiated identity exists), and rejects invalid/stale/closed submissions with the corresponding fixed Error before any write. It serializes the immutable Record envelope and explicit payload bytes to the existing Recorder.write using stable field names/hex bytes, preserving Stamp, revision and reset provenance. Successful write returns `Ok(None)`; write failure returns `Error(Code.FAILED)` with no exception text. This is the existing synchronous JSONL write/flush outcome, **not** fsync durability, a new queue or a nonblocking guarantee. T12b owns construction of redacted decoded observation/frame payloads, not HELLO/COMMAND bytes. A callback supplies no Recorder, Session or socket handle to the domain.
  - Reconnect scope (owned implementation; **no shared carry hook requested**): use conservative explicit connection discontinuity. Typed state ignores the legacy uptime heuristic as evidence and does not inherit its anchors/continuity claim. T12b allocates nonreused owner-local odom epochs for estimator instances within the host lifetime and records that truthful host/source/capture namespace in the owned Record payload; no continuity is inferred across host restarts/capture files. Epoch exhaustion fails closed. No hidden estimator state on Odometry or fabricated device boot is permitted. This replaces the initially considered carry hook; no registry/transport or reconnect wiring change is requested.
  - Acceptance: provider fake-owner tests exercise real runtime construction and the actual JSONL file, matching all original immutable identity/Stamp/revision/reset/payload fields; a stale owner callback, mismatched identity, disconnected session, malformed record and failed writer cannot report success. Unknown acquisition/boot/time remains unknown. Default owners start no new recording or work. Typed reset without control proof leaves odometry, map, history and query generation unchanged and propagates failure; unconfigured reset remains compatible. No reconnect hook is added; obsolete owner record callbacks remain fenced. T12b tests connection discontinuity, nonreused host-scoped frame epochs and explicit source namespace without asserting boot continuity. T12b then adds actual estimator/mapper caller tests, wrap/reboot/gap/interpolation/correction cases and record provenance checks using the independently landed provider.
  - Dependency impact: required for T12b persistence/reset/frame acceptance before affected implementation. Existing T21d only; no new card. Integrator requested this committed precise handoff before camera priority resumes.
- REQ-T12b-2 | target owner: existing contracts T21d M1, integrator-approved exact prior control characterization | resolved by `ef55489b4c1b3e677031f4752ea5b5318df9b4ff`.
  - Exact paths: `host/rrv2/runtime/server.py`, `contracts/interfaces/estimation.md`, `contracts/interfaces/mapping.md`, `host/tests/foundation/test_estimation_record_ports.py`, and exact prior fixture `host/tests/control/test_config_activation.py`. T12b does not edit these paths without an authoritative grant. No transport changes, new values, private callbacks or new task card.
  - Runtime delivery classification: for authenticated/captured-session typed Sample delivery only, preserve the estimator/mapping domain's `Error(Code.NOT_READY)` (no estimate available or no safe projection) while reporting nonfatal receipt to the transport. Do not fabricate an Estimate, call mapping with missing estimator output, mark any owner ready, report projected map success, or change raw control STATE admission. Preserve existing current-session/current-identity before/after-await fences and malformed/stale/failed errors. Existing UNSUPPORTED compatibility remains exact. Control's own NOT_READY/errors must not be swallowed; this narrow rule is estimator/mapping output only.
  - Reason: actual IMU-before-STATE closes the otherwise healthy negotiated connection because the service truthfully has no Estimate yet. Staged config STATE must still reach control bootstrap without claiming calibrated estimation. ToF before history/outside bounded acquisition-time brackets must remain explicitly unprojected without preventing later valid frames.
  - Independent provider acceptance: fake owner on real runtime/transport, no T12b import dependency, returns NOT_READY for initial IMU and staged STATE, then a valid detached Estimate for later STATE; connection remains live and original raw-control result/fences are preserved. Fake mapping returns NOT_READY for ToF before/outside history then accepts a later valid observation on the same connection. No fabricated estimate/map integration/readiness; malformed/stale/failed results remain fatal as before. Existing actual configuration activation tests continue passing on provider main.
  - Exact old fixture migration: `test_actual_runtime_configuration_transaction` currently ends with `assert session.estimation.snapshot_estimate() is None`, six parametrized branches, intentionally describing the inert estimator. T12b provides module constant `rrv2.estimation.state.ESTIMATION_LIFECYCLE_VERSION = 1`. Provider main has no marker: retain exact None assertion. Marker1 branch must assert a real frozen Estimate with current V.identity, active snapshot revision/hash, stream state, final STATE acquisition ID/time, current session publication, uncertain first-anchor status, zero initial local pose/velocity and nonzero odom epoch. Reject unknown marker values; retain every transaction, no-motion, controller, readiness, identity, drain and publication assertion unchanged. No arbitrary shim/ownership exception or test skip.
  - Dependency impact: T12b remains blocked pending this exact existing-provider amendment and resolution SHA. Independent estimator/map algorithms and checks are checkpointed. Final complete host/all12 gate follows provider merge; no tests waived.

- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Implemented typed acquisition-time estimator and explicit uncertain legacy serialization-time adapter, half-range wrapping, bounded replay/retention and loss intervals, boot/reconnect namespaces, bounded IMU fusion, gap reanchor/uncertainty, strict ToF pose-history interpolation, map/odom/base/sensor frame snapshots and real runtime JSONL records. Legacy odometry methods remain unchanged. Config publication prepares a fresh estimator origin. Reset/activation require a synchronous trusted proof and preserve replay high-water marks; unsuccessful proof/preflight leaves state unchanged. Local relative readiness is distinct from unknown world alignment; later unknown-displacement gaps disable map projection until a new origin.
- Next: Resolve REQ-T12b-2 independently on existing T21d, record its merge SHA, rebase/resume T12b, run the actual runtime initial-IMU/ToF drop sequence and complete full suite/all12/ownership. Retain the same card; no new prerequisite split. Domain NOT_READY remains truthful; no owner-side relabelling workaround is retained.
- Gotchas: Current runtime treats every delivery Error except UNSUPPORTED as fatal. A legitimate initial IMU/no estimate, staged STATE/no calibrated estimate, or out-of-history ToF therefore needs the narrowly requested composition classification. Six existing control activation scenarios also assert the prior inert snapshot is None after activation; migrate that exact characterization through an explicit absent/version1 marker, preserving all transaction/identity/motion assertions. Synthetic active snapshots and compilation do not establish physical calibration. Records report existing synchronous JSONL sink results, not durable fsync or synchronized clocks.
- Checks: Locked isolated Python3.12.13 environment synced with `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`. First full exact suite: **1438 passed, 6 failed, 16 warnings in195.64s**; six failures are actual control configuration delivery closed by the classification issue. A focused temporary remapping investigation reached the separate six inert-snapshot assertions; that workaround was removed. Full suite is **not passed**. All12 prescribed dummy-credential builds passed in84.908s with private header absent. Coordination unittest30 passed in31.810s; ownership passed8 paths at that checkpoint. Plan validator reports expected task-local ROADMAP/card status mismatch only. Final focused/ownership and exact commit state are appended below.
- Branch state: `task/T12b`, `/Users/gbernal/dev/RRV2-T12b`; base main `175639627db17b632b7923754fa9636cc20757c2`, resumed HEAD `6429a8c8390a4eb509b47a419857ff3d62caa6ed`. Implementation/request checkpoint to be committed before quiescence; no outside owned changes. Original REQ1 is resolved; REQ2 blocks real caller acceptance. Do not claim review/done until provider and final gates pass.

## Integrator provider resolution

REQ-T12b-1 resolved by independently accepted T21d merge `65a9718cbc29fd110d01ffa2d062f8aed0f48138`. Shared values, real caller provider tests and contracts are on main. Existing retained task/T12b worktree awaits an available worker; ready for explicit resumption, do not create another tree. Conservative connection discontinuity/no carry hook remains required.

## Integrator implementation resume

Provider REQ-T12b-1 resolved65a9718; rebased to current accepted main1756396. Resume original card in existing retained tree. T21d M1 heartbeat work is a separate supplemental contract assignment; this task uses only the already accepted Record/ResetBarrier/recording provider. No new shared hook is needed or assumed. Local odometry, time/frame evidence and gap uncertainty are prerequisites for local safety/teleop, so mapping lane is now assigned.

## Author checkpoint 2026-10-01

- Done: Implementation and precise REQ-T12b-2 committed in `5c2757c`. Final focused command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/mapping/test_time_frames.py -k 'not real_runtime_local_ready'` reports **50 passed,1 deselected in0.59s**. The deselected actual-runtime readiness test is the explicit unresolved provider reproduction, not waived acceptance. Standalone local readiness algorithm is implemented; original runtime JSONL caller test passes. All12 firmware and30 coordination results above remain recorded; final full gate waits provider. Ownership8 paths and `git diff --check` pass.
- Next: Integrator grants exact REQ2 provider/fixture scope to existing T21d and serializes the already-completed T04b characterization. Provider passes independently with lifecycle marker absent; rebase/resume T12b after merge to verify marker1 and real initial-IMU/ToF recovery, then full suite/all12/ownership and review.
- Gotchas: Do not merge this blocked checkpoint as completed. No owner-side NOT_READY remapping or outside-owned file edit remains. First STATE after activation with no IMU is correctly uncertain; later bounded fresh STATE+IMU can be ready locally without claiming world alignment or control readiness.
- Branch state: `task/T12b`; base main `175639627db17b632b7923754fa9636cc20757c2`; last implementation/request `5c2757c`. This handoff-only commit follows it. Clean after commit, no task-owned test/build processes remain. **QUIESCENT**, blocked only on REQ-T12b-2 provider/fixture integration and subsequent complete final gates.

## Provider resolution (integrator)

- Accepted main merge `ef55489b4c1b3e677031f4752ea5b5318df9b4ff`: REQ-T12b-2 nonfatal sample receipt and exact lifecycle fixture provider is resolved. Resume real runtime progression tests without deselection, and atomically clear stale typed mapping metadata/history on config/reset while preserving failed preflight state. No independent implementation or physical validation is waived.
