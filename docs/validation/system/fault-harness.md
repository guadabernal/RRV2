# Application fault harness

The fault harness supplies reusable test tools in `rrv2.simulation.faults`,
`rrv2.simulation.proxy` and `rrv2.simulation.peer`. The original `SimRobot`,
`demo_profiles` and compatibility `fleet_sim` imports are unchanged.

These tools model application messages. Dropping a whole frame models a silent
application loss; it does **not** claim to reproduce TCP packet loss, retransmit
behavior, RF congestion, physical motion, thermal recovery or conference scale.
Bandwidth is whole-frame serialized throughput, not fragment delivery. FIFO is
preserved independently in each direction except deliberate stale ACK replay.
No system traffic shaping, interfaces, routing or kernel settings are modified.

## Deterministic fake-time link

```python
from rrv2.protocol.contracts import Frame
from rrv2.simulation.faults import FaultLink, Faults, SECOND

link = FaultLink(seed=73,
    up=Faults(delay_ns=3 * SECOND, jitter_ns=SECOND,
              loss_ppm=100_000, bytes_per_second=1024),
    down=Faults(ack_delay_ns=5 * SECOND, ack_replay_ns=10 * SECOND))
# up is device -> host; down is host -> device. For delayed device ACKs,
# set ack_delay_ns / ack_replay_ns on up instead.
frame = Frame(6, 1, 1, 1, 0, b'synthetic log')
result = link.submit('up', frame, now_ns=0)
observations = link.take(now_ns=10 * SECOND)
health = link.stats
link.close()
```

`submit` returns `Ok('queued')`, `Ok('lost')`, `Ok('blackholed')`, or
`Error(FULL|INVALID|CLOSED)`. Invalid settings/frame/time types raise a fixed
`ValueError` without packet contents. A queued result is not delivery or
application acceptance. `take` returns immutable `Delivery` values with the
scheduled `due_ns`, exact frame bytes and a replay flag. `next_due_ns` permits
jumping a fake clock directly; `max_items` bounds a consumer's in-flight batch.
No real clock is read. Time must never decrease and is bounded to u64 ns.

Seeds use private RNGs, one per direction. Given identical configuration and
submission/time order, results repeat without touching Python's global RNG.
Loss is integer parts per million; jitter is uniformly sampled from zero through
its configured inclusive maximum. Delay is added after whole-frame serialization;
a later ordinary frame cannot overtake an earlier one. ACK delay applies only to
kind4. ACK replay creates exactly one later copy with unchanged sequence, session,
boot and payload; it cannot accidentally manufacture a fresh acknowledgment.

`half_open('up', True)` swallows new uplink submissions and uplink frames becoming
due while blocked, while downlink remains usable. It neither sends EOF nor closes
the session. Set it false explicitly to recover. Outbound traffic is not simulated
peer proof. `close()` discards pending messages with counted loss; it is idempotent.
Use a new link for a new connection. Deliberately retained old `Delivery` values
can be submitted to a replacement link to test stale identity rejection.

Default queue limits are128 frames/262144 logical encoded bytes per link;
validated maxima are1024 frames/4MiB. An ACK replay reserves both copies atomically.
Full queues reject incoming frames without evicting retained frames. Metrics
saturate at u64, exhausted insertion identity fails closed, and a deadline overflow
returns INVALID without queue growth. Python object/allocator overhead is additional
but bounded by the frame cap; these are logical budgets, not measured RSS limits.

## Loopback adapter and existing simulator

`FaultProxy` starts no sockets/tasks on construction. Explicit `await start(host,
port)` accepts only a literal loopback target and listens on127.0.0.1 with an
OS-assigned port. Point the existing `SimRobot.run('127.0.0.1', proxy.port)` at it,
or use the stopped `ProtocolPeer` described below. Always `await proxy.close()`
in `finally`; concurrent close callers join the same cleanup task.

```python
from rrv2.simulation.proxy import FaultProxy

proxy = FaultProxy(seed=17, up=Faults(delay_ns=20_000_000), max_connections=4)
await proxy.start('127.0.0.1', simulated_fleet_port)
try:
    # Start explicitly owned simulated clients using proxy.port here.
    proxy.half_open('down', True)
    # Advance the test / observe public session diagnostics, then recover:
    proxy.half_open('down', False)
finally:
    await proxy.close()
```

At most16 connections persist; each owns two separately bounded directional
links, four pump tasks, and up to one4130-byte in-flight frame per writer. Stream
readers use8192-byte limits; asyncio/TCP buffering is additional. Headers are
validated before reading a body. The configured write/connect timeout defaults
to5 seconds and is bounded1–60 seconds; silent readers intentionally remain open
for half-open tests until the caller closes the proxy. Queue exhaustion or
malformed/truncated framing closes that connection. There is no packet-content
logging, and Delivery repr hides raw bytes. Authentication remains at endpoints;
the proxy does not rewrite tokens or identities. Do not print `Delivery.frame`
for credential-bearing input.

Real-loopback scheduling is not deterministic: connection acceptance order chooses
per-connection seeds, and the OS supplies timing. Use `FaultLink` for exact replay
and threshold assertions. The live adapter tests establish public caller wiring
and bounded cleanup, not precise OS timing guarantees.

## Protocol peer and reconnect scripts

`ProtocolPeer(robot_id, boot_id=..., token=b'0'*32, negotiated=False)` is a
separate stopped-only simulator. `connect(session_id, now_ns)` returns the exact
legacy HELLO. `receive(Frame, now_ns)` returns at most two ordered responses;
write/drain the old ACK before the first v2 offer. `state(now_ns)` returns stopped
telemetry. Explicit negotiated mode advertises upgrade and only implemented
acquisition-stamp bit0. Neither configuration nor authority is advertised or
implemented; unsupported typed feature kinds close, other motion requests are
rejected, and ACK never claims permission or persistence. A negotiated host must
also explicitly opt in through its public policy options.

Boot IDs remain constant across `connect`; session IDs must change, wire sequences
restart and acquisition IDs persist per boot. All time/identity values are synthetic
caller inputs. Motion, geometry, motor watchdog and firmware handshake timers are
not modeled by this peer. Use the existing `SimRobot` for its legacy kinematics,
and owner-native tests for firmware deadlines. `read_frame(StreamReader)` reads
both public envelope versions without bypassing endpoint negotiation.

`reconnect_storm(seed=..., robots=1, attempts=8, interval_ns=SECOND, jitter_ns=0)`
returns an immutable sorted schedule with at most16 robots ×256 attempts. Each
entry has `at_ns`, `robot_id`, `session_id`. It starts nothing. A test consumes it
by closing the prior link/socket, opening the next connection and calling
`peer.connect(entry.session_id, entry.at_ns)`. Session IDs never repeat within the
schedule; a stable peer object preserves boot/acquisition identity. Old queued
frames are discarded on close unless the test explicitly retains a stale delivery.
This is a deterministic reconnect workload, not new production reconnect policy.

Run the self-tests with the locked environment:

```bash
PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/system/test_fault_harness.py
```

Tests cover exact delay/rate edges, independently calculated RNG loss/jitter,
queue/byte exhaustion,5–10 second ACK faults, directional silence/recovery,
reconnect scripts, selected-codec old/new compatibility, total negotiation timeout,
replay rejection, actual FleetServer loopback exchanges and cancellation cleanup.
