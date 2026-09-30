# Local diagnostic events and health

T06a owns `include/network/diagnostics.h` / `src/network/diagnostics.cpp`;
T06b owns `rrv2.transport.diagnostics`. These local APIs do not require negotiated
v2. Boot identity is generated once by the network diagnostic owner and exported
for subsequent wire negotiation; never regenerate it on reconnect.

Planned firmware signatures:
`void diagnostics::begin(uint64_t boot_id, size_t event_capacity, size_t byte_capacity)`;
`bool diagnostics::emit(const Event&)`; `Health diagnostics::snapshot()`;
`size_t diagnostics::replay(uint64_t after_id, Event* out, size_t capacity, Loss& loss)`.
`begin` binds once on setup; emit copies to a fixed ring, never blocks or allocates;
if called from timer/ISR it uses a dedicated safe bounded ingress or rejects,
never takes a blocking task mutex. Replay copies ≤caller capacity in event-ID order;
after_id older than ring retention returns an explicit lost interval. Ring full
evicts oldest whole event, increments loss. Capacity and bytes come from config/
compiled budget, not an unbounded vector. Host
`create_diagnostics(limits:Limits)->Diagnostics` has
`emit(event:Event)->Submit`, `snapshot(identity)->Health`,
`replay(identity,after_id:U64,limit:U32)->tuple[tuple[Event,...],Loss|None]`.
All run on the network owner loop; factory starts no socket/thread.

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
