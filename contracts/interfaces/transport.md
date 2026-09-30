# Transport and registry service

Network owns `rrv2.transport.server`/`registry.sessions` and
`include/network/fleet_network.h`; contracts owns wire types and composition.
Existing `ConnectionServer(token:bytes, registry:RobotRegistry,hooks:TransportHooks)`
exposes `async start(bind:str='0.0.0.0',port:int=7447,accept=None)`,
`begin_command(s:TransportSession)->None`, `async write_command(s,packet)->None`,
`async close()->None`. These staged adapters keep existing mutable session use
inside runtime/network only. TransportHooks callbacks run inline, in order:
create_session(packet,writer,capabilities,build)->TransportSession;
prepare_session(session,previous,hello)->bool; registered(session,hello,carry)->None;
async started(session); async disconnect(session); error(session|None,exception);
packet_handlers[kind](session,packet,arrival_seconds)->Awaitable[dict];
received(session,packet,data); async stop(); closed(). Runtime alone supplies them.

Future `rrv2.transport.service.create_transport(config, credentials, hooks)->Transport`
(T07b/T08b/T09b) uses types.md and exact narrow operations:
`async start()->None`, `send(identity:Identity,frame:Frame,queue_class:QueueClass)->Submit`,
`subscribe(robot_id:U64,topics:tuple[Id,...],limits:Limits)->Subscription[Received]`,
`snapshot(robot_id:U64)->Result[LinkSnapshot]`, `async close()->None`.
`Received(frame:Frame,received_ns:MonoNs)` owns immutable bytes.
`LinkSnapshot(identity,connected:bool,authenticated:bool,last_rx_ns:MonoNs,
last_state_ns:MonoNs,queued_bytes:U32,dropped:U64,address:Text)` is detached.
`QueueClass` = control|latest|sample|best_effort; policies are in fleet-v2.md.
One writer per robot, ≤16 admitted robots (legacy four), ≤8 pending acknowledged
commands per robot until a reviewed config specifies a tighter bound. Subscribers
must supply limits; `next` consumption never runs inside reader dispatch.

Registry replacement compares identity and a monotonically allocated host
connection generation. Authenticate candidate and confirm policy before atomically
publishing it. Teardown checks current generation before clearing registry,
controller or camera address. An old task may close only its own writer.
HELLO shared token proves membership, not chip identity; see protocol trust model.
Never use IP or connection order as identity. Valid IMU refreshes link liveness
only. Write/reconnect/idle deadlines and motion freshness remain separate.

T02g must retain current hook factory/callback signatures and document their
ownership; no new queue/policy is needed at the gate. Future service lives wholly
in the network-owned subtree; runtime keeps current adapter until a contracts
composition change is necessary. It must not silently subscribe before T09b.
