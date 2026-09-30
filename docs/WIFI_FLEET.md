# Wi-Fi fleet setup, calibration, and OTA

Software behavior below was reconciled against `c40581c` on 2026-09-30.
Hardware steps are operator procedures, not T01a validation evidence. See
the [recorded inventory](inventory/README.md) and
[software baseline](validation/baseline/2026-09-30.md).

The computer runs a Python TCP server, capture recorder, waypoint controller,
and native Tk GUI. ESP32 firmware remains C++. Connect the computer and **1–4
robots** to the same router; ESP32 requires a **2.4 GHz** Wi-Fi network. A
computer on Ethernet or the router's bridged 5 GHz network also works. Disable
wireless client isolation and reserve the computer's IPv4 address in DHCP.

```text
Robot A (factory ID, its sensors) ─┐
Robot B (factory ID, its sensors) ─┼─ Wi-Fi router ─ Computer :7447
Robot C/D (optional) ─────────────┘                 server + recorder + GUI
                                                  per-robot waypoint guidance
```

The GUI shows stable ID, name, IP, capabilities, connection state, encoders,
PWM, local position/heading, stream rate, signal strength, waypoint progress,
and ToF grids. The “All streamed values” tab includes complete measurements,
firmware/session information, configuration, and command ACKs. Every received
packet and sent command is recorded under `data/fleet_*.jsonl` with robot ID
and session. No cloud, MQTT broker, or browser service is needed.

## 1. Run the two-robot rehearsal

Use Python with **Tk 8.6 or newer** for the GUI. The server itself also works
headlessly in the existing `host/.venv`. Apple's legacy system Python/Tk 8.5
is unsuitable for the GUI on current macOS; use a recent Python distribution
with Tk, or a uv-managed Python 3.12. Install Tk separately on Linux if your
distribution packages it as `python3-tk`.

With uv installed:

```bash
uv venv --python 3.12 host/.venv-fleet
uv pip install --python host/.venv-fleet/bin/python -r host/requirements-fleet.txt
host/.venv-fleet/bin/python host/fleet_server.py --demo
```

Or create `.venv-fleet` with your Tk-capable Python's `-m venv` and use its
`-m pip install -r host/requirements-fleet.txt`. On Windows, use the equivalent
`Scripts/python.exe` paths.

Select both robot cards, then click **Selected robots → 0.5 m forward**.
Each gets a target half a metre along its current heading in its own local
odometry frame. The two simulators have different geometry and motor/encoder
signs; one has a ToF and the other does not. Both connect through real TCP.
The GUI labels the session SIMULATION. Stop a single robot with its button,
or all robots with **STOP ALL / Escape**.

Automated rehearsal, with an exit code and complete capture:

```bash
host/.venv/bin/python host/fleet_server.py --demo --headless --test-forward --port 0
host/.venv/bin/python host/fleet_server.py --demo --headless --test-forward --robots 4 --port 0
```

The automatic motion flag works only in simulation. `--headless` by itself
runs the service without a window; the `FleetServer.forward`, `waypoint`, and
`stop` async methods are the integration points for a future planner.

## 2. Configure and install the firmware once over USB

Copy `include/robot_local.example.h` to the ignored `include/robot_local.h`.
Set the Wi-Fi SSID/password, the computer's numeric IPv4 address, and port.
Generate a fleet token, place it in that header, and use the **same token**
when starting the host. Exactly 32 hex characters are required:

```bash
python3 -c 'import secrets; print(secrets.token_hex(16))'
```

Set a separate OTA password of at least 12 characters. Empty network settings
leave Wi-Fi disabled; an absent/short OTA password leaves OTA disabled.
Keep the private header out of source control. The same network credentials
can be compiled into all robots; factory IDs distinguish them automatically.

```bash
pio run -e rrv2_wt901 -t upload --upload-port /dev/cu.usbmodemXXXX # recorded Plus robots 1-3
pio run -e rrv2_cam_nocam -t upload --upload-port /dev/cu.usbmodemXXXX # recorded robot 4 (Sense)
```

