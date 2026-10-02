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

### Candidate recovery composition (REQ-T08b-1)

`TransportHooks` appends two optional synchronous callbacks, each defaulting to
`None`: `prepare_recovery(session, previous, hello, evidence) -> Result[None]`
and `recovered(session, evidence) -> Result[None]`. The runtime binds both; the
legacy transport may ignore them. The existing three-argument `prepare_session`
remains the legacy carry/resume compatibility path. A replacement implementation
uses the new preparation instead, never both. T08b owns candidate admission,
retirement, replacement serialization and invocation order; these hooks alone do
not activate replacement or declare `SESSION_REPLACEMENT_VERSION=1`.

`evidence: ReadOnlyJSON` is detached and frozen, with a canonical JSON limit of
1024 bytes and exactly these fields:

- `event: "session_recovery"`; `continuity: "fresh"`.
- `identity`: either `{kind:"legacy", robot_id, session_id}` or
  `{kind:"v2", robot_id, boot_id, session_id}`, with exactly those keys and the
  shared identity widths. `previous_identity` has the same shape or is null.
- `generation`: nonzero u64 host connection generation. `previous_generation`
  is null when unavailable, otherwise a nonzero u64 strictly below `generation`
  and accompanied by a predecessor identity. Generations cannot wrap or be reused.
- `boot_relation`: `unverified` unless both identities are confirmed v2 identities;
  then exactly `same_boot` or `changed_boot` according to their boot IDs.
- `received_ns`: u64 original host monotonic receipt time, preserved verbatim.

Only the network caller can attest a not-yet-published candidate's authenticated
full identity and a historical predecessor no longer bound to transport. Runtime
validates the candidate against HELLO and the predecessor's robot/session against
the captured registry object. Available public retained-generation and freshness
evidence must agree, including the predecessor's full boot/kind identity. An
unavailable historical binding does not manufacture such evidence. Receipt time,
IP address, uptime ordering/wrap, matching session IDs and even confirmed same
boot provide no acquisition, localization, motion-continuity or carry permission.

Preparation requires a fresh candidate with distinct control, estimation,
mapping, odometry, map and trajectory owners, no active configuration snapshot,
ready/controller/goal/exploration/manual continuation or sensor-resume intent.
It carries no positive pose, map, trajectory, active configuration or intent.
Only an actual predecessor's public sticky negative localization quality may be
inherited through `inherit_legacy_gap(True)`; failure rejects preparation. Old
owners, registry publication and authority remain untouched. Exact `Ok(None)` is
preparation success, not authentication, readiness or successor publication.
Malformed evidence/candidate state returns INVALID; stale identity/generation
returns STALE; owner failure rejects the candidate. The caller discards failed
candidates instead of reusing partially prepared objects.

After publication, `recovered` requires the same frozen envelope and exact current
registry object, public freshness identity and generation. It captures that
session's estimation owner once, before callbacks. Optional synchronous
`MissionControl.recovered(ServiceEvent)` then captured
`EstimationState.recovered(ServiceEvent)` receive topic `registry`, robot key,
original `received_ns` and the immutable envelope. An absent port explicitly
means no consumer; it is not a claim that the owner processed recovery. Present
ports must return exact `Ok(None)` or a typed `Error(Code)`; noncallable/malformed
or awaitable outcomes reject with INVALID (returned coroutine objects are closed),
exceptions with FAILED, and typed errors propagate. Current object/full identity/
generation are checked before and after every callback. Replacement prevents
later owner delivery and publication, even when wire IDs repeat. An attempted
delivery is not replayable after partial notification or failure. Owners must not
interpret this notification as authority, readiness or automatic mission resume.
Only successful delivery records `session_recovery` and publishes the bounded
registry service event. No controller start, second WELCOME, drive or ready
transition occurs here.

`ConnectionServer.connection_generation(session) -> Result[int]` is a synchronous
retained-ownership query. It returns a nonzero u64 only for the exact registry-
current captured object that still has both its link and policy binding. It also
works during legitimate cleanup with `connected=False`, a closing writer or a
failed policy binding. It is **not** authentication, liveness, send permission,
readiness or successor identity evidence. Replaced, unregistered, retired or
unbound objects return STALE; no allocation or generation rotation occurs.
Runtime captures this result before awaited control disconnect and rechecks the
same object/result immediately before publishing its once-per-generation offline
event. A delayed obsolete cleanup cannot publish the successor offline.

