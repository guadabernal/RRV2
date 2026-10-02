# Local diagnostic events and health

T06a owns `include/network/diagnostics.h` / `src/network/diagnostics.cpp`;
T06b owns `rrv2.transport.diagnostics`. These local APIs do not require negotiated
v2. Device boot identity is generated once by the firmware network diagnostic
owner and exported for subsequent wire negotiation; never regenerate it on
reconnect. Host-local connection/measurement epochs below are separate values,
not substitutes for device boot identity.

Planned firmware signatures:
`void diagnostics::begin(uint64_t boot_id, size_t event_capacity, size_t byte_capacity)`;
`bool diagnostics::emit(const Event&)`; `Health diagnostics::snapshot()`;
`size_t diagnostics::replay(uint64_t after_id, Event* out, size_t capacity, Loss& loss)`.
`begin` binds once on setup; emit copies to a fixed ring, never blocks or allocates;
if called from timer/ISR it uses a dedicated safe bounded ingress or rejects,
never takes a blocking task mutex. Replay copies ≤caller capacity in event-ID order;
after_id older than ring retention returns an explicit lost interval. Ring full
evicts oldest whole event, increments loss. Capacity and bytes come from config/
compiled budget, not an unbounded vector. These Event/Health records describe
device observations; host-local observations use the distinct contract below.

`Event(identity, event_id:U64, occurred_us:DeviceUs, received_ns:MonoNs|None,
utc_ns:U64|None, category:Category, reason:Reason, source:Source, reset_reason:I32|None, sdk_code:I32,
metrics:tuple[Metric,...])`; identity session may be absent before connection,
but robot/boot are present. IDs increase per boot. `Metric(id:U16,value:I64)`;
≤16 metrics, no arbitrary string values. Categories: 0 link, 1 queue, 2 worker,
3 sensors, 4 camera, 5 control, 6 config, 7 storage. Reasons: 0 snapshot,
1 started, 2 stopped, 3 timeout, 4 rejected, 5 disconnected, 6 recovered,
7 overflow, 8 failure, 9 grant, 10 released. Reason explains category;
SDK integer remains separate, never guessed as an application category.

`Health(identity,last_good_rssi_dbm:I32|None,last_good_rssi_us:DeviceUs|None,
free_heap_bytes:U32,minimum_heap_bytes:U32,queue_bytes:U32,queue_high_water:U32,
dropped:U64,reconnects:U64,worker_failures:U64,camera_state:U8)` is detached.
Metric IDs: 1 RSSI dBm, 2 RSSI sample age us, 3 free heap bytes, 4 min heap bytes,
5 queue bytes, 6 queue high-water bytes, 7 dropped, 8 reconnects, 9 worker failures,
10 camera state, 11 authority owner, 12 authority epoch, 13 authority expiry us,
14 correlated command seq, 15 config epoch, 16 source, 17 reset reason.
`Source` = 0 application, 1 wifi_driver, 2 ip_stack, 3 tcp_errno, 4 scheduler,
5 camera_driver, 6 sensor_driver, 7 reset_controller, 8 storage_worker. Source
identifies the namespace of sdk_code, so Wi-Fi reason 15 is never TCP errno 15.
Boot events carry source=reset_controller and the SDK reset reason as metric17.
Every wire event includes metric16; missing source is invalid. Metric values are signed64 except
IDs 11–13 interpreted as raw u64 bits; counters otherwise saturate at INT64_MAX.
A missing metric is unknown, never zero. RSSI is retained with sample age through
outages. No SSID, credential, token, raw packet or unredacted SDK text is recorded.

Wire HEALTH body (after fleet-v2 prefix) is count:u8 then count repetitions of
`<HQ>` metric ID/value bits; count≤16, exact length=1+10*count, no duplicate or
unknown metric IDs. Identity/time/event fields come from envelope/prefix; UTC and
host receipt remain local capture metadata. Authority grant events require
metrics 11–15 and category=control/reason=grant; client accepts them only against
its pending authenticated acquire request and matching config/hash from session.
This serialization waits for T21b; local ring/replay remains usable before it.
T02g must expose an owner-local boot/setup hook without changing startup timing.


