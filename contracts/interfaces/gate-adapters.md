# Required serial gate adapter inventory

This is T21a's concrete gate input, not a claim these adapters exist. The
integrator schedules T02h firmware scaffolding, T02i host config/lifecycle ports,
T02j typed vocabulary, T02k host policy binding and T02l firmware policy binding before T02g final verification; each is serial
foundation and needs its own approved ownership before edits. The default implementations
below preserve v1 behavior and start no new threads, queues, services or policies.
Factories are owner-local; runtime binds explicit handles once, never a Session
facade. Gate tests must exercise replacement factories with fakes as well as
legacy characterization, proving data/config and lifecycle actually reach them.

| Seam | Exact additional owner paths / required binding |
|---|---|
| Camera firmware boot | `include/camera/camera_stream.h`, `src/camera/camera_stream.cpp`: `bool camera::boot()` calls begin, starts server only on success, returns success. `src/app/runtime.cpp` calls boot and retains both existing logging branches. T19a later changes boot policy in camera ownership. |
| Host config snapshots | `host/rrv2/config/runtime.py`: `snapshot_for(profile:Profile)->ConfigSnapshot|None`, default None. Runtime asks this on session creation, before domain initialization, and on approved activation. T03b implements snapshot lookup through this owner-local hook and existing `load_profiles`; no runtime import of schemas/loaders beyond this factory. |
| Estimator/mapping config | `host/rrv2/estimation/state.py`, `host/rrv2/mapping/state.py`: `bind_config(snapshot:ConfigSnapshot|None)->None` stores read-only input, default behavior untouched. Runtime passes snapshot before existing initialize/update calls and on stopped activation. Dynamic private storage must not alter legacy Session dataclass field order/default calls. T12a consumes it in mapping; None retains legacy behavior. |
| Control config | `host/rrv2/control/handles.py`: add named read-only `config_snapshot` input; runtime read callback returns the same immutable snapshot. No broad configuration/session handle. T05a consumes it. |
| Recorder shutdown | `host/rrv2/storage/recorder.py`: `async aclose()->None` immediately calls existing close without suspension. `host/rrv2/transport/server.py`: `TransportHooks.closed` accepts `Callable[[],None|Awaitable[None]]`; call once, await only if awaitable after existing socket/task cleanup. Runtime binds aclose. Legacy synchronous hooks remain valid; T15a can later await a worker flush without editing transport/runtime. |
| Host optional services | `host/rrv2/navigation/service.py`, `host/rrv2/camera/service.py`, `host/rrv2/api/service.py`: `create_runtime_service(ports:RuntimePorts)->RuntimeService`; gate returns inert adapter. Runtime creates each once, awaits start after fleet listener start, feeds callbacks at the existing owner-loop points, and awaits close in reverse order before recorder closure. Future cards replace owner-local factories. |
| Subscription and control ports | `host/rrv2/api/client.py`, `host/rrv2/control/mission.py`: freeze RuntimePorts/ServiceCommand below; optional command dispatch rejects unsupported at the gate. Runtime passes narrow bound callbacks, never FleetServer/Session. Future control/API cards own implementation. |
| Numeric map queries | `host/rrv2/protocol/map_query.py` freezes bounded values/MapQueryPort; `host/rrv2/mapping/query.py::create_query_service(lookup,inventory)` is the mapping-owned per-FleetServer factory. Runtime binds current mapping inputs and reset/session/config fences; `RuntimePorts.map_query` exposes typed readiness/occupancy/tile callbacks. Defaults unsupported. See mapping.md for exact signatures/lifetime/errors and T02g real factory tests. |
| Protocol policy | `host/rrv2/protocol/session.py`, `include/protocol/session.h` with bindings in `host/rrv2/transport/server.py`, `host/rrv2/runtime/server.py`, `src/network/fleet_network.cpp`, `include/network/fleet_network.h`. See exact policy contract below. T21b owns these protocol implementations; gate callers never hardcode negotiation decisions. |
| Firmware future modules | Existing `platformio.ini` production filter gets empty `estimation/` and `navigation/` discovery; establish `include/estimation/service.h`, `src/estimation/service.cpp`, `include/navigation/service.h`, `src/navigation/service.cpp` with inert `begin()`/`service()` calls at explicit app setup/loop positions. Future owners bind config/sensor/arbiter dependencies within their own service setup; inert adapters perform no allocations/hardware work. |

