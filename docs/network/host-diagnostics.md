# Host link and scheduler diagnostics

`ConnectionServer.diagnostics` owns one bounded `Diagnostics` instance. It is
constructed without tasks or I/O. After the listener starts, the transport
explicitly starts one 100ms scheduler probe; shutdown cancels/awaits it and closes
the store even if application cleanup fails. Probe-start failure closes the bound
listener. It never schedules a task per robot or awaits a peer writer.

Use these **read-only in-process operations on the network event loop**:

```python
epoch = server.transport.diagnostic_epoch(session)  # immutable handle or None
health = server.transport.diagnostics.host_snapshot(epoch)  # Ok(HostHealth)/Error
history = server.transport.diagnostics.host_replay(epoch, after_id=0, limit=32)
usage = server.transport.diagnostics.usage()
```

For a `ConnectionServer` directly, omit `.transport`. These values are detached
frozen records, not a live Session, writer or mutable counter dictionary. They
are available to code running in this process; no remote diagnostic endpoint or
existing CLI command is implied. The persistent client API remains later work.
`reset(epoch)` is a separate explicit mutation; reading does not reset anything.

## Time, identity and accepted observations

HostEpoch retains the exact LegacyIdentity or Identity and an instance-local
increasing connection generation. Legacy boot remains unknown. Every admitted
reconnect gets a new generation even if the wire session repeats; negotiated
identity selection opens another epoch instead of rewriting old events. Closed
and evicted epochs cannot update a replacement. Event IDs increase per epoch
across measurement resets. Host timestamps are monotonic nanoseconds, never
firmware uptime, UTC, physical acquisition times or a fabricated boot clock.

Complete RX frames count only after identity, authentication, selected-policy
execution and any required legacy payload handler succeed. Rejected payloads,
policy closes and stale sequence values do not advance diagnostic RX/gap anchors.
Existing transport policy and legacy counters retain their original behavior.
Forward u32 sequence delta must lie strictly between zero and 2^31; gap is delta-1.
A gap is a missing host-visible sequence value, not proof of RF packet loss.

Receipt time, connection epoch and measurement epoch are captured immediately
after the read. Delayed handler acceptance uses that time for ACK latency and
is rejected across a reset or epoch replacement. A command first written after
that receipt cannot match the ACK. Events are ordered by admission IDs;
`observed_ns` can precede a previously admitted scheduler event after a callback
await. This preserves truthful receipt timing without admitting rejected data.
Unknown/duplicate ACKs are counted, including unknown ACKs rejected by a legacy
handler, without counting those rejected frames as accepted RX.

TX byte count includes complete encoded frames successfully handed to
`writer.write`, including framing. It does not mean drain, remote reception or
execution succeeded. ACK correlation begins immediately before that first write
attempt and is keyed by epoch, measurement epoch and command sequence. A match
is consumed once; the measured delay is send-attempt-to-receipt, not radio RTT.
Drain can still be pending when an ACK arrives. Failures retire unconsumed
correlations, and cancellation/failure releases write-observation gauges.

Queue bytes/age represent full encoded frames whose `writer.write`/`drain`
operation is in progress. They are distinct from asyncio's socket buffer and
from the application's pending ACK dictionary. Sampling never awaits drain.
A peer stalled in drain cannot suppress another peer or a scheduler sample while
the event loop remains runnable. A synchronously blocked event loop delays all
work; the next probe reports that lateness without catch-up bursts.

Rates equal bytes*1e9/(observed_ns-reset_at_ns); zero elapsed time yields None.
Reset advances the measurement epoch and clears RX/rate/latency/gap accumulators,
retiring correlations with explicit loss. Actual pending write bytes and ages
remain; their older completions cannot add fresh TX/ACK counters. A small lifetime
sequence high-water fence prevents ambiguous correlation after command sequence
reuse or u32 wrap. Such commands are still sent under unchanged policy, but their
ACKs remain uncorrelated until a new connection epoch. This deliberately favors
unknown latency over matching a stale duplicate. Backward/out-of-domain clock
reads reject measurements with INVALID, never negative latency or rate.

## Bounds, loss and local numeric vocabulary

