# Native software peer

`rrv2.simulation.native.NativePeer` bridges one prebuilt native child to a literal
loopback endpoint, optionally through `FaultProxy`. Construction and import have
no process or socket effects. Each instance starts once and owns one child and
at most one TCP connection. `close()` observes the child's exit before returning.

Build explicitly from the repository root with an existing compiler and Python
environment. The destination must be new and under ignored `data`.

```sh
PYTHONPATH=$PWD/host PYTHONDONTWRITEBYTECODE=1 /path/to/python - <<'PY'
import sys
sys.path.insert(0, 'host/tests')
from native_peer_support import build_native_peer
binary, candidate = build_native_peer('bno085', 'data/native-bno085')
print(binary, candidate)
PY
```

`wt901` selects the other supported fake driver. The builder uses existing public
fake SDK fixtures, compiles real application, network, acquisition, configuration,
motor, arbiter, estimation, local grid, safety and explorer owners, and enables
AddressSanitizer and UndefinedBehaviorSanitizer. It does not read private profiles.
The candidate and all clock, range, IMU, encoder, flash and actuator inputs are
synthetic software fixtures. The candidate retains unvalidated evidence labels.
Fake sockets use inherited pipes and never open a device or network connection.
Camera, USB command handling and native navigation are absent fixture adapters.
No native replay or path capability is supplied.

A caller starts the peer inside an existing asynchronous case. The endpoint
belongs to its `FleetServer` or `FaultProxy`.

```python
from rrv2.simulation.native import NativePeer

peer = NativePeer(binary, robot_id=1, boot_seed=100, deadline=case_deadline)
try:
    await peer.start('127.0.0.1', port)
    facts = await peer.observe()
finally:
    await peer.close()
```

`case_deadline` is one absolute `time.monotonic()` value at most 55 seconds away.
The caller keeps setup, service cleanup and terminal evidence within that same
deadline. The peer reserves its final two seconds for cleanup, bounds individual
pipe operations to one second, and passes the remaining duration to the child's
independent watchdog. Binaries are built separately and reused. Each compile
has a timeout of at most 45 seconds. The caller bounds its fleet to 16 peers.

The child supplies a steadily advancing microsecond clock and schedules the
real main loop, fake acquisition tasks and registered motor timer every 10 ms.
Python does not advance native time or decide permission. Python loop stalls and
stdout backpressure do not suspend native control. Scheduler lateness under OS
load remains possible. These timestamps do not establish device clock accuracy.
Native stamps quantize to one microsecond. Millisecond stamps round down.
`clock_base_us` and `clock_origin_steady_ns` retain the native offset and raw
steady-clock origin. `host_launch_started_ns` and `host_first_reply_ns` bound
that origin on Python's monotonic clock. The C++ and Python epochs are not assumed
equal. Neither field is a physical timing or exposure calibration.

The fake ToF readiness cadence follows its configured frequency, with independent
sensor phases. It uses the rig's maximum two targets per zone and a 32-byte tag,
so complete ranging bodies are 1910 bytes. IMU values are fixed driver fixtures.
The BNO SPI exchange and report parser run through the synthetic scheduler;
its separate firmware RTOS acquisition loop is not run. The real sensor owner
consumes those reports. WT901 polling runs its real driver with fake I2C data. Encoder values remain fixed until explicitly injected.

`inject_tof(sensor, distances_mm)` supplies 64 ranges. Zero means no return.
`inject_encoders(left, right)` supplies signed counts. `hold_tof(bool)` parks the
actual acquisition task at its fake read. `set_output_limit(0)` stalls the fake
socket's writes while keeping the native loop active. Positive limits through
8192 allow partial writes. `observe()` requests fresh native facts. `snapshot()`
returns the latest immutable facts, whose `observed_ns` may be stale.

Diagnostics include native identity and epoch, measured fake motor percentages,
arbiter mode, safety reason, captured counts, authenticated parser sequence,
actual last moving and stopped times, applied motor deadline, permit expiry,
queue inventory and pipe backpressure. ACK means command response only. Motion
and stopping assertions use the native actuator facts. Tests can supply the
public synthetic floor scene in `native_peer_driver.floor_ranges()` to obtain
real permits through actual acquisition and local-grid checks.

Each direction has at most 64 queued frames. Their combined queued byte budget
is 264320 bytes. Each selected direction retains at most one additional 4130-byte
frame. Assembly retains at most 12322 bytes. The native child bounds its packet
output to 16384 bytes, fake socket output and input to 8192 bytes each, and uses
the production 8192-byte TX arena. Stderr retains at most 16384 bytes. Stream
reader and writer thresholds are finite; kernel buffers are outside these logical
queue counts. Overflow or stalled pipe I/O retires the peer. Forced cleanup uses
SIGKILL only on its owned child and reports the observed return code.

`await peer.disconnect()` retires the old TCP pumps and injects synthetic WiFi
loss into the real app loop. The native network owner retires selected and
partial transport records. An ordered pipe boundary discards old partial frame
assembly. Native acquisition, reset state, boot and process remain alive.
`await peer.reconnect("127.0.0.1", port)` restores synthetic WiFi availability and
relays the native owner's new HELLO and session over one new TCP stream. Both
operations retain the original case deadline. Socket EOF also retires the link;
reconnection is explicit. There is no automatic motion or authority recovery.

Source replacement uses a new peer and boot seed after the old peer settles.
Native retained replay and path capability are unavailable. The adapter never
fabricates replay, authority, reset pose anchors, host timing alignment or planning
success.

At the assigned base, HOST-001 is a transitional legacy IMU refusal in actual
FleetServer admission while `ready` is false, before v2 negotiation completes.
The six FleetServer composition tests remain gated by this failure. The runtime
owner must fix it. No native output is delayed or filtered to bypass it.
HOST-002 is a separate first-config gate. Native lifecycle starts at epoch zero
in failed state and emits no typed stopped STATE before configuration, while the
host configuration owner requires such a STATE. Raw wire configuration does
activate the real native owner; that does not prove public host provisioning.
Raw native lifecycle, reset, STOP, output-stall, same-child reconnect and 4/8/16
inventory cases are separately executable.
This peer is a prerequisite for final software qualification, not T21f completion
or evidence about physical stopping, RF, calibration, thermal or stack margins.
