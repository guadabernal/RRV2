# Required serial gate adapter inventory

This is T21a's concrete gate input, not a claim these adapters exist. The
integrator schedules T02h firmware scaffolding, T02i host config/lifecycle ports,
and T02j protocol policy binding before T02g final verification; each is serial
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
| Protocol policy | `host/rrv2/protocol/session.py`, `include/protocol/session.h` with bindings in `host/rrv2/transport/server.py`, `host/rrv2/runtime/server.py`, `src/network/fleet_network.cpp`, `include/network/fleet_network.h`. See exact policy contract below. T21b owns these protocol implementations; gate callers never hardcode negotiation decisions. |
| Firmware future modules | Existing `platformio.ini` production filter gets empty `estimation/` and `navigation/` discovery; establish `include/estimation/service.h`, `src/estimation/service.cpp`, `include/navigation/service.h`, `src/navigation/service.cpp` with inert `begin()`/`service()` calls at explicit app setup/loop positions. Future owners bind config/sensor/arbiter dependencies within their own service setup; inert adapters perform no allocations/hardware work. |

## Optional service runtime ports

The planned definition belongs `rrv2.api.client`, alongside existing ClientAPI.
`RuntimePorts(client:ClientAPI,config:Callable[[str],ConfigSnapshot|None],
command:Callable[[ServiceCommand],Awaitable[Result]],
subscribe:Callable[[tuple[Id,...],Callable[[ServiceEvent],None]],Cancel])` is frozen.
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

A per-session policy belongs to contracts. T02j gate default wraps existing v1 codecs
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
≤4096. `Action(kind:send|stop|defer_start|resume_start|set_version|close,
frame:Frame|None)`; non-send has no frame except set_version carries the validated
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
legacy behavior within T02j's budget, integrator splits gate scaffolding before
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
optional owner-local factories and RuntimePorts. T02j owns protocol policy hooks
and their network/runtime bindings using completed T02h/T02i scaffolding. T02g
then audits all callbacks/imports/ownership, verifies unchanged v1 characterization,
and seals the gate. No feature lane starts until all prerequisites and T02g are
done on main. The matrix is a required interface specification, not permission
for T21a or a future lane to edit an unassigned path.