## Host-local diagnostics (REQ-T06b-1)

T06b implements the following **distinct owner-local immutable records** in
`rrv2.transport.diagnostics`. They are not shared protocol `Event`, `Metric`,
`Health`, or HEALTH payloads. No device metric ID1–17, shared identity type or
wire layout changes. Receiving device-ring events remains T09a/T21b work.
The original host device-event operations `emit(event:Event)->Submit`,
`snapshot(identity)->Health`, and
`replay(identity,after_id:U64,limit:U32)->tuple[tuple[Event,...],Loss|None]`
remain the future device-ingestion interface, operating on the network owner
loop with the shared device records above. The separately named host operations
below satisfy T06b; neither interface privately redefines shared Event/Health.
Neither a host observation nor a local epoch establishes device readiness,
physical failure cause, firmware boot continuity, or authenticated configuration.

`HostEpoch(identity:LegacyIdentity|Identity,generation:U64)` contains the exact
available immutable transport identity and a nonzero host-allocated connection
generation. Generations increase for the lifetime of this Diagnostics instance,
never wrap/reuse, and change on every admitted connection even if robot ID and
wire session ID repeat. They are scoped to this instance/process, not persistent
fleet or device epochs. A legacy identity retains unknown boot continuity: never
invent a boot ID, change LegacyIdentity into Identity, or infer boot from uptime.
An upgrade that supplies a different identity produces a new HostEpoch; retained
records keep their original identity/generation. No mutable Session is stored in
or exposed by these records.

`HostEvent(epoch:HostEpoch,measurement_epoch:U64,event_id:U64,
observed_ns:MonoNs,category:U8,reason:U8,source:U8,
metrics:tuple[tuple[HostField,U64],...])` is detached and immutable. Event IDs are
nonzero, strictly increasing per HostEpoch across measurement resets, and never
wrap/reuse. `observed_ns` is host monotonic observation time, not DeviceUs or UTC.
At most16 distinct numeric host fields are present. Missing values mean unknown,
never implicit zero. HostField is an owner-local closed enum of packet_count,
sequence_gaps, rx_bytes, tx_bytes, ack_count, ack_unknown, ack_correlation_lost,
ack_latency_ns, queue_bytes, queue_high_water_bytes, queue_age_ns,
loop_delay_ns, retention_dropped, and correlated_command_seq. Its local numeric
representation is not a device Metric ID and must never enter the device HEALTH
serializer. A correlated command sequence fits U32; all other values fit U64.
Categories/reasons may use the existing numeric category/reason vocabulary for
link, queue and worker observations; source is a separately named host-local
namespace (transport, writer, scheduler), never a guessed Wi-Fi/SDK source.
T06b documents its closed numeric enum mapping; arbitrary numeric codes, strings,
raw packets, credentials, endpoints and unredacted exception text are rejected.

`HostHealth` contains `epoch:HostEpoch`, `measurement_epoch:U64`,
`connected:bool`, `connection_started_ns:MonoNs`, `reset_at_ns:MonoNs`, and
`observed_ns:MonoNs`, plus the following bounded numeric fields. It is a detached
snapshot, never a live dictionary, Session/socket handle or mutable counter view.

