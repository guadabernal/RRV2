# Motion authority, safety and reset

Control owns `include/control/arbiter.h`, `src/control/arbiter.cpp` (T05a/T11c),
`rrv2.control.service` and `rrv2.control.mission`; other lanes cannot call raw
motor writes. Existing `control::{driveBoth,driveSpeed,configureSpeed,
stopAllMotors,motorService}` in motors.h keep their exact current signatures.
`MissionControl`/`ControlHandle` remain the existing host adapter: explicit send,
event, record, reset, close, readiness effects, no cross-domain mutable Session.

Planned firmware `Arbiter& control::create(const ConfigSnapshot&,const Hooks&)`;
Hooks supplies monotonic `nowUs()->u64`, `readSensors()->SensorSnapshot`,
`readGrid()->GridSnapshot`, `apply(Velocity)->void`, `stop()->void`,
`event(Event)->void`. References are read-only borrowed until call return;
factory and hooks have application lifetime, bind once before loop/timer start.
Methods (C++ uses Result/records from types.md):
`acquire(owner_id:U64,mode:Mode,revision:Revision,lease_ms:U16)->Result[Grant]`;
`renew(grant:Grant,lease_ms:U16)->Result[Grant]`;
`release(grant:Grant)->Result[None]`;
`request(grant:Grant,desired:Velocity,observed_state_id:U64)->Result[Applied]`;
`stop(reason:Reason)->None`; `tick(now_us:DeviceUs)->None`;
`snapshot()->ControlSnapshot`; `begin_reset()->Result[ResetBarrier]`;
`finish_reset(barrier:ResetBarrier,revision:Revision)->Result[None]`.
`Applied(velocity:Velocity,veto:Reason|None)`;
`ControlSnapshot(mode:Mode,grant:Grant|None,stopped:bool,armed:bool,reason:Reason)`;
`ResetBarrier(id:U64,old_revision:Revision)` single-use, never a motion grant.
`Mode` = idle|manual|waypoint|explore|calibration|fault. State ownership and
serialization stay in arbiter; its independent watchdog tick never waits for
host/network/map/storage. Hooks must not call back into mutating methods.

Lease, owner, epoch, boot, active hash and current configuration must match for
all remote motion. STOP is highest priority and remains available to authenticated
operators even when stale/not armed; local watchdog, physical/USB stop and safety
veto do not require a remote lease. Stop invalidates authority, discards delayed
commands and pauses mission; resume requires explicit fresh acquire/readiness.
A network reconnect or ACK never renews a grant. Local autonomy renews only from
its local safety tick using current sensing and configured disconnected policy;
transport activity cannot renew it. Host and firmware policy enforce max 350 ms
remote lease, independent of longer connection liveness.

Safety checks directional obstacle/cliff freshness, calibrated shared transforms,
config/hash and bounded local grid before any nonzero output. Unknown/stale
critical sensing vetoes affected motion. Config activation and map-origin reset
obtain stopped barriers, invalidate grants, update estimator/map epochs atomically,
and leave mission paused. Failure remains stopped; no frame moves under an active
goal. The existing reset/sensor-off/automatic-resume behavior remains until owning
behavior cards; T21a does not retrofit these requirements.

Acquisition demand is a separate sensor service input (sensors.md), not a motor
flag. Clients cannot stop other consumers' demand when releasing motion. T02g
must preserve the existing control-mediated reset callback and sensor demand seam;
new arbiter factories/callbacks are supplied by control-owned modules. If runtime
cannot bind a needed hook without changing policy, request a contracts change.
