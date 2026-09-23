# Fleet status — 2026-09-23

Four robots. All share one firmware source tree, one private network header
(`include/robot_local.h`, git-ignored), one per-robot profile file
(`configs/fleet.local.json`, git-ignored) and one fleet server. Robots are
identified by chip ID; IPs come from the router's DHCP and can change, the
`rrv2-<id>.local` name does not.

## Robots

| Robot | Chip ID | Board / env | Firmware | ToF | IMU | Motors + encoders | Camera | Profile |
|---|---|---|---|---|---|---|---|---|
| 1 | `ccac39d9b4dc` | Plus / `rrv2` | 2026-09-23 11:34 (before the idle-until-Start change; one more flash + battery cycle needed) | 3 of 3; sleep/wake verified | working over SPI; yaw sign checked; **offline after any OTA until a battery power cycle** | verified; speed loop, closed-loop 0.5 m, maze runs | — | calibrated (see below) |
| 2 | `68b639d9b4dc` | Plus / `rrv2` | 2026-09-23 16:33 (current) | none plugged in (user debugging the sensor board) | not responding (hardware) | not yet tested | — | none |
| 3 | `f0b239d9b4dc` | Plus / `rrv2` | 2026-09-22 | 3 of 3 (sensor A's board was replaced) | asserts INT, SPI returns garbage | right wheel gave no counts on 2026-09-22 | — | none |
| 4 "CAM" | `70b48b0af6e8` | Sense / `rrv2_cam` | 2026-09-23 16:19 (current) | 2 of 2; idle-until-Start verified | none fitted | verified, drives straight on raw PWM | live MJPEG on port 81, viewer on port 80; `camera_url` in its profile | signs and gains only, not calibrated |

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
  that never joins Wi-Fi; the boot banner's `last_reset=BROWN-OUT` line is the
  only hint. Switch robots off overnight.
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

## Calibration

Robot 1 (`configs/fleet.local.json`): 62 mm wheels, 6 cm track as measured
between the wheels (confirm centre-to-centre), 3151 / 3068 counts per turn
left / right from two floor runs, `swap_sides` on, gains 0.02 / 0.01 / 0.05,
floor 20, approach speed 0.05 m/s, gyro heading on with sign +1 (the sensor
is mounted upside down; the yaw is taken about the vertical axis so the sign
stays +1). Robot 4 has signs and gains and its camera URL only; robots 2 and 3
have no profile. To calibrate a robot: the straight pulse with `--speed` for
the signs, then a measured floor run for counts per metre per wheel
(`docs/WIFI_FLEET.md` §3).

## Open items

- Robot 1: flash the idle-until-Start build (needs one battery power cycle
  after), then run the closed-loop and maze tests once more on it.
- Robot 4: straight-line calibration so it can explore and map.
- Robots 2 and 3: IMUs (PS0/PS1 jumpers first), motor tests, profiles;
  robot 3's right encoder.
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