Default Limits are 512 retained items and 1MiB. Concrete hard caps are 16 epochs,
128 events globally, 16 outstanding write observations per epoch and eight ACK
correlations per epoch; the item/byte budget can reduce these further. Charges
conservatively include Python scalar, tuple, dictionary/list and record overhead:
4096 bytes of service storage, 4096 per epoch, 4096 per event, 1024 per write anchor
and 1024 per correlation. Tiny budgets below service storage are rejected before
construction. Tests compare reachable retained data size against charged storage.
Dependency handles (clock/sleep) and immutable snapshots retained by callers are
outside owned retention; scans and replay scratch space are bounded by these caps.

Whole oldest events are evicted to make room and report inclusive lost ID ranges
through `Loss(topic='host-diagnostics',...,reason=FULL)`. Lifetime retention loss
survives measurement resets. A full store rejects tracking without changing
transport admission. `Usage` reports charged items/bytes, whole-epoch evictions,
correlation loss and rejected/evicted write observations. Such loss makes tracking
incomplete; it must not be presented as proof of an empty transport queue. Bounded
disconnected epochs may be evicted; querying them returns STALE, never an empty
successful history. Unknown future generations return NOT_READY. Closed services
reject host_snapshot/host_replay/submission/start operations with CLOSED.
Counters saturate at their specified U64/U32 maximum; identity/event/measurement
ID exhaustion rejects admission instead of wrapping.

HostSource is a closed local namespace: transport=101, writer=102, scheduler=103.
HostField is also local: packet_count=1001, sequence_gaps=1002, rx_bytes=1003,
tx_bytes=1004, ack_count=1005, ack_unknown=1006, ack_correlation_lost=1007,
ack_latency_ns=1008, queue_bytes=1009, queue_high_water_bytes=1010,
queue_age_ns=1011, loop_delay_ns=1012, retention_dropped=1013,
correlated_command_seq=1014. At most16 distinct integer fields are permitted.
Category/reason use the contract's link/queue/worker and snapshot/start/reject/
disconnect/failure/release vocabulary. No host field enters device HEALTH or
reuses device metric IDs1–17. No credential, endpoint, arbitrary string, payload,
firmware description or exception text is stored in host diagnostic records.

Firmware ring ingestion/export remains T09a/T21b. This host store cannot currently
fetch or infer T06a Wi-Fi reason, RSSI, reset or device-ring events. Host time may
correlate simultaneous gaps, write stalls and scheduler delay; it cannot alone
identify a router, interface, firmware, cable or RF failure as the cause.

## Read-only host-interface investigation

Do this on the host, with human interpretation. Record the OS and observation
window, then compare host epoch/time-aligned diagnostic events for affected and
unaffected robots. Preserve both a healthy interval and the incident interval.
Record whether the event loop probe was late, whether writes were pending, and
whether the host saw disconnects concurrently. Do not reset metrics mid-incident.

On macOS, inspect interfaces, counters, route and interface mapping:

```sh
ifconfig -a
netstat -ib
netstat -rn -f inet
route -n get default
networksetup -listallhardwareports
```

On Linux, the corresponding read-only observations are:

```sh
ip -brief address
ip -s link show
ip route show
```

Repeat the same inspections after the incident and compare address presence,
interface state, byte/error counters and default-route changes. Note the host
monotonic and UTC timestamps separately if combining external captures; do not
pretend the clocks are the same or backdate device measurements. A missing host
address and coincident robot disconnects establish correlation, not which event
caused the other. Preserve source observations and unknowns separately.

These are inspection commands, not a collection script. Review/redact local
addresses, hardware identifiers, user paths and any unrelated sensitive output
before sharing. Do not read fleet-local credentials. This procedure does not
change router configuration, interface addresses/routes, Wi-Fi sleep/power,
firewall rules or transport timeouts; it does not restart services, ping robots,
run traffic/load tests or operate hardware. Those experiments require their
separately assigned qualification work.

## Inert policy selection seams (REQ-T21b-1)

`ConnectionServer(..., *, policy_factory=None)` dynamically resolves the existing
`protocol.create_policy` when None, or invokes the supplied factory with private
Credentials for each connection and the existing unbound write fallback. Factories
are per server, not global monkeypatches. Existing framing/default v1 behavior is
unchanged. This card does not add policy options or actual negotiation.

The six-argument `fleetBegin(..., hooks, configurePolicy)` calls the optional
`bool(SessionPolicy&)` callback after feature binding and before identity/radio/
OTA/socket startup. False leaves networking disabled. Existing overloads forward
nullptr; no capability is advertised implicitly. The callback is startup-only,
not a live reconfiguration API. Actual negotiated policies, their configuration
methods and truthful capability advertisement remain T21b.