The replacement owner must serialize retirement more strongly than that event
fence. Before retirement, proof or preparation failure leaves the old connection
untouched. Retirement is irreversible: a bounded per-robot slot and one captured
cleanup task are shared by normal and replacement finalizers. Retire old authority
and finish predecessor owner cleanup exactly once while the registry still names
the predecessor; only then publish the prepared successor atomically without an
await. Old authority cleanup is wire-identity-keyed, so publishing earlier can
revoke a same-ID successor. A late finalizer must not invoke cleanup again.
Cleanup failure/timeout or candidate loss after retirement closes the candidate;
it never resurrects the old authority or publishes around unfinished cleanup.
Uncancellable cleanup retains its bounded slot until settled. T08b must implement
and test those lifecycle races; this composition provider makes no such algorithm
claim and does not inspect private transport or owner state to simulate one.

### Optional host consumer admission and opcode context (T21d M14)

`ConnectionServer.command_slot(session, *, command_op=None)` and
`begin_command(session, *, command_op=None)` accept the legacy numeric opcode.
The current provider ignores it and preserves omitted-call behavior. Runtime
passes the actual opcode to both, entering the asynchronous slot before sequence,
pending-command, diagnostic text or recorder mutation. T09b owns priority and the
reserved STOP allowance within the existing eight pending commands; this provider
adds no queue or priority behavior. FleetServer and CLI accept exact integer
capacity1–16, default4; demo defaults to2 and cannot exceed capacity.

A future network owner may implement the optional, synchronous, nonblocking port
`submit_consumer(session, *, topic, received_ns, value, deliver) -> Submit`.
Absence preserves inline delivery. `Submit` describes queue admission/loss only,
not callback completion, persistence, map projection, readiness or authority.
Rejected admission cannot schedule a hidden success. No callback may run until
submission returns, including with an eager task factory: the runtime delivery
guard is armed only after an exact accepted Submit. Malformed/awaitable admission
is rejected; returned coroutines are closed without execution. Optional rejection
increments bounded loss diagnostics and never declares peer death.

The only value is an exact built-in immutable tuple `(kind, payload_bytes)`:
`kind` is exactly `mapping` or `service`; payload is exact bytes, nonempty and
at most65536 bytes of canonical UTF-8 JSON (sorted keys, compact separators,
no nonfinite numbers). Arbitrary objects, subclasses, borrowed frame lists and
Session/map objects are not alternatives. Queue accounting charges **2048 fixed
bytes plus the complete payload length per entry**, including envelope, delivery
guard, bounded scalar/hash/weak-reference metadata and queue bookkeeping. Keep
that charge through in-flight completion, not merely dequeue. Each configured
queue must have finite item, byte and context limits. Callbacks retain only weak
owner/session/config references and bounded scalars/hash; no hidden full frame,
pose, event, Session or map. This is a conservative logical budget, not a claim of
CPython allocator/RSS isolation. Network may not import runtime, mapping or API.

The public grouping `topic` is bounded ASCII: exactly `mapping:tof`, or
`service:<subscription>:<stream>`, where subscription is the canonical nonzero
u64 decimal spelling and stream is one of `state`, `imu`, `tof`, `health`,
`map_revision`. Maximum43 bytes. Context identity is captured transport connection
generation plus **mapping**, or generation plus **subscription**; stream is a
separate per-context topic. Mapping A/B/C share one FIFO because mapping work
uses one global increasing admission ordinal. Distinct subscribers must not
coalesce or drop one another's observations. Bound the number of retained
contexts and remove idle contexts so nonreused subscription churn cannot grow
memory without bound. Parse only these public scalar/envelope fields, never
private delivery-object attributes. Validate matching kind and, for service,
outer topic/subscription/received_ns against the exact canonical body below;
body storage is included in the byte charge.

Service bodies have exactly `subscription`, `topic`, `robot_key`, `received_ns`,
`data`; subscription is the same u64, topic the same stream, robot_key the captured
session key, receipt the original u64 host time, and data bounded JSON. Mapping
bytes are owner-issued opaque canonical work with its own validation; networking
does not infer pose, identity or acceptance from them. `deliver(value)` runs
synchronously on the owner loop and returns Result[None]; errors are loss, not
permission to retry potentially partially applied work. Preserve per-context
FIFO and never substitute newer pose/event data or receipt time.

Admission and callback execution must reject network-owned retirement, closure,
replaced objects and stale generations. In particular `_transport_retiring`
must reject optional work even while `connection_generation` still returns Ok
for cleanup. Runtime uses the public exact `Ok(nonzero_u64)` generation query,
registry/writer/connected/config/reset/owner fences; it does not inspect private
transport state or treat retained-generation evidence as liveness permission.
Network owns its additional retirement fence and queued task cancellation.

