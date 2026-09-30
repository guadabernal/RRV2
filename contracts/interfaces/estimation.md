# Estimator, time and local grid

Mapping owns `rrv2.estimation.service` (T12b) and
`include/estimation/local_grid.h` / `src/estimation/local_grid.cpp` (T13a).
Existing `EstimationState.update_odometry(profile,encoders,data,uptime_ms,now)`,
`record_arrival(now)`, `receive_imu(profile,data,now)` and read-only `PoseReader`
remain current behavior. PoseReader is the deliberate captured-live-pose adapter;
new cross-thread APIs return snapshots rather than exposing it or odometry state.

Planned host `create_estimator(config:ConfigSnapshot)->Estimator` with
`observe(sample:Sample)->Result[Estimate]`, `snapshot()->Estimate`,
`reset(barrier:ResetBarrier,origin:Pose2)->Result[Estimate]`,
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
