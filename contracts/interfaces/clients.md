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