## Optional service runtime ports

The planned definition belongs `rrv2.api.client`, alongside existing ClientAPI.
`RuntimePorts(client:ClientAPI,config:Callable[[str],ConfigSnapshot|None],
command:Callable[[ServiceCommand],Awaitable[Result]],
subscribe:Callable[[tuple[Id,...],Callable[[ServiceEvent],None]],Cancel],
map_query:MapQueryPort|None=None)` is frozen. The optional fifth default retains
legacy four-positional construction; actual FleetServer service factories always
receive the instance-bound query port specified in mapping.md.
`Cancel()->None` is idempotent. `ServiceEvent(topic:Id,robot_key:str|None,
received_ns:MonoNs,data:ReadOnlyJSON)` is detached and redacted, ≤65536 encoded
bytes; topics registry/state/imu/tof/health/map_revision/config/reset. Runtime
publishes at existing successful dispatch points, no new background processing.
Listeners run inline on the owner loop and may only copy/admit to their own
bounded queues; they cannot await/block/reenter mutation. Gate has no listeners
except fakes; registry caps subscription count at eight per optional service.
`RuntimeService.start()->Awaitable[None]`, `close()->Awaitable[None]`;
service factory receives ports, never starts tasks until start. Factory failure
is explicit startup failure; reverse-order close is attempted for started owners.

`ServiceCommand(robot_key:str,kind:ServiceCommandKind,request_id:U64,
payload:ReadOnlyJSON)` max65536 bytes. Kinds acquire/renew/release/drive/stop/
reset/demand/configure/waypoint/reserve. Payload schema is exactly the matching
record from the domain contract; unknown fields/types are rejected. Control
`MissionControl.service_command(command)->Awaitable[Result]` is the only callback
exposed to navigation/camera/API. Gate dispatch may preserve existing stop/reset/
waypoint only when explicitly invoked; new kinds return unsupported and never
arm. T05a/T18a implement new control dispatch; navigation cannot bypass it.
Service results are immutable domain records, not raw Session/control state.
This port is in-process only; persistent external serialization belongs T18a.

## Protocol policy seam

A per-session policy belongs to contracts. T02k/T02l gate defaults wrap existing v1 codecs
and emits only `legacy` dispositions; no upgrade advertisement or new opcode.
Python `create_policy(credentials:Credentials)->SessionPolicy`; C++
`protocol::SessionPolicy(const CredentialHooks&)` is a header-only value owned
by one network connection. `Credentials.authenticate(frame:Frame)->bool` validates
the applicable HELLO/command token; `seal(frame:Frame)->Result[Frame]` fills the
exact reserved token field of a validated supported outgoing HELLO/command
layout. Other frames pass through unchanged. Firmware hooks have equivalent
bool/output-parameter signatures and borrowed call-lifetime byte views. The
network owner binds these narrow callbacks once from its private credentials. Required operations:

- `header_size(prefix:bytes)->Result[U16]`: validates version before allocation;
  legacy default returns 26 only for v1. Network supplies the fixed 26 prefix
  then the returned extra bytes, ≤8, and bounded payload.
- `decode(frame:bytes)->Result[Frame]`, `encode(frame:Frame)->Result[bytes]`:
  selected version is policy state; no caller chooses it from an untrusted byte.
- `begin(context:ProtocolContext)->Disposition` and
  `received(context:ProtocolContext,frame:Frame)->Disposition` return a bounded
  ordered action list, never perform socket/hardware operations directly.
- `tick(context:ProtocolContext)->Disposition` and `close()->None` release
  negotiation state. Context supplies monotonic deadlines; policy never sleeps.