M14 defers only validated legacy ToF mapping integration and allowlisted optional
service notifications. Raw STATE/stopped/ACK/control/authority/config admission,
estimator work, legacy pose/history/position and typed Sample mapping stay inline.
Critical HEALTH reaches control before optional publication. Registry/config/reset
service events remain inline. Recorder write/flush/close remain synchronous and
unchanged. A cooperative queue does not isolate arbitrary blocking CPU or disk
callbacks; typed/legacy processing isolation and storage work remain their owner
acceptance (Q015/T13b and T15a), not a claimed outcome of this provider.

### Native requested radio settings and SDK seam (REQ-T10a-1/-2)

Network may consume the optional copied RadioConfig from the existing validated
PolicyConfig context/read hook. Its absence preserves existing behavior. Requested
power-save mode, HT20 bandwidth, fractional dBm, static/DHCP addresses and optional
channel/BSSID hints are distinct from successful SDK application and readback;
network must report failures/mismatches without claiming requested settings were
applied. This provider does not implement that application, retry/fallback policy,
SDK timing or physical RF validation. Q008 write/idle/heartbeat projection remains
outside this addition, and no wire/schema/timer semantics change.

The pinned Arduino2.0.17/IDF4.4.7 public boundary is `WiFi.config(IPAddress,
IPAddress,IPAddress,IPAddress dns1=0,IPAddress dns2=0)->bool`, five-argument
`WiFi.begin(const char*,const char*,int32_t,const uint8_t*,bool)->wl_status_t`,
and the functions declared by `<esp_wifi.h>`:
`esp_wifi_set_ps(wifi_ps_type_t)`, `esp_wifi_get_ps(wifi_ps_type_t*)`,
`esp_wifi_set_bandwidth(wifi_interface_t,wifi_bandwidth_t)`,
`esp_wifi_get_bandwidth(wifi_interface_t,wifi_bandwidth_t*)`,
`esp_wifi_set_max_tx_power(int8_t)`, `esp_wifi_get_max_tx_power(int8_t*)`, all
returning `esp_err_t`. Use the real public header, not private fallback declarations.

The shared synthetic SDK supplies these exact callable types, status/failure
controls and copied address/BSSID observations. Its explicit five-argument begin
delegates to the unchanged instrumentable two-argument method. Prior setSleep,
setTxPower and legacy begin behavior remain unchanged. Set/get failures leave
stored/readback outputs unchanged; tests can independently supply mismatching
readback. Three assigned shared/control builders emit the header now; the five
network-owned builders add only header emission after provider acceptance.
These inert test settings do not imply radio side effects or physical evidence.


### Optional native transport retirement (T21d M18 / Q017)

`protocol::Result fleetBindTransportRetirement(protocol::Result (*retire)())`
binds one application-lifetime, bounded synchronous nonreentrant callback before
fleetBegin. Invalid, duplicate or late binding latches conservative STOP fallback
for the boot, including a previous binding. Existing fleetBegin overloads remain
unchanged. App binds control::transportRetired only under implemented-owner
`RRV2_CONTROL_LOCAL_API` literal1; this adds no wire capability or authority.

Ordinary Wi-Fi loss, EOF/socket I/O failure, connect/handshake deadline, send
no-progress deadline and peer silence retire the current generation first,
then close and clear the socket, identity admission, policy, action/reply/RX/TX
queues, sensor request and replay context before invoking the owner once.
Public fleetCurrentSession is already unavailable, leaving query outputs
unchanged. Callback gets no borrowed mutable connection and cannot publish a
replacement or reenter fleetBegin/fleetPoll. Retry deadlines/queue policy remain
network-owned and unchanged. A repeated close with no transport does not notify.

Valid OK means the control owner successfully revoked remote authority and
aborted session-scoped configuration staging/pending remote operations, and
processed this retirement, not that networking grants, renews or resumes local
motion. Only an already explicitly authorized local_safe policy with current
safety/lease evidence may continue under the owner's decision. Error results
fall back to unconditional stop; malformed/reentrant callbacks additionally
latch fallback. Protocol/policy/authentication/framing failures, OTA and explicit
fleetStopSession bypass the permissive retirement path and stop. With a bound
local adapter, explicit fleetStopSession also stops when no socket remains.
With no adapter, exact legacy stop-before-close ordering and repeated-close
behavior remain unchanged. Normal loss with a healthy adapter instead closes
fully before its callback; neither path invokes local start.
