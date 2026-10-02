# RRV2 Wi-Fi fleet protocol v1

This protocol is separate from the unchanged legacy USB/COBS protocol in
[PROTOCOL.md](../PROTOCOL.md). Its authoritative implementations are
`include/fleet_wire.h` and `host/fleet_protocol.py`. TCP preserves frame order;
readers accumulate partial headers/payloads and disconnect on malformed data.
There is no delimiter or COBS layer on TCP.

Robots connect to the computer's IPv4 address, TCP port **7447** by default.
Each packet in **both directions**, including commands, acknowledgments, logs,
and measurements, carries its robot ID and connection session ID. An ID is
`ESP.getEfuseMac()`, rendered as at least 12 lowercase hex digits on the host.
Names and geometry are host profile data; neither an IP address nor connection
order is an identity. A nonzero random session is generated on every connect.

## Envelope

All integers are little endian. Header: **26 bytes**, Python `<2sBBHQIII`.

| Offset | Field | Bytes |
| ---: | --- | ---: |
| 0 | ASCII `RR` | 2 |
| 2 | Fleet protocol version, `1` | 1 |
| 3 | Packet kind | 1 |
| 4 | Payload length, maximum 4096 | 2 |
| 6 | Factory robot ID, uint64 | 8 |
| 14 | Connection session ID, uint32 | 4 |
| 18 | Sender sequence number, uint32 | 4 |
| 22 | ESP32 uptime in milliseconds, uint32 | 4 |

Each side increments its own envelope sequence on every packet. A reconnect
starts new counters with a new session; sequences and uptime use unsigned
32-bit wrap arithmetic. Commands echo the latest received **state** uptime,
allowing firmware to reject delayed motion without synchronizing wall clocks.

## Packet kinds and payloads

| Kind | Direction | Payload |
| --- | --- | --- |
| 1 HELLO | robot → host | `<I32s48s`: capability bits, fleet token, NUL-padded firmware/build string |
| 2 STATE | robot → host | `<iibbbBII`, 20 bytes: encoder L/R int32, actual PWM L/R int8, RSSI int8, flags uint8, free heap uint32, next USB ranging sequence uint32 |
| 3 TOF | robot → host | One byte sensor index (0 = A, 1 = B, 2 = C), then the entire v1 ranging payload including its `0x01` type byte; see legacy protocol §3 |
| 4 ACK | robot → host | `<IB`: acknowledged host command sequence and result |
| 5 COMMAND | host → robot | Opcode-dependent length, opcode first. WELCOME/DRIVE/STOP: `<BbbH32s`, 37 bytes: opcode, signed PWM L/R, lease milliseconds, fleet token. DRIVE_SPEED: `<BhhH32s`, 39 bytes: opcode, wheel speed L/R in encoder counts per second (chassis-forward positive), lease, token. CONFIG: `<B32sbbbbfffB`, 50 bytes: opcode, token, motor sign L/R, encoder sign L/R (each ±1), kff, kp, ki (float32), minimum PWM |
| 6 LOG | robot → host | UTF-8 diagnostic text |
| 7 IMU | robot → host | `<I10fB`, 45 bytes: sequence, quaternion i j k real, gyro x y z (rad/s), accel x y z (m/s²), accuracy 0–3. BNO085 game rotation vector at 100 Hz: gyro and accelerometer only, no magnetometer, so yaw is relative to power-up and unaffected by indoor steel; the host uses its yaw for odometry heading |

Capability bits: `1` motors, `2` quadrature encoders, `4` VL53L5CX ToF, `8` IMU
(BNO085 or WT901 behind the same sample API).
They describe installed/configured hardware. STATE flag `1` means the ToF is
currently online, `2` means ranging output is enabled. A configured but failed
ToF is distinguishable from an absent sensor. The IMU bit is set only once the
selected IMU driver has initialized; there is no battery telemetry.

STATE is sent at approximately **20 Hz**, even without a ToF or while ranging
is paused. TOF is sent on every new result of every sensor at its configured frequency
(default 10 Hz each; three sensors share the bus), preserving all 16/64 zones, all compiled targets, distances,
status, signal, ambient, SPAD counts, sigma, reflectance, and configuration.
The GUI can show all these fields; JSONL captures keep every received value.
IMU packets are sent per rotation-vector sample, about 100 Hz, once the driver
is online.

## Handshake and commands

1. Robot sends HELLO. Host checks the shared token, available fleet capacity,
   and duplicate active IDs. A second connection cannot replace an active ID.
2. Host sends WELCOME (`opcode 0`) with matching ID/session/token. Firmware
   stops motors, acknowledges it and starts streaming state. The sensors stay
   idle (ToF asleep, IMU at 4 Hz) until the host sends SENSORS on; one second
   after the last SENSORS off or the end of the session they idle again.
3. Host accepts movement only after WELCOME ACK and fresh state, and only for
   a calibrated robot advertising both motors and encoders.
4. CONFIG (`opcode 4`) loads the robot's profile into the firmware: which
   command sign drives each wheel forward, which encoder sign counts forward,
   the PI gains, and the PWM floor. The host sends it right after the WELCOME
   ACK for every calibrated profile with `speed_control` on.