`ProtocolContext(identity:Identity|LegacyIdentity,authenticated:bool,stopped:bool,
now_us:U64,connect_timeout_ms:U32,config:ConfigSnapshot|None,
capabilities:U32)` is detached. `Disposition(mode:legacy|negotiating|active|closed,
actions:tuple[Action,...],dispatch_legacy:bool)` ≤8 actions, total encoded bytes
≤4096. `Action(kind:send|stop|defer_start|resume_start|set_version|close|deliver,
frame:Frame|None,event:FeatureEvent|None)`; event is set only for deliver.
Non-send has no frame except set_version carries the validated
NEGOTIATE frame. Runtime owns defer/resume of controller/config/sensor ACK effects;
network owns ordered frame writes, drain barriers and parser version switch.
`stop` goes through control callback, never direct GPIO. Side effects execute in
listed order; failure closes/stops and does not execute later resume actions.
Context never includes secret bytes. Frame payloads are exact wire bytes and are
NOT redacted before codec validation/authentication. Receive ordering is bounded
framing/type validation, identity/session checks, token authentication for HELLO/
commands, then policy transition; a failed authentication cannot replace a live
session, switch protocol or resume/start control. Policy requests seal only after
validating an outgoing command template. Sealed send actions are private sensitive
transient data: the executor sends them and releases their bytes; it never exposes
them to subscriptions, snapshots, exception details, fixtures or diagnostics.
Recording uses a separately constructed allowlisted redacted event. This preserves
exact codec bytes while keeping credentials out of retained diagnostic records.

T21b implements the stopped upgrade state machine and tests deferral/drain order
through these seams. Existing CommandGuard/token checks remain default. The gate
must demonstrate fake policy can suppress legacy start/ACK effects, emit bounded
ordered writes, and change only the negotiated reader state. A callback name
without reachable wiring is not sufficient. If this complete seam cannot preserve
legacy behavior within the respective T02k/T02l budget, integrator splits gate scaffolding before
post-gate assignments; it must not leave T21b requiring unauthorized network edits.

## Existing seams needing verification, not new policy

Diagnostics initializes in network-owned `fleetBegin` and uses owner-local boot
identity, independent of negotiated v2. Sensors already bind Hooks/begin/service;
control already owns motor callbacks and MissionControl reset mediation. Mapping
receives explicit pose/frame/carry/reset calls; estimator owns its updates; legacy
record callbacks are explicit; client reads are detached. Gate import tests must
ensure these owners never import runtime or GUI implementations. Startup factory
imports may load inert owner modules, but cannot activate future behavior.

## Serial card allocation

T02h owns firmware camera boot plus inert estimation/navigation setup/loop and
source discovery. T02i owns host snapshot propagation, recorder async closure,
optional owner-local factories and RuntimePorts. T02j owns bounded shared types; T02k binds the host policy
and typed domain routing; T02l binds the native policy and feature/sample hooks.
All use completed T02h/T02i scaffolding and remain serial. T02g
then audits all callbacks/imports/ownership, verifies unchanged v1 characterization,
and seals the gate. No feature lane starts until all prerequisites and T02g are
done on main. The matrix is a required interface specification, not permission
for T21a or a future lane to edit an unassigned path.

## Typed feature delivery and measurement source hooks (T02j/T02k/T02l)

Negotiation actions alone are insufficient. T02j defines the following protocol-owned records/callbacks; T02k/T02l bind their
real callers. Definitions live in `include/protocol/features.h` and
`host/rrv2/protocol/features.py` (declarations/inert adapters only at the gate).
These are in-process parsed types, not packed native wire structs. Protocol owns
field/token/schema validation and encoding; domain owners receive authenticated,
credential-free typed values. Unknown/unsupported requests return an explicit
unsupported result, never silently fall through into legacy command execution.

Common `RequestMeta(identity:Identity,command_seq:U32)` identifies a validated
current connection. `FeatureRequest` is the following closed tagged union:

- `ConfigRequest(meta,action:begin|chunk|commit|abort,transaction_id:U64,
  total_bytes:U32,schema_version:U32,hash:Hash,offset:U32,data:bytes)`; only fields
  belonging to the selected subtype are populated; unused scalars/hash/data are
  zero/empty. Bounds/layout/idempotency come from fleet-v2.md, data≤4051 bytes.
- `AuthorityRequest(meta,action:acquire|renew|release,owner_id:U64,
  authority_epoch:U64,config_epoch:U32,lease_ms:U16,active_hash:Hash)`.
