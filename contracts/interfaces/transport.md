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

T21d extends the captured runtime `send(value, *, completion=False, assigned=None)`
and transport `submit_feature` with an optional synchronous request receipt.
`assigned(RequestMeta)->Result[None]` receives the current negotiated identity and
actual encoded command sequence after sealing consumes it, immediately before the
first writer handoff and before awaiting drain. The request's input sequence is
not the assigned sequence. Registration exposes no policy, socket, credentials or
raw bytes. Assignment proves neither delivery nor authority; only correlated owner
protocol evidence can establish a grant. Omitting the callback preserves behavior;
completion sends with a callback return INVALID.

Pre-admission, identity and policy rejection call no receipt. A callback Error
rejects the write with that typed result; exception, awaitable or malformed result
returns redacted FAILED. The reserved sequence stays consumed even with no write.
Current captured session is checked again after the callback; replacement (even
with reused wire IDs) returns STALE and cannot write to the successor. Concurrent
actual policy requests receive distinct sequences. An assigned write failure closes
only the captured writer, including failure discovered after replacement.

For sends opting into assigned receipts, cancellation before sequence reservation
is inert. Omitted-callback cancellation retains its existing behavior. Transport reservation precedes
potentially asynchronous sealing; cancellation after reservation closes the captured
connection because sealing may not have advanced the policy sequence. It does not
roll back or mutate private policy state. No late callback/write occurs after a
cancelled seal. Cancellation after assignment also closes only the captured writer,
attempts the existing STOP effect while current, and propagates cancellation.
A caller must acquire a fresh captured sender for a new connection.