| Fields | Domain and meaning |
|---|---|
| packet_count, sequence_gaps | U64 complete accepted inbound frames and inferred missing forward sequence values |
| rx_bytes, tx_bytes | U64 encoded frame bytes, including framing; RX counts accepted complete frames, TX counts bytes handed to the transport writer |
| rx_bytes_per_s, tx_bytes_per_s | F64 or None, finite nonnegative byte rates since this measurement reset |
| ack_count, ack_unknown, ack_correlation_lost | U64 matched replies, replies without a unique live correlation, and discarded/missing outgoing correlation records |
| last_ack_latency_ns, max_ack_latency_ns | U64 or None, host-observed matched ACK latency |
| queue_bytes, queue_high_water_bytes | U32 live pending host-write bytes and maximum observed bytes in this measurement epoch |
| oldest_queue_age_ns | U64 or None, age of the oldest pending host write; None when no pending write is known |
| last_loop_delay_ns, max_loop_delay_ns | U64 or None, actual host scheduler lateness measured by the probe |
| retention_dropped | U64 event retention loss for the entire HostEpoch, not reset with measurement counters |

All counters saturate at their declared upper bound; they never wrap into small
values. Event/generation/measurement ID exhaustion instead rejects further
admission/measurement with an explicit error rather than reusing identity.
Rates use `bytes * 1e9 / (observed_ns - reset_at_ns)` in the host clock domain;
a zero interval yields None. No division by device uptime, wall clock or another
connection's start time is allowed. The owner uses an injectable monotonic clock
for deterministic tests; backward or out-of-domain readings must not produce
negative ages/latencies, fabricated rates or mutations of a newer epoch.

Packet-gap accounting follows the selected wire sequence domain: for v1 u32,
only `0 < delta < 2^31` is forward, and the inferred gap is delta-1. Duplicate,
stale/ambiguous and rejected frames do not create enormous gaps or advance a
fresh anchor. These are observations of the host-visible stream, not evidence
of physical packet loss or robot failure. T06b does not change existing replay,
command, reconnect, timeout or motion policy while measuring them.

ACK correlation is bounded and keyed by HostEpoch, measurement epoch and the
outgoing command sequence. Record the monotonic start at the first attempt to
hand that command's encoded bytes to the writer; compute latency at ACK receipt,
not after an application callback or a blocked drain completes. This measures
host-observed send-attempt-to-reply time, not radio round-trip time or firmware
execution duration. A correlation is consumed once. Unknown/duplicate ACKs,
sequence reuse that prevents unique correlation, correlation-capacity rejection,
write failure and reset/disconnect cleanup are explicitly counted; no stale ACK
may match a newer connection/reset epoch. Correlation eviction/rejection changes
only diagnostics, never command admission or legacy pending-ACK behavior.

Queue metrics describe tracked pending host writes from admission through their
completion/failure, counting each full encoded frame once. They are not an
assertion of peer receipt, TCP acknowledgment, radio delivery or queue priority.
T06b records which transport observation supplies that admission/completion;
asyncio write-buffer size, application queue depth and command-ACK backlog must
not be silently conflated. Partial/failed writes retain truthful loss/error
observations without becoming successful delivery. No diagnostic measurement
waits for one peer's writer or changes write deadlines.

## Host lifecycle, reset and retention

`create_diagnostics(limits:Limits)->Diagnostics` constructs one bounded service
for its owning transport instance. The factory starts no task, thread, timer,
socket, subscription or network probe. All mutation and snapshot/replay execute
on that instance's network-owner event loop; cross-thread callers marshal onto
it. Only detached immutable values cross the interface. The transport lifecycle
explicitly starts its scheduler probe after successful service startup and
awaits its stop/closure on shutdown or partial-start failure. A read-only query
or constructor must never implicitly start it.

The owner exposes these operations (ordinary rejection uses shared Result/Code):

- `host_snapshot(epoch:HostEpoch)->Result[HostHealth]`.
- `host_replay(epoch:HostEpoch,after_id:U64,limit:U32)->Result[tuple[tuple[HostEvent,...],Loss|None]]`.
- Explicit probe `start_probe(period_ns:U64)->Result[None]`, idempotent
  `async stop_probe()->None`, and idempotent `async close()->None`. Starting a
  second probe must not create a duplicate worker; closed instances reject start.