- `MotionRequest(meta,opcode:welcome|drive|drive_speed|stop|sensors,
  owner_id:U64,authority_epoch:U64,config_epoch:U32,observed_state_id:U64,
  active_hash:Hash,left:I32,right:I32,lease_ms:U16,demand:bool)`;
  body domains follow exact wire opcode; unused fields zero. No raw token remains.
- `WireReservation(meta,action:request|grant|release|deny,
  coordinator_epoch:U64,grant_id:U64,owner_id:U64,expires_us:DeviceUs,
  path_id:Id,zones:tuple[Id,...])`, ≤16 zones, exact protocol bounds.

Replies/events are a closed union `FeatureEvent`:
`CommandResult(meta,result:U8)` for ACK, `ConfigResult(meta,transaction_id:U64,
result:U8,revision:Revision,requested_hash:Hash)` for transaction RESULT,
`Event` from diagnostics.md, `Sample` from sensors.md, or `WireReservation`.
An absent active config uses zero Revision, per wire contract. ConfigResult
contains durable-active only when the control/config owner proves it. Neither
protocol nor transport may convert successful queue admission to an active ACK.

`FeatureHooks` is bound once, with application lifetime callbacks:

- `control(request:ConfigRequest|AuthorityRequest|MotionRequest)->Result[tuple[FeatureEvent,...]]`
- `navigation(request:WireReservation)->Result[tuple[FeatureEvent,...]]`
- `received(event:FeatureEvent)->Result[None]`
- `read_revision()->Revision|None`
- `capture_state()->Result[StateSample]`
- `sample_stamp(kind:U8,sensor_index:U8,sample_seq:U32)->SampleStamp|None`

`FeatureReplyBuffer` is caller-owned fixed storage for eight FeatureEvent values
and 4096 total encoded bytes, with explicit count/used_bytes. Input views borrow only
for the callback. Returned views must refer to caller-provided or owner-retained
storage that remains alive and stable through the immediate synchronous consumer
copy/encoding; returning pointers to stack temporaries is invalid. Copying a reply
or disposition record does not copy its pointees. Before deferral, queuing, an
await/drain barrier or producer-storage reuse, consumers copy backing content
within their separately admitted byte budgets.
One callback invocation returns ≤8 replies with combined encoded size≤4096;
ordinary errors produce the documented typed rejection/ACK, while an invalid
callback result closes/disarms. Synchronous firmware calls finish on the owning
loop without disk/network waits; staging bytes are copied only within the owner's
allocated capacity. Slow persistence uses a bounded owner work slot and later
`emit(event:FeatureEvent)->Submit` callback into the protocol outbound policy;
completion is correlated by meta/transaction and rechecks current session before
sending. No owner has a socket/writer. Host callbacks may be awaitable on the
owner loop; slow work still returns admission then a later completion event,
never blocks the transport reader on storage. Delayed replies to a replaced
session are discarded with explicit loss, not rebound to the new connection.

`SampleStamp(acquisition_id:U64,acquired_us:DeviceUs,revision:Revision)` is exactly
the v2 measurement prefix information. `StateSample(encoder_left:I32,
encoder_right:I32,pwm_left:I32,pwm_right:I32,stamp:SampleStamp)` is one coherent
control-owned encoder/output snapshot; STATE network metrics remain transport-owned.
`sample_stamp` returns metadata for the exact previously captured ToF/IMU sequence,
not the newest sample or serialization time. A lookup miss cannot fabricate an
acquisition ID; v2 measurement is rejected/counted until a fresh coherent sample
arrives. Identity/host arrival fields are attached by protocol/host transport;
firmware samples do not know host clocks. Local storage for pending stamp lookup
has a fixed four-entry ring per stream (three ToF + one IMU); lookup ambiguity
across wrap is rejected. Samples coalesced before send lose both payload and stamp
as one unit. Gate defaults return None/unsupported and retain unchanged v1 sender.

The per-session policy adds exact calls
`dispatch(request:FeatureRequest)->Result[tuple[FeatureEvent,...]]`,
`encode_event(event:FeatureEvent)->Result[Frame]`, and
`encode_measurement(kind:U8,legacy_payload:bytes,stamp:SampleStamp)->Result[Frame]`.
Only an active negotiated capability permits dispatch/encoding. Protocol parses
and validates the entire typed request before invoking FeatureHooks, including
current robot/boot/session identity and credential checks. Control still validates
current authority/expiry/config and safety locally; parse success is not permission.
On receive, a `deliver` Action carries one `FeatureEvent` instead of Frame;
Disposition retains max8 actions/4096 encoded bytes, and dispatch_legacy=false
prevents duplicate legacy handling. `deliver` invokes the bound received callback.

