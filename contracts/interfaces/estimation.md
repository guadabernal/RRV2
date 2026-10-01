# Estimator, time and local grid

Mapping owns `rrv2.estimation.service` (T12b) and
`include/estimation/local_grid.h` / `src/estimation/local_grid.cpp` (T13a).
Existing `EstimationState.update_odometry(profile,encoders,data,uptime_ms,now)`,
`record_arrival(now)`, `receive_imu(profile,data,now)` and read-only `PoseReader`
remain current behavior. PoseReader is the deliberate captured-live-pose adapter;
new cross-thread APIs return snapshots rather than exposing it or odometry state.

Planned host `create_estimator(config:ConfigSnapshot, *,
validate_reset:Callable[[ResetBarrier],Result[None]]|None=None)->Estimator` with
`observe(sample:Sample)->Result[Estimate]`, `snapshot()->Estimate|None`,
`reset(barrier:ResetBarrier,origin:Pose2)->Result[Estimate|None]`,
`activate(config:ConfigSnapshot,barrier:ResetBarrier)->Result[None]`.
`Estimate(stamp:Stamp,odom_epoch:U64,pose:Pose2,velocity:Velocity,
covariance:tuple[F64,...],status:ready|gap|uncertain|unconfigured)`; covariance
is row-major 3×3 x/y/yaw, symmetric positive semidefinite, no NaN as unknown.
Status conveys unknown values; consumers cannot infer readiness from zeros.
Observe runs on estimator owner loop, copies inputs, and returns detached values.
Calibration/encoder channel signs and all geometry come from the same Revision
used by sensors/control. Same boot/acquisition identity is idempotent; conflicting
content under an identity is rejected. Gaps increase uncertainty/reanchor
according to policy, never integrate an unbounded jump. Boot change resets time
extension and velocity anchors, not an assumed continuous local pose.

Stamp times and half-range rules are defined in fleet-v2.md. Host monotonic
arrival is recorded once at transport dispatch. Serialization uptime is not
acquisition time. Unknown transport delay/time alignment remains explicit;
no wall-clock synchronization is assumed. V1 estimates retain legacy behavior
until T12b selects the explicit legacy uncertainty adapter.

Planned firmware `LocalGrid& estimation::createGrid(const GridConfig&)`,
`integrate(const Sample&,const Estimate&)->Result[None]`,
`snapshot(GridSnapshot& out)->bool`, `reset(const ResetBarrier&)->Result[None]`.
`GridConfig(resolution_m:F64,width:U16,height:U16,max_bytes:U32,max_age_ms:U32)`;
`GridSnapshot(revision:Revision,grid_revision:U64,odom_epoch:U64,stamp:Stamp,
origin:Pose2,resolution_m:F64,width:U16,height:U16,cells:bytes)` uses one signed
int8 cell each, -1 unknown, 0..100 occupancy. Max width/height 256; actual allowed
width*height plus metadata/double-buffer overhead must fit configured grid bytes
and compiled memory, including no-PSRAM builds. Snapshot publication is atomic;
caller provides capacity and owns the copied result. Local safety sees one
coherent revision/age, never a mutable buffer while mapping writes it.

Observation buffers use (robot,boot,stream,acquisition_id), retain original
Revision/Stamp, have item+byte caps, and report exact dropped intervals. Replay
cannot change live freshness or duplicate integration. T02g retains current
estimator hooks and creates package/build scaffolding for the future firmware
owner; algorithms and queue implementation remain T12b/T13a/T13b.

Before the first accepted observation and immediately after a reset, snapshot is
None. Reset without a fresh sample returns Ok(None); it cannot invent an Estimate
with a new origin but old acquisition evidence. Trusted validate_reset is supplied
by the control issuer described in control.md; absence returns NOT_READY. Structural
barrier validity alone never authorizes reset or activation. Preflight validates
inputs, current old Revision and unused barrier before the synchronous proof check.
Proof rejection, exception, malformed/awaitable result, or any preparation failure
leaves pose, velocity, anchors, origins, config and consumed-ID state unchanged.
The owner commits the prepared reset/activation atomically, then consumes the barrier
exactly once. No await or externally visible partial mutation occurs between proof
validation and commit. T12b implements this policy; T21d supplies only shared values
and documentation, not a private replacement issuer. Reconnect time/pose continuity
is not inferred; no carry hook is introduced.

Estimation and mapping session owners may implement `bind_record_sink(write)`.
Composition binds once at construction; owner observations call the captured sink
with immutable owner-redacted Record values (storage.md). Existing owners without
this optional method are unchanged.


### Sample delivery receipt versus domain acceptance (T21d M1)

For authenticated, captured-session typed Sample delivery, runtime translates only
estimation/mapping `Error(NOT_READY)` into nonfatal transport receipt `Ok(None)`.
The original domain outcome remains unavailable/unprojected: this receipt does
not mean a pose was estimated, a map was updated, configuration became active or
an owner became ready. Initial IMU, staged STATE and ToF outside usable pose/history
may therefore be followed by valid observations on the same connection.

STATE still reaches raw control admission first, with the existing current
identity/session checks before and after its await. Control's own NOT_READY and
other errors are never translated. An estimator NOT_READY never supplies a
fabricated Estimate or invokes mapping; STATE invokes mapping only with an actual
Estimate. ToF retains the existing snapshot path, including None, so mapping may
truthfully reject missing history. Other errors, malformed results, exceptions,
UNSUPPORTED compatibility and transport/session fences retain their prior behavior.

### Optional legacy missing-displacement adapter (T21d M3 / T12b M1)

The owner may expose synchronous
`observe_legacy_state(profile,encoders,data,uptime_ms,now)->Result[None]` plus
read-only exact-bool `legacy_motion_unknown`. API absence preserves the existing
strict `update_odometry` caller. Present malformed/partial ports fail closed.
Only exact Ok(None) or Error is accepted: NOT_READY must agree with unknown=True
and means raw observation receipt without usable displacement. Other errors and
strict malformed/jump/rollback exceptions remain failures. Ok alone cannot clear
unknown. No typed Sample/500ms semantics change.

T12b recognizes only a validated forward uint32 half-range interval exceeding
2s as the legacy recoverable gap. Preserve strict public Odometry.update errors;
no broad ValueError suppression or string matching. Retain the last known pose
without integrating missing motion; validate/reanchor owned counters/time and
latch unknown until explicit safe reset. Fresh STATE/IMU, a heartbeat or a new
connection cannot restore localization. Arbitrary local origin never implies
world alignment or bounded acquisition age.

`inherit_legacy_gap(unknown:bool)->None` synchronously applies sticky OR, never
clears quality, and runs before any legacy mission carry. This carries only
negative evidence, not typed time/pose continuity. Missing required inheritance
fails closed. Runtime admits original raw STATE/uptime/arrival while unknown,
keeps Session.ready/telemetry availability, skips pose/history/trajectory insertion,
and prevents ToF projection. Recording and public snapshots omit valid pose
(pose=None), label odometry_status='unknown-displacement', and snapshots omit
located goal error. Absent/false quality preserves the existing output shape.

`prepare_legacy_reset(profile)->Callable[[],None]` prepares replacements without
mutating any live state; the returned commit is synchronous, non-failing,
non-reentrant and allocation-free. Pair it with mapping.prepare_reset before
either commit. Preparation exception/malformed callable leaves prior pointers,
quality and query generation unchanged. Async functions/callable objects are
invalid commits. Runtime does not promise rollback after a trusted commit
violates its non-failing contract. T12b owns actual reset/anchor behavior:
restoration still needs a real new anchor, never an invented fresh estimate.