T06b supplies bounded owner-local connection/observation/reset entry points; they
may not take a broad Session/socket as a retained diagnostic value. Each current
HostEpoch starts with a nonzero measurement epoch. Measurement reset advances
that epoch, records its new reset timestamp, and clears measurement accumulators,
sequence/rate anchors and ACK correlation. In-flight correlations discarded at
reset are reported as correlation loss. Live queue gauges remain truthful to
actual pending writes and do not cancel transport work; prior-epoch completions
cannot update fresh ACK/rate accumulators. Retained HostEvents keep their original
HostEpoch, measurement epoch, event ID and observation time. Reset never relabels
history or restarts event IDs. Retention-loss bookkeeping is lifetime-per-epoch
and remains intact. Disconnect marks that epoch disconnected and retires pending
correlations; reconnect always allocates a new generation. Late callbacks cannot
update the replacement, even when the wire session ID repeats.

Limits apply to the entire service's retained epochs, events, correlation entries,
write-observation anchors and bytes, including metadata and container overhead.
T06b must declare/test concrete caps derived from Limits; no unbounded map of
old connection generations is allowed. Event admission copies immutable numeric
values only, with bounded work and no disk/network wait. Rings evict oldest whole
events and count loss. Replay returns at most the requested/configured count and
byte budget in increasing event-ID order, with the original epoch metadata. An
`after_id` older than retained history yields an explicit Loss interval/count in
that HostEpoch (`topic=host-diagnostics`); an evicted/unknown epoch is an explicit
not_ready/stale result, never an empty successful history pretending zero loss.
Whole-epoch eviction and correlation loss must also be observable in bounded
owner bookkeeping. Closed services return closed for new queries/submissions.

Probe scheduling has a positive bounded period and compares scheduled wakeup
with actual host monotonic wakeup; delay is nonnegative lateness. It publishes
last/max delay without catch-up task bursts or a separate unbounded task per
robot. Probe callbacks, observation hooks and replay never await a slow writer.
A stalled peer therefore cannot suppress other peers' diagnostic updates or
probe samples while the event loop is runnable. Measured concurrent gaps/delay
may be correlated by host time but do not prove a hardware/router root cause.
T06b tests this with deterministic clocks, reset/reconnect fencing, bounded
retention loss and a stalled fake writer while retaining the complete policy
suite. Host-interface investigation procedures remain read-only; this contract
does not authorize router/interface reconfiguration or active traffic experiments.

### Retained host epoch inventory for persistent clients

`Diagnostics.host_epochs() -> Result[tuple[HostEpoch,...]]` exposes at most16
retained immutable epoch handles ordered by diagnostics generation. It allocates
only that bounded tuple, starts no probe, and returns CLOSED after owner close.
Connected epochs cannot be silently replaced to make inventory room; existing
admission FULL and oldest-disconnected eviction rules remain unchanged. Inventory
does not imply any epoch is connected/current, and is independent of runtime
connection-generation identity. Repeated wire IDs still have distinct retained
HostEpoch generations. Eviction remains observable through Usage and old-handle
STALE, not an empty replay or cursor reassignment.

The optional `ClientReads` adapter exposes this inventory plus existing
`host_snapshot`, `host_replay`, and `usage` under runtime CLOSED guards. Snapshot
and replay require an exact HostEpoch type; invalid types are INVALID. Replay
accepts exact U64 cursor and integer limit0–128 only (booleans excluded), returning
at most128 events, each with at most16 numeric metric pairs. Existing conservative
4096-byte event accounting, fixed health/usage fields, retention item/byte limits
and explicit Loss remain authoritative; no raw LOG/text/credentials enter these
values. No client-selected arbitrary field/object filter or mutable owner view
is provided. Event IDs, original HostMonoNs receipt observations and measurement
epochs retain their meanings; these reads cannot establish device boot/acquisition
time, localization continuity or live readiness. Old exact handles keep their
historical data until eviction/close; they never alias a successor's cursor.