Required exact domain scaffolding paths/binding:

- `include/control/service.h`, `src/control/service.cpp` provide
  `control::dispatchFeature(const FeatureRequest&,FeatureReplyBuffer&)->Result`,
  `control::readRevision(Revision&)->bool`,
  `control::captureState(StateSample&)->bool`. Gate defaults return unsupported/
  false. T04b/T05a implement configuration/authority dispatch behind this owned seam;
  motor authority and durable configuration remain control-owned.
- `include/sensors/service.h`, `src/sensors/service.cpp` add
  `sensors::sampleStamp(uint8_t kind,uint8_t sensor,uint32_t seq,SampleStamp&)->bool`,
  default false; T05b/T11b populate acquisition metadata at acquisition boundaries.
- `include/navigation/service.h`, `src/navigation/service.cpp` expose analogous
  `navigation::dispatchFeature` for reservation requests, default unsupported.
- `include/network/fleet_network.h`, `src/network/fleet_network.cpp` add an optional
  `FeatureHooks` binding to `fleetBegin`, preserving the existing four-callback
  overload. `src/app/runtime.cpp` binds named control/sensor/navigation callbacks
  once. Network calls protocol dispatch for negotiated messages and the measurement
  policy wrapper for emitted samples; legacy default takes the original path.
- Host `TransportHooks` gains optional typed feature dispatch/event callbacks;
  `runtime/server.py` wires `MissionControl.receive_feature`,
  `EstimationState.receive_feature`, `MappingState.receive_feature` (existing owner
  files), and navigation's runtime service callback. Exact host signatures are
  `async MissionControl.receive_feature(event:FeatureEvent)->Result[None]`,
  `EstimationState.receive_feature(sample:Sample)->Result[Estimate]`,
  `EstimationState.snapshot_estimate()->Estimate|None`,
  `MappingState.receive_feature(sample:Sample,estimate:Estimate|None)->Result[None]`,
  and `async navigation RuntimeService.receive_feature(event:FeatureEvent)->Result[None]`.
  Runtime forwards the successful STATE estimate to mapping with the same sample;
  ToF gets a detached current estimate or None, never a mutable odometry handle.
  Gate implementations return
  unsupported without side effects; legacy handlers remain untouched. Runtime
  routes Sample STATE/IMU to estimator and TOF to mapping with the same immutable
  ConfigSnapshot; config/authority result to control, health to bounded service
  subscribers and redacted recorder. `rrv2.control.mission` supplies the outbound
  typed request callback through protocol encode rather than directly writing a
  frame. T21b then implements wire policy, T04b/T05a and mapping cards implement
  owner behavior, with no post-gate edit to another lane's transport/runtime.

These additional control/sensor host and firmware paths require the integrator's
narrow T02k/T02l ownership allocation. Gate fakes must prove config/authority/reservation
reaches exactly one owner, rejected authentication reaches none, async completion
is session-fenced, and exact sample metadata survives encode/decode without
changing the legacy path. Declaration-only unreachable callbacks do not pass.

Canonical Sample Stamp.stream labels (REQ-T02j-3) are `state`, `imu`, and
`tof:0` / `tof:1` / `tof:2`, with kind/sensor_id agreement and the fixed A/B/C
slot mapping from sensors.md. Parsers derive the label from the validated kind
and sensor index; they never merge distinct ToF acquisition sequences into a
single `tof` stream or guess identity from configuration array order.

## Native policy/ownership prerequisite and caller split (REQ-T02l-1)

T02l establishes `include/protocol/session.h` and the PolicyConfig projection
specified in types.md. T02m binds the real firmware network/application callers;
T02g requires T02m's actual-caller tests before declaring this seam complete.
The earlier cumulative T02l caller requirements in this document are allocated
to T02m, without removal. Header-only unit tests alone do not prove reachability.

