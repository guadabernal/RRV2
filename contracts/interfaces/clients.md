# Host clients and persistent service boundary

Control owns `rrv2.api.service` (T18a), dashboard/web/teleop clients; camera owns
its worker/viewer. Existing frozen `rrv2.api.client.ClientAPI` is an embedded
adapter assembled by `FleetServer.client_api`: `snapshot()->dict`,
`robot(key:str)->ClientRobot|None`, `read_profiles()->Mapping[str,ClientProfile]`,
and async `explore(keys:list[str],config:ExploreConfig|None=None)`,
`stop(keys:list[str]|None=None)`, `reset_map(key:str)`, `reset_maps()`,
`forward(keys:list[str],distance:float=.5)`, `waypoint(key:str,x_m:float,y_m:float)`,
`sensors(keys:list[str]|None,on:bool)` callbacks retain their current None return. Snapshot is detached; MapReader snapshot/
render_png are synchronous read-only calls. It is not an authenticated persistent
service. T02g verifies callable compatibility without activating subscriptions.

T18a `create_client_service(config,control:ControlService,query:MapQuery,
transport:Transport,camera:CameraWorker|None)->ClientService`;
`async start()->Endpoint`, `async close()->None`. `Endpoint(scheme:Id,
address:Text,api_version:U16)` is discovery, not credential storage.
Default bind is loopback; nonloopback requires explicit policy and authenticated
transport. Every motion/config caller authenticates, including loopback callers;
no trust based only on client name/IP. Credentials are provisioned separately,
never snapshots/captures. Persistent service outlives any GUI/client connection.

Public client operations (awaitable unless noted):
`connect(endpoint:Endpoint,credential:Secret)->Result[Client]`;
`Client.list_robots()->tuple[RobotSummary,...]` (≤16);
`subscribe(robot_id:U64,topics:tuple[Id,...],limits:Limits)->Subscription[Snapshot]`;
`acquire(robot_id:U64,mode:Mode,lease_ms:U16)->Result[Grant]`;
`drive(robot_id:U64,grant:Grant,velocity:Velocity)->Result[Applied]`;
`stop(robot_id:U64)->Result[None]`; `release(robot_id:U64,grant:Grant)->Result[None]`;
`demand(robot_id:U64,demand:Demand)->Result[None]`;
`reset(robot_id:U64)->Result[None]` (routes through control barrier);
`configure(robot_id:U64,canonical:bytes,hash:Hash)->Result[Ticket]`;
`configuration_result(ticket:Ticket)->Result[Revision]` (durable ACK only);
`occupancy(query:Query)->Result[Occupancy]`; `tile(request:TileRequest)->Result[Tile]`;
`close()->None` idempotent.
`RobotSummary(robot_id:U64,name:Text,identity:Identity|LegacyIdentity,
connected:bool,ready:bool,revision:Revision|None,capabilities:U64)`;
`Snapshot(robot_id:U64,topic:Id,received_ns:MonoNs,payload:bytes,loss:Loss|None)`
payload≤65536, immutable; no Session/writer/domain object exposed.

Topics are registry/state/imu/tof/health/map_revision/camera; motion ACKs and config
results have reserved bounded delivery and are not silently latest-coalesced.
Telemetry latest-only per topic/robot; loss reports acquisition gaps. Max eight
subscriptions/client with configured total byte/client caps. One client dropping
telemetry cannot block another robot or persistent mapping/recording.

Motion grants belong to client connection plus robot/boot/epoch, never a dropdown
selection string. Focus loss, key-up, selection change and client disconnect
issue STOP/release and cease renewal; local lease expiry remains authoritative
if delivery fails. Only the granted robot moves. Stopping motion does not remove
other consumers' acquisition demand. Dashboard/web may browse uncalibrated/offline
robots but cannot infer motion readiness from display presence. Config submission
returns admission Ticket only; UI shows pending until exact active-hash ACK.
Numeric map queries serve planning; cached images serve display. T18a must freeze
its external API serialization/authentication in owned docs/tests before replacing
embedded clients; the signatures here are the in-process service boundary, not a
new fleet wire protocol or promise of current network endpoints.

