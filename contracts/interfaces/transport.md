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

### Shared heartbeat provider (T21d M1; consumer T07b)

Python per-connection `SessionPolicy.heartbeat(context:ProtocolContext,
command_seq:U32)->Result[Frame]` supports legacy HELLO bit5 after the initial
WELCOME ACK and v2 selected feature bit9 after completed negotiation. It returns
UNSUPPORTED without capability, NOT_READY before activation, STALE for a wrong
captured identity/reused sequence, INVALID for malformed/overflow/backward time,
and BUSY while its single request is pending. The successful immutable Frame has
canonical zero fields and credential placeholders; the existing `encode`/seal
operation writes credentials exactly as for ordinary requests. Returning a Frame
is neither a write/delivery receipt nor authority. No private token or socket is
introduced into the context/API.

Transport reserves the actual sequence and owns serialization, cadence, bounded
write deadlines and current captured-session/generation checks before/after any
await. A policy object belongs to one captured connection, even if later wire IDs
repeat; never deliver old callbacks into a replacement policy. The provider does
not start a timer, send automatically, change the current host200ms deadline or
activate the future5s/10s consumer policy. T07b schedules at most one exchange,
with a proposed1s cadence and no catch-up backlog.

Successful construction reserves one correlation immediately, before any possible
I/O. A second request is BUSY for5s (host monotonic microseconds from context).
At the exact expiry a caller may retire it and reserve a fresh sequence. Sequence
reservation is never rolled back on cancellation or failure. Cancellation before
reservation is inert; after reservation the consumer closes only the captured
connection if its normal send path cannot complete coherently, and no delayed
write/callback may migrate to a successor. `close` clears the provider's records.
There is no unbounded retry or list: one pending correlation plus the eight most
recent retired sequences, scoped to the policy instance. This bounded retention
is not an indefinite late-reply guarantee.

`received` consumes only an authenticated matching current-identity ACK OK for its
pending/recent retired heartbeat. A late ACK cannot clear a newer pending request,
reach a feature owner, replay initial welcome/config behavior or grant readiness.
ACK frame replay, malformed/wrong identity or nonzero status retains fail-closed
behavior. Replies outside retained correlation use ordinary ACK processing; they
are not fabricated as heartbeat success. The first WELCOME ACK still takes its
original legacy path. Native v2 policy recognizes only the negotiated canonical
request, emits ACK with no STOP/control/authority effect, and retains all prior
short motion/freshness validation. Legacy native consumption remains T07b.

### Whole-command reservation boundary (T21d M3 / REQ-T07b-4)

`ConnectionServer.command_slot(session)` is a public async context manager with
no yielded value. Runtime enters it before `begin_command`, then constructs the
packet, pending correlation and redacted record using that actual assigned
sequence, and retains it through awaited `write_command`. Signatures and sequence
ownership remain unchanged. The initial compatibility provider is inert; T07b
implements bounded per-captured-connection admission and uses the same boundary
for feature, heartbeat and policy writes. A drain-only lock is insufficient.

Admission must precede reservation. Cancellation/replacement before admission
creates no sequence, pending entry, record, assigned callback or write. Hold the
slot through encode/seal, handoff and drain; release on every exit, recheck current
connection around awaits, and bound contenders. Nested network helpers must not
deadlock their owning task; failure/STOP cleanup cannot wait for another owner
while retaining a slot. A slow peer cannot hold another peer's slot. Never rewrite
recorded sequences or roll back consumed policy sequence state. Accepted assigned
send cancellation semantics remain unchanged.

### Native captured-session acquisition query (REQ-T05b-2)

Network owner T07b provides `bool fleetCurrentSession(protocol::Identity &identity,
uint64_t &generation)`. It is a bounded synchronous loop-owned read, with no
allocation, driver/network operation or policy pointer exposure. True means this
current authenticated, fully negotiated active v2 connection; outputs are a
valid detached Identity and nonzero connection generation. False leaves **both**
outputs unchanged, including boot/legacy/partial negotiation/retired/unavailable
states. Generation is process/boot-local and advances per admitted connection,
including repeated wire IDs; exhaustion fails closed before reuse/wrap. This
query renews no liveness, motion, authority, readiness or acquisition lease.
T21d documents the seam and supplies absent-network SDK fakes only; T07b owns
production implementation and actual negotiation/reconnect/exhaustion tests.