Native `ProtocolContext.config` is `Optional<PolicyConfig>` by value.
`makeContext(identity, authenticated, stopped, now_us, capabilities, hooks, out)`
asks `hooks.read_config` once, validates any successful result and matching robot,
and sets the projection's connect budget or the explicit 5000 ms fallback. Invalid
successful owner output fails without publishing a context; false means absent,
even if a faulty callback wrote its output. The default callback itself leaves
its output untouched. T02m binds `read_config` to the control-owned inert
`readPolicyConfig(PolicyConfig&)->bool`; `read_revision` remains separate.
Neither lookup manufactures readiness from schema validity or telemetry.

Local context identity may be a connected `Identity` before v2 is selected if the
network owner knows its boot identity. Parser version is independent policy state;
a boot field in a local context never advertises or selects v2. The network-owned
boot value lasts across reconnects and must not be regenerated per connection.
T06a supplies diagnostic boot ownership; the policy does not generate identities
or clocks. A legacy identity remains valid when boot identity is unknown.

`SessionPolicy` is a header-only connection value with `receive_capacity()`,
`version()`, `header_size(Bytes,uint16_t&)`, `decode(Bytes,Frame&)`,
`encode(Frame,uint8_t*,capacity,written)`, `authenticate(Frame)`,
`bind_features(FeatureHooks)`, `begin`, `received`, `tick`, `close`,
`select_version(Frame)`, `dispatch(FeatureRequest,FeatureReplyBuffer&)`,
`encode_event(FeatureEvent,Frame&)`, and
`encode_measurement(kind,Bytes,SampleStamp,Frame&)`. Status-bearing operations
return native Result; failed decode/header/typed operations leave output unchanged,
while encode sets written=0 and does not write bytes on failure. The default
selects v1/RX76, accepts only legacy command lengths37/39/50, emits empty legacy
dispositions, and leaves typed/version operations unsupported. Legacy receive
framing deliberately preserves zero/wrong identity and unknown-op inputs for
CommandGuard's existing STOP+result ACK path. It does not authenticate or dispatch
those inputs; T02m must keep that order. Negotiated codecs remain strict.

`CredentialHooks.authenticate(const Frame&)->bool` and
`seal(const Frame&,Frame&)->bool` are private network callbacks. Protocol-owned
`credentialField(Frame,Optional<size_t>&)->bool` identifies the exact validated
reserved token slice (absent for noncredential layouts), including dormant
negotiated layouts. Callback storage borrows until immediate consumption; no
callback returns a stack-temporary view. Encoding validates the selected version,
asks seal, and rejects changes outside the reserved token slice or any envelope
field before writing. The policy retains no secret bytes. Private callback owners
release/clear their temporary sealed storage after consumption; no raw frames or
credentials enter ProtocolContext, typed owners, snapshots or diagnostics.
Complete semantic validation and negotiation remain T21b, and the presence of a
credential layout does not activate that version or feature.

`OwnedDisposition` and `OwnedReplies` admit borrowed Disposition/FeatureReplyBuffer
records into noncopyable, nonmovable fixed storage. Limits are eight items and
4096 **full encoded** bytes, independently checked against the published count and
used_bytes. A first pass validates every record, size, and source view. Inputs
whose records or pointees alias the destination container are explicitly rejected
without changing it; callers may not republish the container's own view. A second
pass copies only active records, rebasing frame payloads, sample stream/payload,
reservation path/zones, and diagnostic metrics. Native Id/Metric arrays use typed,
aligned slots rather than casting a byte arena. Container views remain borrowed
from that owner until its next successful admission, clear or destruction.

Wire size differs from native memory size. On the tested 64-bit native ABI the
objects are bounded by 9216 bytes for OwnedDisposition and 8704 for OwnedReplies;
both include their own 4096-byte arena plus eight native metadata/value slots.
Production callers must place these containers in static or explicit owner
storage, not on the MCU loop stack. Admission uses two passes without a second
container or heap allocation; helper stack frames are checked separately.
Successful replacement, clear and destruction erase the private payload arena
with volatile writes. Failed admission leaves the previous owned value intact.
T02m must admit/copy before producer reuse or any partial-write/drain barrier and
must release sensitive storage after use or teardown.

