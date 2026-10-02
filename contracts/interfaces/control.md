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

T21d preserves the mode-less 87-byte AUTHORITY layout. Host manual, waypoint,
explore and calibration modes are local owner policy: a mode change stops and
reacquires a new epoch. A device remote grant is conservatively manual/remote;
local autonomy remains T11c. Existing `RRV2_CONTROL_CONFIG_FEATURES` declares
implemented configuration-dependent control features: its owner may extend the
current mask3 to mask15 only when stamps, config, authority and HEALTH behavior
are implemented. Composition already ORs this declaration; default mode0 remains
v1. Neither this provider nor a synthetic fixture advertises production authority.

ResetBarrier construction is not proof. The trusted control issuer (T05a) owns
non-reused IDs, the stopped transition and exact current barrier/old revision.
An owner-supplied synchronous `validate_reset(barrier)->Result[None]` verifies that
issued barrier against current state, configuration and connection/generation as
applicable; arbitrary client values cannot manufacture approval. Validation is
non-mutating and cannot reenter mutation. Estimation owns single-use consumption
only after successful atomic reset/activation. Failure leaves prior estimator/map
state intact and never resumes motion. A reused/stale/cancelled barrier is rejected.
Until those owner implementations are bound, runtime rejects the existing reset
closure for an active configured snapshot before mutating odometry, map or query
generation. Unconfigured legacy and validated/staged configuration cancellation
paths retain their existing behavior. There is no speculative runtime success hook.


### Native selected reply context (T21d M1)

`FeatureRequest.selected_features` is a native-only uint64_t field, default zero.
Wire decoding resets it to zero; RequestMeta and all wire payloads are unchanged.
After active/current-identity/permission/freshness admission, NegotiatedState
copies the request and overwrites this field with its own current selected mask
before invoking the existing control callback. Input caller values are never
trusted and the input is unchanged. The context is borrowed immutable for that
call; it is not authority, freshness, readiness or proof of a stopped transition.
No binary-layout ABI compatibility is asserted for this additive native record.

An owner may emit HEALTH only when selected bit3 is present. Zero context permits
only replies that require no optional feature. Authenticated STOP admission is
independent of optional capabilities: synthetic provider tests use ACK only on
masks0/3 and correlated ACK+HEALTH on mask15 before any grant. The control owner
supplies actual stopped-state evidence; this provider neither issues that proof
nor infers selection from a previous grant. Direct legacy callers remain zero
unless they pass through trusted policy dispatch. Policies share no selection
state; close and new negotiation replace context even when wire IDs repeat.

### Legacy localization-quality admission (T21d M3 / T12b M1)

Runtime supplies `ControlHandle.read('legacy_motion_unknown')` as an exact bool,
separate from ready and raw STATE freshness. An old absent owner supplies False;
malformed quality is rejected. This is no new motion grant, boot identity, typed
barrier or proof of physical stopping. T12b M1 supplies the real control consumer:
unknown displacement blocks new waypoint/explore, faults pose-dependent motion
once, suppresses goal-reached claims and clears all automatic resume caches.
Recheck after sensor-start awaits and captured-session replacement. Fresh
STATE/IMU/ACK or reconnect never clears the unknown latch. STOP and raw telemetry
remain available; do not reuse the unrelated acknowledgment-fault latch.

The existing control-mediated reset callback rejects active configured snapshots
without their accepted proof path. For the new optional legacy reset pair it
checks current captured session and, **only when localization is invalid or
awaiting restoration**, fresh stopped/no-output/no-pending control evidence via
config_stopped before and after both preparations. Capture that restoration was
required before preparation so a collaborator cannot bypass proof by changing
quality. No pointer/quality/query publication occurs before both preparations
succeed. Broader moving/in-flight legacy reset rejection belongs to T05b and its
actual asynchronous set_demand API migration; absent-owner defaults are unchanged.
Reset cannot restart missions, clear unrelated authority/ACK faults, or claim a
new fresh anchor. Legacy zero-PWM observation is not physical stopping evidence.

