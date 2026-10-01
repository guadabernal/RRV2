# Firmware link diagnostics

`fleetBegin` binds the existing once-per-boot ID and MAC-derived robot ID to
`diagnostics::start`. Reconnects only replace the session ID. The initial event
records the ESP reset reason; `fleetPoll` drains SDK events even while offline.
No connection/retry, transport deadline, motion lease, packet format or queue
admission policy changes are introduced here.

## Records and access

Include `network/diagnostics.h`. From the network owner loop,
`diagnostics::snapshot()` returns detached health and
`diagnostics::replay(after_id, output, capacity, loss)` copies retained events in
increasing event-ID order. Replay does not consume records. `Loss` identifies the
inclusive interval of evicted event IDs newer than the supplied cursor. Advance
the cursor to the last returned event ID; an empty retained ring can still report
loss. A zero output capacity reports retention loss without copying. A cursor
at or beyond the last issued ID returns no events/loss. IDs never wrap: admission
rejects at UINT64_MAX. IDs denote ring admission order; callback timestamps denote
occurrence and can precede records admitted directly by the owner loop.

The fixed owned `Event` copies identity, time, bounded numeric metrics and local
`Detail`. `sdkSymbol(event)` returns a constant allowlisted SDK name or `UNKNOWN`;
the numeric SDK code is always retained. Source distinguishes Wi-Fi driver
reasons, Arduino IP events, TCP errno and reset reasons. The Wi-Fi reason names
match the installed pinned ESP-IDF 4.4.7 `wifi_err_reason_t` definition, including
unknown-code fallback. No SDK strings, SSIDs, passwords, tokens, BSSIDs, IP
addresses, raw frames or pointers enter this ring. The existing unrelated app
Wi-Fi log is outside this module; this redaction guarantee describes these
new diagnostic records, not every historical log in the repository.

`Detail` distinguishes association/IP acquisition/loss; TCP attempts/connection,
socket/connect/receive/send failures, peer close, ordinary session close,
authentication/framing/policy rejection, connect timeout, WELCOME timeout and
send stall. Timeout records retain source=application and reason=timeout; no
synthetic errno is invented. Legacy command rejection still sends its original
ACK and retains the original connection behavior. `select`, `fcntl` and socket
option errors are observed without introducing new close/retry decisions.

RSSI is sampled only with `WL_CONNECTED` and -127 <= RSSI < 0; zero and out-of-range
values do not overwrite the last good sample. Records include its age only when
the sample predates the event. Health retains the sample and its monotonic device
time during outages. Queue metrics describe unsent transport bytes, byte high
water and saturating signed-64 diagnostic frame drops; the legacy 32-bit
public counter retains its existing wrapping behavior. Reconnect count excludes the first successful connection.
Reset reason, free/minimum heap, source and applicable metrics are copied as
numeric fields. Camera/worker fields are reserved; this card emits no assertions
about their health. SDK callback event metrics other than occurrence/session are
an owner-loop snapshot at drain time, not an atomic historical hardware sample.

## Bounds and execution

The ring statically reserves 16 events. `begin(boot_id,event_capacity,byte_capacity)`
binds once, clamps to 16 and to `byte_capacity / sizeof(Event)`; unused budget
cannot allocate memory. A zero/sub-record budget retains nothing and explicitly
reports admitted-event loss. Ring overflow evicts one oldest whole record. There
are no unbounded strings, vectors, allocations, locks, sockets or log writes in
emit/replay/callback processing. The native proof enforces Event <=432 bytes and
ring <=6912 bytes; ESP32-S3 object inspection reports a 5888-byte ring (368 bytes/event),
384-byte ingress and 136-byte health value. These are ABI sizes, not a wire format.

Arduino dispatches Wi-Fi callbacks on its single event task. That sole producer
copies only a timestamp, atomic current-session value, enum/detail, SDK code and
numeric source/reason into a separate 16-slot SPSC ingress. Lock-free 32-bit
release/acquire indexes publish full records and release slots after copying.
The consumer drains at most the published 16-entry snapshot per poll. Full ingress
drops the newest callback and increments a saturating counter, later represented
by one `ingress_overflow` event with metric7=ingress drops. `Health.ingress_dropped`
remains available even if that overflow record is evicted. Callback loss is not
falsely represented as a known event-ID interval: IDs are assigned at ring
admission. `Health.event_evictions` separately counts retained-event losses.
All other public operations require the single network owner loop; they are not
cross-task locks. ISR emit/replay and SDK-callback ingress are rejected, without
blocking. The Arduino callback registration itself happens once during setup.

## Delivery follow-up and limits

T06a has **local C++ snapshot/replay access only**. It does not transmit the ring,
add a USB command, call `fleetSendLog`, or activate negotiated HEALTH. The protocol
contract reserves negotiated wire serialization for T21b. Operator delivery is
assigned to existing T09a by main `0c6f05e` (D100/Q004): bounded retained-event and
loss replay via redacted LOG or an approved equivalent, preserving original
boot/session identity inside each record, avoiding current-session HEALTH
relabeling, recursive diagnostic logs and control starvation. Until that work
lands, operators cannot fetch this ring through existing fleet clients.

## Verification

`host/tests/network/test_firmware_diagnostics.py` compiles the production network
and diagnostic translation units with deterministic fake Wi-Fi events and socket
outcomes, ASan and UBSan. Its scenarios cover association/IP event order,
last-good RSSI through outage/reconnect, original boot/session attribution, reset
reason, errno/source/symbol mapping, queue accounting, callback-only enqueue,
redaction canaries, ingress overflow/reuse, ring replay/loss and byte budgets,
ISR rejection, malformed/auth/policy rejection and the original deadline edges.
Native object checks enforce bounded static stack use and absence of allocation
symbols. Shared foundation policy scenarios remain enabled without assertion
changes. These are software and compilation checks; no physical radio,
reconnect latency, safety or deployed firmware outcome is claimed.