## T02g numeric query caller proof

The display-only ClientAPI/MapReader is not the numeric query interface. T02g
binds the mapping-owned factory once per FleetServer after listener startup, then
passes the same guarded port to navigation/camera/API services. Shared query types
are protocol-owned; MappingState stays inside the mapping factory. Fakes must
exercise actual runtime startup with two servers sharing a robot ID, result
fences for replacement/reset (including map None→None), config-snapshot changes,
removal/disconnect/closure, malformed/failing callbacks, exact immutable bounds,
unsupported defaults and unchanged legacy consumers. No global singleton,
rendered-pixel query, new worker or numeric-map algorithm satisfies this gate.

### Host optional consumer composition (T21d M14)

Runtime's optional delivery adapter uses the closed byte envelope, public grouping
keys and 2048+payload byte charge in transport.md. It captures exact Session,
current public Ok(generation), config identity, successful-reset epoch and exact
owner using fixed weak references/scalars. It checks them again before the
once-only callback. Old callbacks cannot target a replacement even with repeated
wire session IDs. Failed reset preflight does not rotate this delivery epoch.
Mapping application additionally checks its original owner work/context and
sticky unknown localization; no deferred projection can restore readiness.

Services uses nonreused u64 subscription IDs (exhaustion rejects), existing eight
subscriptions per service owner and detached immutable ServiceEvent values with
original host receipt. Cancel/close or a replaced subscription rejects old work.
Subscriber invocation remains synchronous, nonreentrant and on its owner loop;
awaitable callbacks are rejected/closed, failed subscribers cancelled. Optional
admission failure or oversize value records loss without cancelling a healthy
subscriber. Registry/config/reset callbacks retain their inline critical path;
STATE/IMU/ToF/HEALTH/map_revision notification deferral is optional. No new service
owner, scheduler, task, disk barrier or unbounded callback registry is introduced.

Validated raw STATE/stopped evidence and command ACKs always reach their original
control owners inline. The original typed Sample estimation/mapping and recording
paths are not deferred. HEALTH control processing precedes optional notification
when this port exists; absent-port legacy ordering is unchanged. Delivery success
means that callback ran, not durable recording, physical calibration or authority.

### Active native radio projection (REQ-T10a-1)

The existing real app binding of `FeatureHooks.read_config` continues to call
loop-owned `control::readPolicyConfig`. It copies the committed active Snapshot's
robot ID, complete Revision, active readiness, connect timeout and present
RadioConfig together by value. Control Values receive radio data only after full
canonical/schema/board/calibration/policy validation succeeds. Missing active
configuration returns false with output unchanged; staging and rejected candidate
values never replace the active projection. Recovery/fallback revalidates stored
canonical bytes and exposes only its corresponding active revision/settings.
Detached returned values remain unchanged by later activation.

This adds no new app hook and no cross-thread parser access. The M16 bounded
committed-revision query and its synchronization remain unchanged; readPolicyConfig
is still loop-only. The radio value denotes requested configuration only, not an
SDK operation, driver readback, association, physical power or calibration proof.
No wire/schema change, timer expansion or radio application occurs in this provider.

### Persistent-client read binding

`RuntimePorts(..., map_query=None, reads:ClientReads|None=None)` and
`Services.start(client, config, command, map_query=None, reads=None)` preserve
existing positional construction/start calls. Runtime supplies the optional
frozen read port to navigation/camera/API factories through their existing
start/reverse-close lifecycle; no new factory, process or subscription is
created. The exact synchronous methods/results are in `clients.md`. Factories
may ignore an absent read port. Captured ports return CLOSED from shutdown
start, including during reverse-close or partial-start cleanup.

The runtime adapter uses public `connection_generation`, `negotiated_identity`,
`current`, control configuration `status`, and diagnostic read methods. It does
not inspect policy bindings/diagnostic `_states` or derive boot/active revision
from admission events or candidates. Reading status retains that owner's lazy
transaction timeout behavior, with no authority renewal or command emission.
Historical diagnostic handles never resolve by current robot key. Discovery
returns detached values, so later replacement/reset cannot mutate a prior
result. Reads are bounded synchronous owner-loop work, not slow-consumer work
queues or external authenticated endpoints.