5. SENSORS (`opcode 5`, DRIVE layout with byte 1 = 1 run / 0 idle) asks the
   robot to run its ToF sensors and full-rate IMU. A connected host alone
   leaves the robot idle (sensors asleep, IMU at 4 Hz); the host sends
   SENSORS on when a waypoint or exploration starts and off when it ends,
   or keeps them on with `--sensors`. It needs WELCOME and no lease.
6. DRIVE_SPEED (`opcode 3`) sets a target speed for each wheel in encoder
   counts per second; the firmware's 100 Hz per-wheel PI loop chooses the
   PWM. DRIVE (`opcode 1`) sets both raw PWMs together (bench use, and the
   fallback when the firmware rejects CONFIG). STOP (`opcode 2`) coasts both
   motors and cancels their deadlines. WELCOME also stops the motors.

ACK results: `0` accepted, `1` malformed/invalid, `2` expired or replayed,
`3` wrong identity/session/token or not welcomed, `4` motors unavailable.
Rejected commands stop the motors. The host correlates ACKs by robot,
connection session, and command sequence, and faults a rejected drive.

DRIVE must have PWM in `[-100,100]`, DRIVE_SPEED speeds in `[-20000,20000]`
counts/s, both a lease in `[50,350]` ms and a state timestamp no older than
**500 ms**. CONFIG needs signs of ±1, `0 ≤ kff < 1`, `0 ≤ kp < 1`,
`0 ≤ ki < 10`, a floor of at most 100, and a completed WELCOME. The host uses
**300 ms** leases, refreshes at up to 10 Hz, and requires acknowledgment
before another drive command. STOP still works with an old timestamp, but
must have a valid ID, session, token, and new sequence. Firmware does not retain queued motion across a reconnect or OTA reboot; a
reboot also forgets CONFIG, which the host resends on the new session. The host
does not resume waypoints. Its legacy reconnect policy can carry odometry, map
and exploration configuration over from a disconnected session when state was
received less than 60 s ago and reconnect uptime is nondecreasing; exploration
can restart automatically after fresh state. This is existing behavior at
`c40581c`, not a new safety/authority contract.

Speed loop (firmware, in the 10 ms motor timer): measured speed is the
encoder delta per 10 ms scaled to counts/s with the configured encoder sign
and a light first-order filter; `pwm = kff·target + kp·error + ki·∫error`
with the integral clamped at 60 % of duty and frozen while the output is
pinned at a limit (no wind-up), a floor of `min_pwm` in the target's
direction while the target is non-zero, coasting instead of reverse drive
when the loop wants to brake, a clamp at ±100, and the configured motor sign
applied last. A wheel that runs against its target for 300 ms (wrong sign in the
profile) is stopped and reported over LOG; the next CONFIG clears the fault.
The H-bridge is driven symmetrically (slow decay, PWM on both inputs) so a
given duty produces the same speed in either direction.

Firmware output is bounded to 8192 bytes. Buffer exhaustion drops an incoming
TOF, IMU or LOG packet; overflow for HELLO, STATE or ACK closes the connection
and stops motors. An incompletely drained queue older than 1500 ms also
closes the connection (queue age is not reset by partial progress). Queued packets are
sent together, one TCP segment per 25 ms flush period (`RRV2_FLEET_FLUSH_MS`)
or sooner when 1400 bytes are waiting; an ACK flushes at once. Readers must
therefore parse the byte stream by header length, never assume one packet
per segment. The radio disables modem sleep and uses 11 dBm transmit power by default
(`RRV2_WIFI_MODEM_SLEEP`, `RRV2_WIFI_TX_DBM` in the local header). Receive work is
bounded per loop. A separate 10 ms ESP timer task enforces motor deadlines
even if sensor/serial work stalls the Arduino loop. USB motion commands are
rejected while the fleet controller owns the motors; USB `MOT STOP` also
closes the fleet session so the old waypoint cannot re-drive the motors.

Host telemetry staleness over 350 ms stops an active waypoint. Missing ACKs
over 1500 ms, encoder discontinuities, waypoint timeout, movement away from the
target, and per-wheel stalls
also fault it. Closing the GUI/server sends STOP, closes sockets, and flushes
the capture. Each robot has its own network/control task, so one stalled peer
does not block another robot's controller.

## Capture format and security scope

Each JSONL record has `host_time` (Unix seconds), `robot_id`, `session_id`, and
`event`. Events include `hello`, `rx`, `tx`, `waypoint`, and `event`. Packet
records include envelope sequence and ESP uptime. `rx.data` contains the
decoded measurement/ACK/log. Calibrated state records also include local
odometry. The hello record preserves the exact robot calibration used.
Transmit records preserve opcode, left/right value with its unit (`pwm` or
`cps`), lease, purpose, and command sequence; tokens are redacted from all
captures and GUI snapshots.

This is a **trusted-LAN protocol**, with a shared access token and plaintext
TCP. The token and OTA password do not provide transport encryption, verified
device attestation, or signed firmware. Use the router's WPA2/WPA3 network,
keep these services off the internet, and use a separate robot LAN if needed.
Internet operation would require authenticated encryption and a separate
firmware-signing/provisioning design.