### Committed native revision query (REQ-T13a-3)

`include/control/service.h` exposes
`bool control::configurationMatches(const protocol::Revision &expected)`.
This cross-task query compares both U32 revision fields and all32 active-hash
bytes against the complete actually committed configuration. It returns false
before configuration, during tentative activation/recovery/rollback, on cache
contention or mismatch, and after failed recovery or ambiguous/failed rollback.
Successful rollback restores only the actual previous revision. Existing
`readRevision`, `readLocalConfig` and borrowed `activeConfiguration` remain
loop-only; this query does not make their parser/Engine state cross-task safe.

A fixed cache (at most64 bytes) uses one naturally aligned lock-free U32 strong compare/exchange attempt
and release store, with no reader
retry, allocation, parser, storage, driver or motor-lock access. Writer entry
tries that lock once before the existing stopped motor barrier; cache contention
or failed motor entry preserves the previous proof. The cache stays locked
throughout the transaction. Candidate motor publication alone is not commitment:
only final Engine active state at publication leave populates the cache, after
commit/recovery/rollback resolution; motor barrier release precedes reader
availability. The lock order is cache then motor; readers acquire only cache.
No extra publication identity/counter is introduced.

Success is a linearization point for a caller's detached revision-tagged copy,
not a guarantee that configuration remains active after return, a motion grant,
or physical calibration evidence. Callers still require their own coherent
observation, reset, boot, age and capacity checks. Contention is unavailable proof,
not permission to return stale ready state.


### Optional native local composition (T21d M18 / Q017)

Only an implemented control owner may declare literal integer
`RRV2_CONTROL_LOCAL_API 1` in `control/service.h`; absent or literal0 keeps
existing app behavior and references no new control symbols. All other tokens,
including expressions, bools, suffixes and empty declarations, fail compilation.
The declaration supplies exactly these loop-owned public functions:
`protocol::Result control::startLocal()`, `void control::serviceLocal()`,
`protocol::Result control::transportRetired()`. M18 does not declare the marker
or implement control behavior. T11c owns those implementations and real safety.

App binds USB and retirement ports once at startup. Only after both bindings
return valid OK may its USB wrapper invoke startLocal or its loop call
serviceLocal, once after estimation::service and before navigation::service.
No setup, periodic call, reconnect or configuration activation invokes start.
Both callbacks are synchronous, bounded, nonreentrant, allocation-free and
must not wait for a driver, network, storage or another task. The periodic app
call is not the independent motor watchdog and cannot replace it.

`usb::bindLocalControl(protocol::Result (*)())->protocol::Result` takes an
application-lifetime function before the first poll. Invalid, duplicate or late
binding latches unavailable for the boot, including a previously bound function;
there is no rebinding, retained asynchronous completion, or direct motor fallback.
Explicit `LOCAL START` returns the actual owner's Result code (redacted detail
is not sent or retained). Valid OK means the owner verified stopped/current
configuration, fresh safety and explicit local authority and accepted that
operator start. A synthetic test returning OK proves only callback routing.
Errors must leave no accepted start; adapter errors also stop conservatively.
Malformed Results or reentrant polling latch unavailable and stop. App partial
binding failure cannot leave another previously bound start callable active.

`LOCAL STOP` always calls the existing control stop and fleet session-stop,
even with no owner, invalid configuration, no host or OTA active. It has no
optional-owner veto. Existing MOT STOP, watchdog, OTA, authenticated STOP and
protocol/authentication/framing hard stops remain independent. Ordinary sensor
`START`/`STOP` retains its existing sensor-stream meaning. No physical stopping,
cliff response, drive safety or disconnected continuation is established by this
composition provider; T11c and physical qualification own that evidence.

A successful transportRetired must also preserve the session cleanup formerly
performed by unconditional stopAllMotors/configurationStop: abort session-scoped
configuration staging and pending remote operations as well as revoking remote
grants, without stopping an independently authorized safe local mode. Returning
OK without that cleanup violates the owner contract. T11c must prove these actual
consumer effects; provider synthetic callbacks prove routing and retirement only.