Replace the port with the actual device (`pio device list`), one board at a
time. The env selects the board file in `include/boards/` (pin map, ToF
topology) and the flash layout: two OTA application slots on both modules.
The first USB upload installs that layout; every later update can go over
Wi-Fi. PlatformIO documents the [ESP32 OTA upload and partition
configuration](https://docs.platformio.org/en/latest/platforms/espressif32.html).

Radio power defaults are modem sleep off, 11 dBm transmit power, and packets
batched into one TCP segment every 25 ms. A robot that must work far from the
router can raise `RRV2_WIFI_TX_DBM` (up to 19) in the local header; the boot
log's `wifi: connected` line shows the settings in force.

For a unit with different hardware, set `RRV2_HAS_MOTORS`, `RRV2_HAS_ENCODERS`,
and `RRV2_HAS_TOF` to 0/1 in the local header; any guarded pin in the board
file can be overridden there too. A missing ToF does not prevent the encoder
and system stream. The selected BNO085 or WT901 IMU driver streams when initialized and requested;
there is no battery telemetry. A different motor driver needs its own
`setMotor` implementation.

## 3. Identify and calibrate the physical robots

Start the GUI with the same fleet token. This example prompts without adding
the token to shell history:

```bash
read -r -s -p "Fleet token: " RRV2_FLEET_TOKEN
export RRV2_FLEET_TOKEN
host/.venv-fleet/bin/python host/fleet_server.py
```

Allow the server through the computer's firewall on TCP 7447. Each connected
robot appears with factory ID and IP, and streams state after the handshake;
sensor acquisition requires SENSORS on. Unknown robots
show **needs calibration** and cannot move. Match each ID to its physical
robot by powering them one at a time and labeling the chassis. IDs also appear
as `robot_id` in the USB boot banner and `rrv2-<ID>.local` OTA hostname.

Copy `configs/fleet.example.json` to ignored `configs/fleet.local.json`, replace
the two placeholder keys with the real IDs, and enter the measured parameters:

| Parameter | How to determine it |
| --- | --- |
| Left/right wheel diameter | Effective rolling diameter in metres, including tire |
| Track width | Distance between left/right wheel contact centres, metres |
| Left/right counts/revolution | Count change for **one output wheel** revolution, with this firmware's x4 quadrature decoding; include gearbox ratio |
| Encoder signs | `+1` or `-1` so counts converted to distance increase for chassis-forward wheel rotation |
| Motor signs | `+1` or `-1` so positive logical wheel speed drives that wheel forward |
| Minimum PWM | PWM floor the firmware speed loop applies while a wheel has a non-zero target, in the target's direction; set it below the duty the wheel needs at cruise or the loop cannot slow that wheel (robot 1 runs 2000 counts/s at about 45 %, floor 20). Also the raw-PWM minimum |
| Maximum PWM | Raw-PWM duty cap, at most 70 (only used when `speed_control` is off) |
| Wheel speed at full PWM | Wheel linear speed scale, m/s; used for raw-PWM guidance and the encoder-jump check |
| `speed_control` | `true` (default): the host sends wheel speeds in counts/s and the firmware PI loop holds them; `false`: raw PWM guidance |
| `imu_heading` | `true` (default): odometry heading comes from the IMU yaw (game rotation vector, gyro + accelerometer) whenever a sample under 250 ms old exists, and from the encoder difference otherwise. Distance is always from the encoders |
| `imu_yaw_sign` | `+1` when the IMU yaw increases for a left turn, `-1` otherwise. Check with `host/bench/heading_watch.py`: lift the robot, turn it a quarter turn left, and the IMU yaw column must read about +90. Robot 1 reads +90 with the sensor mounted upside down, because the yaw is taken about the vertical axis, not the sensor's own z |
| `swap_sides` | `true` when the driver's left channel is wired to the chassis-right wheel and its encoder. Every other field is in chassis terms; the host swaps at the wire. A straight drive with equal counts cannot reveal this: check it by commanding one side faster and watching which way the robot turns |
| `heading_gain` | Turn command per radian of heading error, default 2.5 |
| `heading_damping_s` | Damping on the measured yaw rate in the heading loop (turn = gain × error − this × rate), default 0.25; raise it on a narrow track, where the chassis yaws fast for a small wheel-speed difference |
| `tof_left`, `tof_center`, `tof_right` | Which ToF sensor index (0 = A, 1 = B, 2 = C) looks left of centre, straight ahead and right of centre; `-1` for a position the robot does not have (robot 4 has two angled sensors and no centre). The explorer and the edge detector take their layout from here |
| `camera_url` | The robot's own MJPEG stream for the web page, e.g. `http://192.168.8.201:81/stream`; empty for robots without a camera |
| `kff`, `kp`, `ki` | Firmware speed-loop gains in PWM percent per count/s (feed-forward, proportional) and per accumulated count (integral); defaults 0.02 / 0.01 / 0.05 |
| Cruise speed | Start at a low measured speed; default 0.12 m/s |
| `min_speed_mps` | Slowest wheel speed the guidance commands while approaching a waypoint (default 0.04 m/s); below the speed a wheel can hold, the loop only jerks between floor and coast |

Numbers in the example are placeholders, **not calibration for your robots**.
Only set `calibrated: true` after verifying dimensions, counts, and signs.
With the fleet server stopped, `host/bench/motor_pulse.py` pulses each side
by chip ID and prints the encoder deltas; `--speed <cps> --signs ml,mr,el,er`
runs the same pulses through the firmware speed loop with the profile's
signs, which is the quickest straight-line check. The two sides use opposite
raw motor signs on these chassis; do not assume both signs are `+1`. A wrong
sign makes the firmware stop that wheel after 300 ms and log it.

Restart with the profiles:

```bash
host/.venv-fleet/bin/python host/fleet_server.py --config configs/fleet.local.json
```

Profile changes are loaded at startup and included in the capture, so each
recording is traceable to its calibration. Factory ID and connection session
are independent of profile names or geometry.

## 4. Perform the physical 0.5 m test

Place the robots in separate clear lanes, mark their starting positions, and
measure a line 0.5 m forward for each. The controller uses encoder odometry;
this is not SLAM or external localization, and there is no collision planner.
The first test needs supervised motion with room for stopping/coasting.

1. Confirm both cards show fresh telemetry, the correct IDs, and calibrated
   profiles. Verify the expected sensor capabilities.
2. Select both robots and click **Selected robots → 0.5 m forward**. This sets
   their targets in one server action; motor start times may differ by a
   control/network cycle and are not hardware synchronized.
3. Watch encoder counts, PWM, position, target error, and streaming sensor
   values. “Reached” requires the configured tolerance (default 0.02 m), STOP
   acknowledgment, and a subsequent state with zero commanded PWM.
4. Measure actual chassis travel with a ruler/tape. Correct wheel scale/signs
   and repeat if actual distance differs from odometry. Wheel slip is not
   observable from encoders alone; `reached` is not a ground-truth measurement.
5. Check a supervised stop/disconnect test. A lost network connection or
   missing telemetry cancels the waypoint. Waypoints do not resume. For a reconnect within 60 s with nondecreasing
   uptime, the current host can carry odometry/map state over and automatically
   restart exploration after fresh state; otherwise the local origin resets.
   This legacy policy is preserved during extraction, not a safety guarantee.

The host updates motor commands from measured pose at up to 10 Hz. Firmware
requires short leases; a separate timer stops motors after expiry. Per-wheel
encoder stalls, missing command ACKs, malformed packets, and excessive encoder
jumps also stop/fault the affected robot. See the exact bounds in
[FLEET_PROTOCOL.md](FLEET_PROTOCOL.md). These are software protections; keep
physical access to power during the bench test.

## 5. Explore a maze

A calibrated robot with the three front ToF sensors can wander a maze on its
own while everything it sees is streamed and recorded. Select it in the GUI
and click **Selected robots → Explore**, or run it headless:

```bash
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/bench/explore.py --robot ccac39d9b4dc --seconds 120
```

The behaviour (`host/fleet_explore.py`) is deliberately simple. Each sensor
contributes one range, the median of the valid zones in the middle of its
grid, so the floor and the grid edges do not count as walls. The robot drives
forward, eases off below the clear distance and steers away from the closer
wall. When the centre range is inside the stop distance (or a side range
inside the side stop distance) it backs up a few centimetres, then makes a
gentle arc through a random 50 to 110 degrees away from the closer side,
one wheel at a quarter of the other's speed, never a pivot, so the wheels
do not slip. If it is still boxed in after 200 degrees it backs up and tries
the other way. Turn angles come from the fused (gyro) heading.

**Edge of the ground.** The same sensors watch for the floor ending (a table
edge): the nearest floor-looking row of each grid reads the floor about 12 cm
ahead, and its range is learned while the robot stands still for a second at
Start. A sector whose floor zones then read more than 10 cm farther than
learned, or no target, for two frames running is treated like a wall inside
the stop distance: back up, turn away from that side. Two safeguards come
with it: on ground with edges the robot never reverses farther than it has
just driven forward (nothing faces backwards), and if the floor vanishes
under every sensor at once (lifted) it holds still. Sectors with an obstacle
inside the clear distance give no verdict, because next to a wall the floor
row reads the wall's base. Replayed over the two recorded maze runs the
detector raised no false alarm while the robot was driving. Only the
nearest floor row is used: the farther rows swing by tens of centimetres as
the sphere pitches. Drops shallower than about 4 cm are below the margin.
`--no-cliff` on the explore script switches it off; `cliff_watch.py` shows
the detector live without driving. The sensor layout comes from the profile's
`tof_*` fields (`--sensors` overrides it).

Sensor indices default to A 25 degrees left, B straight ahead, C 25 degrees
right, as verified on robot 1; distances and speeds are `ExploreConfig`
fields (the bench script exposes the common ones). As mounted, the 8x8 grids
are rotated: zone `row*8+col` has `row` running horizontally, index
increasing to the left, and `col` running vertically with the floor in the
last position. The usual protections apply: STOP or Escape ends
it, a stale sensor, a stalled wheel, missing ACKs or a lost connection stop
the robot, and the firmware lease stops it if the host dies. The capture
records the configuration, every ToF frame, every command and the pose.

## 6. Live map and web page

The server builds an occupancy map for every calibrated robot as the frames
arrive (`host/fleet_map.py`): each ToF zone is a ray from the odometry pose
interpolated at the frame's capture time, floor returns are dropped, hits and
free space accumulate on a 2 cm grid, and every 100 ms the newest frames are
scan-matched against the map to correct odometry drift, which also closes
loops when the robot returns to a mapped area within the search window. Any
tool that runs the server can show it:

```bash
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/fleet_server.py --headless --bind 192.168.8.2 --config configs/fleet.local.json --web 8080
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/bench/explore.py --robot ccac39d9b4dc --seconds 300 --web 8080
```

Open `http://192.168.8.2:8080/` on any machine on the bench LAN. A connected
robot sits idle, sensors asleep, until it is told to move. Every robot with a
profile has a card (name, chip ID, connected in green or not connected in
red) with **Start** (explore, which wakes its sensors) and **Stop** (which
idles them again); **STOP ALL** and **RESET MAP** (a new empty map for every
robot, origin at its current pose) are in the header. Below the cards are
the live maps of robots 1 to 3, then a status line per connected robot. The page is plain HTTP without authentication. The
explore script also writes the map PNG under `data/maps/` every few seconds
and at the end; `host/postprocess/maze_map.py` rebuilds a map from any
capture with the same code and different settings.

## 7. Update one robot over Wi-Fi

Stop its waypoint in the GUI. Note the **ID and IP** on that robot's card, or
use the `rrv2-<ID>.local` name. Use the OTA env that matches the robot's
board, and confirm the update afterwards from the build string in the GUI or
the `fw_build` banner line.

```bash
export RRV2_OTA_PASSWORD=$(sed -n 's/.*RRV2_OTA_PASSWORD "\(.*\)"/\1/p' include/robot_local.h)
pio run -e rrv2_wt901_ota -t upload --upload-port 192.168.8.164 # Plus WT901; verify current address
pio run -e rrv2_cam_nocam_ota -t upload --upload-port 192.168.8.201 # camera-free Sense; verify address
```

Upload to one robot at a time. The Arduino OTA service authenticates the
password and stops the motors before writing flash. It closes the fleet
session; after the reboot the same ID returns with a new session and no
active waypoint, and the ToF sensors, still powered, are re-initialised at
their assigned addresses. The firmware uses Espressif's
[ArduinoOTA implementation](https://github.com/espressif/arduino-esp32/tree/2.0.17/libraries/ArduinoOTA).

Allow UDP 3232 to the robot and the uploader's return TCP connection through
the host firewall; see [PlatformIO's OTA options](https://docs.platformio.org/en/latest/platforms/espressif32.html#over-the-air-ota-update).
Use USB recovery if a new image cannot join Wi-Fi. This implementation does
not promise automatic rollback of a faulty application. Credentials are
compiled into firmware; preserve them when rebuilding, and use this system
on a trusted local network.

## Validation and limits

```bash
host/.venv/bin/python -m pytest -q host/tests
pio run -e rrv2
```

The suite exercises Python/C++ packet compatibility and the actual C++ command
guard, fragmented/bad packets, duplicate IDs, capacity limits, token checks,
ID spoofing, different geometry/signs, heading-relative targets, capture
contents, per-robot fault isolation, lease expiry, reconnect behavior, and
uncalibrated/sensor-limited robots. USB regression tests remain included.

Hardware Wi-Fi, OTA flashing, encoder calibration, motor response, and measured
0.5 m travel still require the physical bench procedure above. The simulator
validates software integration, not tire traction or real sensor wiring.
See the [current software baseline](validation/baseline/2026-09-30.md) for
66 tests and all twelve builds. The [historical validation record](VALIDATION_WIFI_2026-09-15.md)
retains the 49-test result, rehearsals and GUI QA limitations from that date.