## Optional persistent-client reads (Q018 provider)

`RuntimePorts.reads: ClientReads | None = None` is an additive sixth field;
existing four/five positional constructors and absent optional owners remain
valid. Runtime binds one frozen read adapter through the existing service
lifecycle. It is an in-process owner-event-loop interface, not an endpoint or
credential/admission mechanism. All five methods are synchronous and return
`Ok(value) | Error(code)`:

- `list_robots() -> Result[tuple[RobotSummary,...]]`, at most the admitted fleet
  capacity (1–16), ordered by robot key. A result is a detached immutable value,
  not an identity-specific future lookup or mutable registry view.
- `diagnostic_epochs() -> Result[tuple[HostEpoch,...]]`, at most16, oldest generation
  first. These generations are diagnostics-owned, distinct from connection generations.
- `diagnostic_snapshot(epoch:HostEpoch) -> Result[HostHealth]`.
- `diagnostic_replay(epoch:HostEpoch, after_id:U64, limit:int) ->
  Result[tuple[tuple[HostEvent,...], Loss|None]]`; limit is exactly an integer0–128,
  boolean/negative/oversized arguments are INVALID, and zero returns no events.
- `diagnostic_usage() -> Result[Usage]` reports current bounded owner accounting,
  including eviction/correlation/write-observation loss.

The actual frozen `rrv2.api.client.RobotSummary` contains `robot_id:U64`,
`name:str` (redacted, at most128 UTF-8 bytes), `identity:Identity|LegacyIdentity|None`,
`generation:U64|None`, `connected:bool`, `ready:bool`, `revision:Revision|None`,
`capabilities:U64`, and `configuration:str` (the published snapshot readiness,
otherwise `unconfigured`). These extend the endpoint summary above with explicit
unknown identity and connection/configuration facts. No profile, URL, socket,
Session, candidate document, raw LOG, credential or map object is exposed.

`Identity` requires public transport confirmation on the current connection;
initial legacy admission uses public `current(..., LegacyIdentity)` evidence.
During unconfirmed upgrade, identity can be None; legacy never invents a boot.
Generation comes from the public current-object connection query, never a
session ID; it does not prove authentication/liveness/authority. Disconnected or
unbound sessions expose unknown identity/revision; generation may remain known
only while transport retains current-object proof. Retained diagnostic epochs
are the independent historical record, not a fallback live identity source.
`connected` also requires an open current writer; `ready` reflects the actual
control handle's existing bootstrap readiness and deferred-readiness gate. It is
not sensor freshness, navigation readiness, a safety grant or motion authorization.
Neither link nor bootstrap readiness is permission to move.

`configuration='active'` alone does not prove a committed Revision. Revision is
returned only with confirmed current identity and exact agreement between the
published active snapshot and the control owner's public transaction status.
That status requires durable RESULT, matching raw STATE and successful
publication. Staged/validated/rejected/failed/ambiguous/reset-invalidated proofs
remain None; the complete hash/config epoch/calibration revision is preserved
when known. Status reads can perform the existing lazy timeout classification;
they never send commands, arm, renew or publish configuration. A later pending
transaction may make the revision unknown rather than guessing the prior device
state. Discovery does not depend on diagnostics capacity or availability.

All reads return CLOSED once runtime shutdown starts or service cleanup closes,
including ports retained after partial startup failure. Epoch arguments are
exact immutable opaque values, not robot-key aliases: an old handle cannot read
its successor even with repeated robot/boot/session wire IDs. Invalid handle
types return INVALID; evicted/unknown handles retain diagnostics STALE/NOT_READY
semantics. Replay preserves original epoch/time/event IDs and explicit loss.
Consumers must invoke these on the runtime loop; there is no thread-safety or
CPU/disk isolation claim. T18a still owns authenticated serialization, endpoint
bounds and its independent lifecycle/client admission tests.