## Dormant successor contracts (T21a)

The deployed/runtime v1 contract above is unchanged. Strict optional codecs in
`host/rrv2/protocol/contracts.py` and `include/protocol/contracts.h` implement
only exact v1/v2 envelopes and capability offers; application code does not import
them. Their shared byte fixtures live in `host/tests/fixtures/wire/contracts.json`.

[Fleet contract 2](../contracts/protocol/fleet-v2.md) freezes opt-in upgrade,
boot identity, capability handling, authority/configuration/measurement prefixes,
unsupported-version behavior and future queue classes. No v2 frame or extended
HELLO is sent to an old peer. Unknown or malformed framing closes the connection;
there is no heuristic downgrade/resynchronization. Default codecs still select v1.
[Service contracts](../contracts/interfaces/types.md) and the
[serial gate adapters](../contracts/interfaces/gate-adapters.md) distinguish
in-process future interfaces from wire payloads and existing extraction adapters.
Implemented negotiation and transaction activation are explicit opt-ins; their
receipts do not grant motion permission.

## Explicit opt-in v2 implementation

Default host and firmware behavior remains v1. Programmatic host applications
may pass `protocol_options=PolicyOptions("prefer_v2")` (or `"require_v2"`) to
`FleetServer`, importing PolicyOptions from `rrv2.protocol.negotiation`. Firmware
builds use `-DRRV2_PROTOCOL_MODE=1` for prefer_v2 or `=2` for require_v2; omitted/0
retains legacy mode. Opt-in firmware advertises only its implemented owners;
current control supplies measurement/configuration/manual authority/HEALTH/sensor
demand, and the protocol owner supplies heartbeat. Host selection cannot add
features absent from a robot build.

Upgrade uses authenticated WELCOME, STOP and fresh stopped evidence before the
version offer, with bounded time and ordered drain barriers. Prefer mode supports
an old peer; once an upgrade starts, failures close instead of silently falling
back. Success leaves host control disarmed, drops held legacy startup effects,
and requires separate owner configuration/authority validation. See
[implementation and memory/API rules](../contracts/protocol/implementation.md)
and the [frozen wire specification](../contracts/protocol/fleet-v2.md).


### Headless teleop prerequisite

The installed launcher and compatibility script accept the same explicit mode:

```sh
# Set RRV2_FLEET_TOKEN in the environment to the robot's matching 32 hex digits.
rrv2-fleet --headless --protocol require-v2 --config /path/to/fleet.json
# Equivalent source invocation:
python host/fleet_server.py --headless --protocol require-v2 --config /path/to/fleet.json
```

Omitted `--protocol` and `--protocol legacy` retain the existing v1 behavior.
`prefer-v2` attempts the stopped upgrade and permits a legacy peer; `require-v2`
rejects a peer that cannot negotiate v2. The v2 preset offers only bits0–3,8,9:
measurements, configuration transactions, manual authority, HEALTH, sensor demand
and heartbeat, with their dependencies satisfied. Its required feature mask is
**zero**: even require-v2 negotiates the supported intersection, not a guarantee
that every preset feature is selected. In particular, v2 alone proves neither
manual capability nor configuration, readiness, a grant or safe motion. Camera,
replay, paths and reservations are not advertised by this preset.

Use firmware built with `RRV2_PROTOCOL_MODE=1` or `=2` and the implemented owners
needed by the client. Keep the token in the environment rather than command-line
history; do not copy private robot configuration into captures or examples.
The default listen address is all interfaces on TCP7447; use `--bind` for the
intended trusted-LAN interface. Authentication here is the existing fleet token,
not a new encrypted or public-facing endpoint.

Loading `--config` supplies a candidate. It does not activate it on a robot.
Actual configuration completion and matching committed STATE/Revision, fresh
safety observations and explicit authority/lease admission are separate steps.
The launch option sends no unsolicited configuration transaction, grant or motion;
the stopped negotiation itself still sends WELCOME/STOP/upgrade. The persistent
API and standalone teleop client own those explicit client actions; this option
only makes the existing host protocol path reachable.

The existing `--demo` simulator is v1. Keep `rrv2-fleet --demo --headless` for the
legacy demo; combining `--demo` with either v2 mode fails before listening instead
of implying simulator support. Protocol/compiler tests do not validate physical
calibration, stopping distances, Wi-Fi or multi-robot safety.

### Shared fixture migration rules (T21d)

Authority selection now requires HEALTH (feature bits0|1|2|3); legacy/default and
configuration-only mask3 retain their existing behavior. AUTHORITY bytes and all
golden captures remain unchanged. See contracts/protocol/fleet-v2.md and
contracts/interfaces/transport.md for assigned-sequence receipts, which do not
prove delivery or grant motion. Native app fixtures exercise absent, config-only
and synthetic authority declarations in all three modes without enabling a new
production feature. Foundation legacy reconnect, duplicate rejection and PWM
fallback assertions remain intact; calibrated active reset now requires trusted
control proof, while unconfigured/staged-reset characterizations stay explicit.
