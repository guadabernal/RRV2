# T12b – Implement time domains odometry gaps and frames

Status: in-progress | Lane: mapping | Branch: task/T12b
Depends on: T12a, T21b, T21d, T05a
Original task: 12

Owns (may edit):
- `host/rrv2/control/mission.py`
- `host/rrv2/control/handles.py`
- `host/rrv2/control/state.py`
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

- Done: Complete T12b implementation uses accepted shared Sample/Estimate/ResetBarrier/Record values. Typed acquisition time stays separate from serialization uptime and host receipt; explicit legacy service adapter extends32-bit serialization time with half-range rejection and uncertain status. Existing legacy runtime methods remain compatible. Bounded replay retention reports exact loss intervals. Boot/connection changes allocate nonreused process-scoped odom epochs and new local origins; gaps reanchor without integrating unknown displacement. Fresh bounded STATE+IMU can become locally ready without claiming world alignment. Typed ToF requires strict acquisition-time pose coverage (no clamping/extrapolation); unknown displacement blocks projection until a distinct origin. Map correction is separate from local odometry, and frame/boot/revision/loss evidence is persisted through the actual captured JSONL sink.
- Done: Config publication/reset clears typed frame snapshots/history/generation/observations atomically after preflight. A bounded retired-epoch floor fences old estimates. Same-object config binding preserves current state; allocation/geometry/proof failure leaves previous state intact. Reset/activation use trusted synchronous control proof, consume barriers once, and preserve replay high-water marks. Actual runtime tests cover initial IMU→STATE readiness, out-of-history ToF followed by valid projection, staged→active origin replacement, failed/successful current-session publication and original JSONL provenance. Both requests are resolved: REQ1 `65a9718cbc29fd110d01ffa2d062f8aed0f48138`, REQ2 `ef55489b4c1b3e677031f4752ea5b5318df9b4ff`.
- Next: Integrator independently review/rebase/gate and merge; author has no remaining implementation or provider blocker. No new prerequisite card. Future T17a bounded acquisition-age integration remains necessary for navigation admission and is not claimed by local estimate readiness.
- Gotchas: `ready` is local relative estimation quality, not synchronized clocks, bounded transport delay, world survey alignment, physical calibration, motion authority or control readiness. World alignment and unavailable Stamp fields stay unknown. Existing synchronous JSONL write/flush is not fsync durability or a nonblocking worker. Runtime receipt of domain NOT_READY keeps the connection alive without fabricating a pose/projection; all malformed/stale/failed errors and captured-session fencing remain. Physical robot operation was not performed.
- Checks: Locked isolated Python3.12 environment updated with `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` (50 packages checked). Focused exact owned file: **62 passed in0.87s**, no deselection. Full exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **1557 passed,16 warnings in170.36s**. No tests skipped/waived for this task. All12 prescribed non-operational firmware environments passed in37.129s using `host/.venv/bin/pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`, exact AGENTS dummy flags/password and confirmed absent `include/robot_local.h`; no private config read/copied or hardware upload. Coordination `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m unittest discover -s scripts/agent -p 'test_*.py'`: **30 passed in24.546s**. Plan validator passed67 cards before local review status; after review, only the normal ROADMAP/card status mismatch is expected until integrator synchronization. Ownership8 paths and diff check pass.
- Branch state: `task/T12b`, `/Users/gbernal/dev/RRV2-T12b`; base main `a5182b0c4dc4c9602f26a5687c0c57c7a6e7c837`; resumed HEAD `8aa95ed884b7df934583c38a257df12277500688`; last implementation `f10ab52bcc95052e02f9aaf7f7d81d4fdf7995b4`. This final handoff-only commit follows that implementation. Intended changes are committed; clean worktree and no active task-owned test/build processes. **REVIEW / QUIESCENT**. Historical blocked checkpoints below are superseded by this completed handoff.

## Integrator provider resolution

REQ-T12b-1 resolved by independently accepted T21d merge `65a9718cbc29fd110d01ffa2d062f8aed0f48138`. Shared values, real caller provider tests and contracts are on main. Existing retained task/T12b worktree awaits an available worker; ready for explicit resumption, do not create another tree. Conservative connection discontinuity/no carry hook remains required.

## Integrator implementation resume

Provider REQ-T12b-1 resolved65a9718; rebased to current accepted main1756396. Resume original card in existing retained tree. T21d M1 heartbeat work is a separate supplemental contract assignment; this task uses only the already accepted Record/ResetBarrier/recording provider. No new shared hook is needed or assumed. Local odometry, time/frame evidence and gap uncertainty are prerequisites for local safety/teleop, so mapping lane is now assigned.

## Historical author checkpoint 2026-10-01 (superseded)

