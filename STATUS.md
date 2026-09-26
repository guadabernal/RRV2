# Fleet status — 2026-09-25

Four robots. All share one firmware source tree, one private network header
(`include/robot_local.h`, git-ignored), one per-robot profile file
(`configs/fleet.local.json`, git-ignored) and one fleet server. Robots are
identified by chip ID; IPs come from the router's DHCP and can change, the
`rrv2-<id>.local` name does not.

## Robots

| Robot | Chip ID | Chassis / board / env | Firmware | ToF | IMU | Motors + encoders | Camera | Profile |
|---|---|---|---|---|---|---|---|---|
| 1 | `ccac39d9b4dc` | sphere / Plus / `rrv2_wt901` | 2026-09-26 09:03 (current) | 3 of 3 | **WT901 on I2C line 2 since 2026-09-26** (~30 Hz over Wi-Fi), mounted flat, yaw sign +1 found from a wheel arc (`yaw_sign.py`, encoder and IMU agreed within 1 %); its BNO085 board stopped raising INT after the board swaps | verified; speed loop, closed-loop 0.5 m runs (again on the WT901: 48.8 cm / 0.2 cm), maze runs | — | calibrated |
| 2 | `68b639d9b4dc` | compact / Plus / `rrv2_wt901` | 2026-09-24 23:01 (current) | 3 of 3 | **WT901 over I2C line 2 (GPIO41/42) at ~40 Hz**, verified on battery over Wi-Fi 2026-09-25 | verified after two cold-joint repairs: both sides drive and count both ways; positive = forward, sides not crossed | — | signs set; yaw sign, geometry and counts pending |
| 3 | `f0b239d9b4dc` | compact / Plus / `rrv2_wt901` | 2026-09-24 23:01 (current) | 3 of 3 | WT901 answers on I2C line 2, but the module is mounted on its side (pitched 88°), so no usable heading until it is mounted flat | left side drives and counts; **right side drives but never counts** (two motor units tried: the base's right connector) | — | placeholder |
| 4 "CAM" | `70b48b0af6e8` | sphere / Sense / **`rrv2_cam_nocam`** | 2026-09-26 (current) | 2 of 2 at 10 Hz on the camera-free build | none fitted | verified both ways | **camera driver left out**: with it compiled in, the board's Wi-Fi dropped packets in bursts and the robot fell off the fleet within a minute, camera used or not (2026-09-26); the OV3660 was also delivering no frames. `rrv2_cam` keeps the camera for when it is wanted | signs and geometry pending |

Last known addresses on the bench router: robot 1 `192.168.8.164`, robot 2
`192.168.8.104`, robot 3 `192.168.8.194`, robot 4 `192.168.8.201`.

## Verified

- **Boot, Wi-Fi, OTA** on every robot: sensors self-assign addresses, the
  robot joins Wi-Fi, connects to the fleet server, streams state and takes
  over-the-air updates (`rrv2_ota`, `rrv2_cam_ota`). A stalled or missing
  sensor does not affect any of that.
- **Idle until told otherwise** (2026-09-23 builds): with no host, or with a
  host that has not sent SENSORS on, the ToF sensors are stopped and in their
  low-power mode and the IMU reports at 4 Hz; the radio uses modem sleep,
  11 dBm and batched packets. The server sends SENSORS on for a waypoint or
  an exploration (the page's Start) and off afterwards. Verified on robot 4:
  connected 20 s, zero ToF frames, no sensor reads in the loop profiler; on
  robot 1 the sensors woke and ranged at 10 Hz on demand. Before this, a
  powered robot ran three ranging sensors, the IMU at 100 Hz and a wide-awake
  radio from boot, which drained robot 1's full pack while it sat idle.
- **Wheel-speed control**: symmetric H-bridge drive and a 100 Hz per-wheel PI
  loop in the firmware (`DRIVE_SPEED`, signs and gains from `CONFIG`). Robot
  1, 1.5 s pulse at 2500 counts/s: 4160 / 4017 counts left / right, against
  4133 / 5577 and a visible curve with raw PWM.
- **Closed-loop 0.5 m forward on robot 1** (`host/bench/forward_test.py`):
  three runs, odometry 48.6 to 48.8 cm against 48 to 49 cm on the tape,
  1.5 to 3 cm sideways, heading held within a degree at cruise.
- **Gyro heading in the odometry**: heading from the IMU game rotation vector
  whenever a sample under 250 ms old exists, encoders otherwise; distance
  always from the encoders. Used for 95 of 97 steps on the 0.5 m run.
- **Maze exploration** (`host/fleet_explore.py`): two runs on robot 1 in the
  maze, 60 s each, 7 to 9 turns, about 1 m of path, no wall contact, all
  three sensors at 10 Hz into the capture (8.6 MB per minute).
- **Live map and web page** (`host/fleet_map.py`, `host/fleet_web.py`): the
  server maps every calibrated robot as frames arrive and `--web 8080`
  serves the page (per-robot Start / Stop / Reset map, STOP ALL, live map,
  camera stream, status). Checked against robot 4 and the simulator.
- **Post-processing** (`host/postprocess/maze_map.py`): maps of the first
  maze run in `data/maps/`, with and without scan matching.
- **Host suite**: 62 offline tests, including the compiled C++ command guard,
  the simulator in a box arena, the web page and the scan matcher.

## Critical details

- **Credentials** live only in `include/robot_local.h` (Wi-Fi, fleet token,
  OTA password, router admin password). Losing it means reflashing every robot
  over USB with a new copy. The fleet server needs the same token in
  `RRV2_FLEET_TOKEN`; OTA needs the password in `RRV2_OTA_PASSWORD`.
- **Robot 1's IMU only starts from a cold power-up** of the sensor rail: its
  RST line does not reboot the chip, so after any ESP32 reboot (OTA, USB
  reconnect) switch the battery off and on or the IMU stays offline. The
  fleet HELLO omits the IMU bit when this happens.
- **IMU jumpers**: the BNO085 boots in SPI mode only with PS0 and PS1 tied
  high. Robot 1's are bridged. Robots 2 and 3 show the "asserts INT, no valid
  data" signature that robot 1 had before bridging; check those first.
- **ToF ENABLE switch** on the Plus robots must be at 0 V (on) or no sensor
  answers. The firmware waits 3 s for it at boot and keeps checking every 3 s.
- **Sensor rail**: on the Plus carriers the sensors run from the XIAO's 3.3 V
  regulator (about 700 mA). Three ranging sensors plus Wi-Fi are near its
  limit; a sag resets sensors back to 0x29, which the firmware recovers from
  but which looks like a random sensor dropout in captures.
- **No battery telemetry** (no free pin). A drained pack looks like a robot
  that never joins Wi-Fi, or, less obviously, like motors that are driven but
  never turn (robot 2, 2026-09-24); the boot banner's `last_reset=BROWN-OUT`
  line is the only hint. Switch robots off overnight.
- **Cold joints are the common fault on the compact robots**: on robot 2 a
  ground pin and an encoder line at the left motor connector, earlier a ToF
  LPn line, and the decoder inputs on robot 3. A wheel that is driven but
  never counts, or a sensor that appears and vanishes, is a joint first.
- **Motors**: about 80 % raw PWM is needed to start a wheel; the speed loop
  handles that itself and the profile's `min_pwm` (20) is only a floor. Robot
  1's motors were swapped between sides on 2026-09-23, which crossed the
  driver channels: the profile carries `swap_sides: true` and the signs in
  chassis terms (forward = left −, right +; left encoder counts up, right
  down). A straight drive with equal counts cannot reveal a side swap;
  command one side faster and watch which way the robot turns. A wrong sign
  stops that wheel after 300 ms and is logged.
- **ToF grids as mounted**: A points 25° left, B straight, C 25° right. Each
  8×8 grid is rotated: the 8-zone groups run horizontally with the index
  increasing to the left, and the last three positions of each group look at
  the floor at 12 to 28 cm. The explorer and the mapper skip those.
- **Camera heat**: the OV3660 runs hot at full rate. The firmware keeps it at
  10 MHz and 10 fps and puts it in standby when paused or idle.
- **Sensor addresses are volatile**: they survive ESP32 resets and LPn toggles
  but not a sensor power cycle. The bench sketch's `SEL` hold is saved to
  flash and skips the sequence at boot until `INIT`; don't leave a robot on
  the bench sketch by mistake.
- **State packets arrive at about 16 Hz, not 20**: reading three ToF sensors
  takes 0.7 s of every second of loop time and a long read delays the 50 ms
  state timer. Within the host's 350 ms staleness limit.
- **A fresh fleet connection sometimes drops in its first second** and
  reconnects two seconds later (seen twice). Harmless so far; the connect
  burst is the suspect. Bench scripts follow the new session.
- **Scan matching is modest**: on the first maze capture it accepts about one
  correction in four, keeps its total correction under 8 cm and yields a map
  equivalent to plain odometry, because the gyro heading and the calibrated
  encoders drift little over a minute. It cannot close a loop that drifted
  more than its 4 cm / 4° window between visits (no pose graph).

## IMU on the compact robots: WT901 instead of the BNO085 (2026-09-24)

The BNO085 sensor boards built for robots 2 and 3 never act on a write
(reads are perfect, the enable commands are ignored). A full board-by-base
swap matrix put the fault on those two sensor boards' connector-to-DI path,
and both patterns of the pin-drive diagnostic proved robot 2's base clean.
Rather than repair the boards, the compact robots now carry a WitMotion
WT901 on I2C line 2 (GPIO41 SDA, GPIO42 SCL, ESP32 internal pull-ups,
100 kHz), built with `-DRRV2_IMU_WT901` (envs `rrv2_wt901` /
`rrv2_wt901_ota`). `src/imu_wt901.cpp` serves the same `imu::` API as the
BNO085 transport: polled from the main loop every 20 ms, a 24-byte register
burst (accel, gyro, roll/pitch/yaw), 6-axis mode so yaw comes from the gyro
and not the magnetometer, 100 Hz output, and a quaternion built from the
Euler angles so the host, the gyro heading and the page need no change.
Verified on robot 2 on battery over Wi-Fi: about 40 samples/s, no bad
reads, gyro quiet at rest. The BNO085 boards and the swap matrix are kept
in the git history (commit 551ad68's STATUS) should they be revisited.

Robot 1 moved to the WT901 build on 2026-09-26 after its BNO085 board stopped
raising INT with either module (a fault on that sensor board's IMU path,
after the swaps). Only robot 4's build still names the BNO085, and it has
no IMU fitted. The stand-alone
Arduino sketches in `arduino/` (BNO085 reader, encoder reader, pin pattern)
were written during this debugging and stay as bench tools.

## Robot 4 without its camera (2026-09-26)

Robot 4 ran the camera build all week; on 2026-09-26 it began dropping off
Wi-Fi in bursts and then off the fleet entirely, while its main loop and heap
stayed healthy over a 200 s serial watch with the camera untouched. The same
board on the camera-free build (`rrv2_cam_nocam`, `-DRRV2_NO_CAMERA`) answered
36 of 36 pings and stayed connected. Its ToF A, absent all morning, also came
back on that build. The camera driver is therefore suspected of disturbing the
radio or the sensor bus on this board; the camera module itself was already
failing to deliver frames. Robot 4 stays on the camera-free build until the
camera is wanted again.

## Edge-of-ground detection (2026-09-26, built and simulated, not yet run on a robot)

`fleet_explore.py` now watches the nearest floor row of each front sensor
(the floor about 12 cm ahead) and treats a lost floor like a wall: back up,
turn away, with the back-up limited to ground just driven over and a hold
when the floor vanishes under every sensor. On by default in the explorer,
`--no-cliff` switches it off; `host/bench/cliff_watch.py` shows it live.
Replayed on the two robot 1 maze captures: no false alarm while driving (the
second run's last 30 s, when the robot was handled and lifted, flags as no
floor, which is the intended behaviour). Passes the simulated table edge.
Robot 4 is the intended first live test; its ToF sensors were offline
(sensor_online 0) when the check was made.

## Calibration

Robot 1 (`configs/fleet.local.json`): 62 mm wheels, 6 cm track as measured
between the wheels (confirm centre-to-centre), 3151 / 3068 counts per turn
left / right from two floor runs, `swap_sides` on, gains 0.02 / 0.01 / 0.05,
floor 20, approach speed 0.05 m/s, gyro heading on with sign +1 (the sensor
is mounted upside down; the yaw is taken about the vertical axis so the sign
stays +1). Robot 2: motor signs +1 / +1, encoder signs −1 / −1, no side swap
(both wheels roll forward on a positive command and count down doing so);
still needed: the WT901 yaw sign (a quarter turn by hand, or a one-wheel arc
on the floor, with `heading_watch.py`), the compact chassis's wheel diameter
and track, then the straight pulse and a floor run for counts per metre.
Robot 4 has signs and gains and its camera URL only; robot 3 has a
placeholder profile. To
calibrate a robot: the straight pulse with `--speed` for the signs, then a
measured floor run for counts per metre per wheel (`docs/WIFI_FLEET.md` §3).

## Open items

- Robot 2: WT901 yaw sign, compact chassis geometry, straight pulse, floor
  run, profile `calibrated`.
- Robot 3: mount the WT901 flat (label up or down) and check its yaw sign;
  the right motor connector on the base (no encoder counts with two motor
  units; robot 2's identical symptom was two cold joints); then its profile.
- Robot 4: ToF sensors back online, the live edge-detection test on a table
  with a spotter, then its directions and geometry so it can explore and map.
- Robot 1: a maze run on the WT901 build.
- IMU sample batching (100 packets/s cost the other streams a few percent).
- Move the ToF reads into the ToF task so the state cadence holds 20 Hz.
- The first-connection drop.
- Camera frames into the fleet protocol (the HTTP stream exists).
- A pose graph if loop closure over long runs is ever needed.

## How to check a robot

```bash
# the standing page server: live map, camera, Start / Stop / Reset per robot
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/fleet_server.py --headless --bind 192.168.8.2 --config configs/fleet.local.json --web 8080
# same, but every connected robot keeps its sensors running (health checks)
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/fleet_server.py --headless --bind 192.168.8.2 --config configs/fleet.local.json --sensors
# over USB: boot log and banner
host/.venv/bin/python host/bench/serial_log.py /dev/cu.usbmodemXXXX --baud 921600 --seconds 40 --send BANNER --after 30
# drive one robot's wheels by chip ID (wheels free or supervised)
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/bench/motor_pulse.py --robot ccac39d9b4dc --speed 2500 --signs=-1,1,1,-1 --swap
# closed-loop 0.5 m, maze exploration with the page, one sensor's live grid
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/bench/forward_test.py --robot ccac39d9b4dc
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/bench/explore.py --robot ccac39d9b4dc --seconds 120 --web 8080
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/bench/tof_grid.py --robot ccac39d9b4dc --sensor 1
```