- Done: Implementation and precise REQ-T12b-2 committed in `5c2757c`. Final focused command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/mapping/test_time_frames.py -k 'not real_runtime_local_ready'` reports **50 passed,1 deselected in0.59s**. The deselected actual-runtime readiness test is the explicit unresolved provider reproduction, not waived acceptance. Standalone local readiness algorithm is implemented; original runtime JSONL caller test passes. All12 firmware and30 coordination results above remain recorded; final full gate waits provider. Ownership8 paths and `git diff --check` pass.
- Next: Integrator grants exact REQ2 provider/fixture scope to existing T21d and serializes the already-completed T04b characterization. Provider passes independently with lifecycle marker absent; rebase/resume T12b after merge to verify marker1 and real initial-IMU/ToF recovery, then full suite/all12/ownership and review.
- Gotchas: Do not merge this blocked checkpoint as completed. No owner-side NOT_READY remapping or outside-owned file edit remains. First STATE after activation with no IMU is correctly uncertain; later bounded fresh STATE+IMU can be ready locally without claiming world alignment or control readiness.
- Branch state: `task/T12b`; base main `175639627db17b632b7923754fa9636cc20757c2`; last implementation/request `5c2757c`. This handoff-only commit follows it. Clean after commit, no task-owned test/build processes remain. **QUIESCENT**, blocked only on REQ-T12b-2 provider/fixture integration and subsequent complete final gates.

## Provider resolution (integrator)

- Accepted main merge `ef55489b4c1b3e677031f4752ea5b5318df9b4ff`: REQ-T12b-2 nonfatal sample receipt and exact lifecycle fixture provider is resolved. Resume real runtime progression tests without deselection, and atomically clear stale typed mapping metadata/history on config/reset while preserving failed preflight state. No independent implementation or physical validation is waived.

## Integrator acceptance

- Accepted source `58657f0f29b5fc269480f914b9b01a845563ad10`; tested main `2c61d7f5b46434825740bd09d490a81707b549be`; merge `ac49b7959a3ee301be389913c4217303d47ab7df`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T12b.json`. Physical evidence remains pending where applicable.

## Maintenance M1 — REQ-T07b-5 legacy gap recovery

M1 status: in-progress; original accepted baseline remains done.

- Implement the exact sticky legacy localization-gap owner behavior recorded in REQ-T07b-5 after T21d M3 composition provider independently lands. Temporary control paths above are granted solely for explicit localization-quality input, current-generation active/admission/post-await mission gating, no-auto-resume carry, and safe explicit stopped reset restoration. No unrelated authority/control changes, no protocol/runtime/shared-fixture edits.
- Keep direct Odometry.update strict and typed500ms behavior unchanged. Recognize only forward legacy intervals over2s and below the half-range ordering limit; preserve pose and skip missing displacement/yaw. Latch unknown until explicit stopped new-origin reset and actual new anchor. Fresh raw STATE/IMU/ToF, heartbeat/config refresh/reconnect cannot clear it. Unknown localization suppresses map projection, located records and pose-dependent motion; raw telemetry and link stay available. Generic malformed/jump/rollback errors still reject.
- Actual owner/runtime tests in test_time_frames.py must cover continuous compatibility, >2s gap+continued telemetry, no projection or implicit resume, captured-generation/reused-ID carry, invalid data, reset while moving/stale/failed and successful stopped reset plus new anchor. Existing T05b owns broader independent demand/default exploration/reset changes later. Do not implement that task.
- Full suite/all12/ownership/coordination and explicit review/quiescence required before root independent gate. Dependencies serialize the exact temporary exception T05a→T12b→T07b→T05b. No implementation assigned until provider acceptance.

### M1 provider resolution

- Required T21d M3 provider independently accepted at `a368dc59bf6d1c9ab6f3a6becaaf1251169cd076`. Read its exact optional owner ports and real runtime tests, then implement only the assigned M1 gap recovery and exact control-quality consumers. No remaining provider blocker identified; serialized root assignment follows.

### M1 assignment clarification

- M3 provider merge a368dc59bf6d1c9ab6f3a6becaaf1251169cd076 resolves the required composition seam. Implement actual owner algorithms and exact quality gating, not an inert scaffold. Shared runtime/fixtures remain read-only; request exact changes if a real contract mismatch remains.
- Keep invalid-localization reset stopped/current/fresh-zero-output-gated. Broader reset-during-any-motion behavior remains T05b; exact old shared characterizations still apply until its real async set_demand lands. Actual new-anchor restoration cannot be inferred from reset callback success. Preserve original accepted typed time/frame behavior.

### M1 serialized resumption

- Root reattached fully merged task/T12b and fast-forwarded to main `a7f559b6175ae1bbc6edb9e2d0c674657ade23a4`; mapping lease reserved. T07b/T05b remain QUIESCENT. Initial proof archived T12b-initial.json; only M1 assigned now. Fresh isolated environment required.
