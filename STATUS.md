# Fleet status — 2026-09-30

This is a historical deployment record from source baseline `c40581c`. T01a
reconciled software documentation only; none of the hardware observations
below were remeasured. “Verified” refers to the recorded sessions, not this
software baseline. Exact deployed build hashes and calibration revisions are
unknown for all four robots; see the [inventory](docs/inventory/README.md) and
[software check record](docs/validation/baseline/2026-09-30.md).

Four robots. All share one firmware source tree, one private network header
(`include/robot_local.h`, git-ignored), one per-robot profile file
(`configs/fleet.local.json`, git-ignored) and one fleet server. Robots are
identified by chip ID; IPs come from the router's DHCP and can change, the
`rrv2-<id>.local` name does not. The git repository has no remote: nothing
has been pushed anywhere.

## Robots

| Robot | Chip ID | Chassis / board / env | Firmware | ToF | IMU | Motors + encoders | Profile |
|---|---|---|---|---|---|---|---|
| 1 | `ccac39d9b4dc` | sphere / Plus / `rrv2_wt901` | 2026-09-26 12:04; **radio-sleep-off build not yet on it** (OTA failed twice, needs USB) | 3 of 3 | WT901 on I2C line 2 (GPIO41/42), flat, yaw sign +1 (`yaw_sign.py`, encoders and IMU agreed within 1 %). Its BNO085 board stopped raising INT on 2026-09-26 with two modules and is retired | verified; speed loop, closed-loop 0.5 m runs (48.8 / 0.2 cm on the WT901), maze runs | calibrated |
| 2 | `68b639d9b4dc` | compact / Plus / `rrv2_wt901` | 2026-09-26 (recorded, radio sleep off) | 3 of 3 | WT901 on I2C line 2, ~55 Hz, yaw sign +1. **Module tilts 38° at times** (flat for the yaw-sign run, tilted an hour later and again 2026-09-29): seat it firmly before trusting the heading | verified after two cold-joint repairs; positive = forward, sides not crossed | calibrated: 62 mm wheels, 38 mm track, 3109 / 3326 counts per turn; three 0.5 m runs reached with a ±10° heading wobble (see Calibration) |
| 3 | `f0b239d9b4dc` | compact / Plus / `rrv2_wt901` | 2026-09-24 23:01 (no radio-sleep-off build yet) | 3 of 3 | WT901 answers on I2C line 2 but the module is mounted on its side (pitched 88°): no usable heading until it is flat | left side drives and counts; **right side drives but never counts** (two motor units tried: the base's right connector) | placeholder |
| 4 "CAM" | `70b48b0af6e8` | sphere / Sense / **`rrv2_cam_nocam`** | 2026-09-26 (recorded, radio sleep off) | 2 of 2: **A points 35° right, B 35° left, no centre sensor** (profile `tof_left` 1, `tof_center` −1, `tof_right` 0) | none fitted | verified both ways; **directions not yet identified** (which wheel each channel turns, and forward/backward) | geometry set (62 mm wheels, 60 mm track); signs and counts pending; not `calibrated` |

Last known addresses on the bench router: robot 1 `192.168.8.164`, robot 2
`192.168.8.104`, robot 3 `192.168.8.194`, robot 4 `192.168.8.201`.

## Historically recorded verification

- **Boot, Wi-Fi, OTA** on every robot: sensors self-assign addresses, the
  robot joins Wi-Fi, connects to the fleet server, streams state and takes
  over-the-air updates (`rrv2_wt901_ota`, `rrv2_cam_nocam_ota`, `rrv2_ota`).
  Over-the-air uploads hang or fail when the bench link is stalling; USB is
  the fallback.
- **Idle until told otherwise**: with no host, or a host that has not sent
  SENSORS on, the ToF sensors are stopped and in their low-power mode and the
  IMU idles; the server sends SENSORS on for a waypoint or an exploration
  (the page's Start) and off afterwards.
- **Wheel-speed control**: symmetric H-bridge drive and a 100 Hz per-wheel PI
  loop in the firmware (`DRIVE_SPEED`, signs and gains from `CONFIG`).
- **Closed-loop 0.5 m forward**: robot 1 five runs within 1 cm of the tape
  (encoder heading, then WT901 heading); robot 2 three runs reached, with a
  heading wobble not yet tuned out.
- **IMU heading in the odometry**: heading from the IMU yaw whenever the
  stream is running (BNO085 100 Hz or WT901 ~50 Hz), encoders otherwise;
  distance always from the encoders; the heading loop is damped on the
  measured yaw rate.
- **Maze exploration** (`host/fleet_explore.py`): two 60 s runs on robot 1 in
  the maze on 2026-09-23, 7 to 9 turns each, no wall contact.
- **Link robustness** (2026-09-26): a radio stall drops sensor frames instead
  of the session and the firmware only gives up after 1.5 s; the host carries
  odometry, map and a running exploration over a reconnect within a minute
  and restarts the exploration by itself; a late drive ACK pauses the drive
  (the firmware lease stops the wheels) and only 1.5 s of silence faults it.
- **Live map and web page** (`host/fleet_map.py`, `host/fleet_web.py`): the
  server maps every calibrated robot as frames arrive and `--web 8080`
  serves the page: robot cards (name, chip ID, connected in green / not in
  red, Start, Stop), STOP ALL and RESET MAP in the header, the live maps of
  robots 1 to 3, a status line per robot. The camera and merged-map panels
  and the manual (WASD) control were added and removed again on 2026-09-26.
- **Host suite**: 66 offline tests (compiled C++ command guard, simulator in
  a box arena with a table edge, scan matcher, reconnect carry-over, web
  page). T01a reran all 66 successfully and built all twelve firmware
  environments; no hardware validation was performed.

## Critical details

- **Credentials** live only in `include/robot_local.h` (Wi-Fi, fleet token,
  OTA password, router admin password). Losing it means reflashing every robot
  over USB with a new copy. The fleet server needs the same token in
  `RRV2_FLEET_TOKEN`; OTA needs the password in `RRV2_OTA_PASSWORD`.
- **The 2026-09-26 record attributes session drops to the bench link.**
  Every robot dropped in the same second as another one several times that
  afternoon, on different firmware builds, and the Mac's USB-C Ethernet
  adapter lost its address three times that day. A robot "moving for a second
  then stopping" was this. Reseat the adapter and its cable at the router, or
  power cycle the router; the Mac can also join the router's 5 GHz Wi-Fi
  instead (office internet is lost while joined). Robot 2 held a clean link
  on 2026-09-29; a long run under load is the real test.
- **Wi-Fi modem sleep is now off by default** (`RRV2_WIFI_MODEM_SLEEP 0`),
  a precaution taken during the drop investigation; robots 2 and 4 carry it,
  robot 1 and 3 do not yet. Transmit power stays at 11 dBm, packets batched.
- **Robot 4's camera driver is left out** (`rrv2_cam_nocam`): with it
  compiled in, the board's Wi-Fi dropped in bursts and ToF A vanished; on the
  camera-free build both held. The OV3660 module was also delivering no
  frames. `rrv2_cam` keeps the camera for when it is wanted.
- **Any bench script takes the fleet port**, so the web page is down while
  one runs and returns when it ends.
- **Motors**: about 80 % raw PWM is needed to start a wheel; the speed loop
  handles that itself and the profile's `min_pwm` (20) is only a floor. Robot
  1's motors were swapped between sides on 2026-09-23, which crossed the
  driver channels: its profile carries `swap_sides: true`. A straight drive
  with equal counts cannot reveal a side swap; command one side faster and
  watch which way the robot turns. A wrong sign stops that wheel after 300 ms.
- **Cold joints are the common fault on the compact robots**: on robot 2 a
  ground pin and an encoder line at the left motor connector, earlier a ToF
  LPn line, and the decoder inputs on robot 3. A wheel that is driven but
  never counts, or a sensor that appears and vanishes, is a joint first.
- **ToF grids as mounted** (robot 1): A points 25° left, B straight, C 25°
  right. Each 8×8 grid is rotated: the 8-zone groups run horizontally with the
  index increasing to the left, and the last three positions of each group
  look at the floor at 12 to 28 cm. The explorer and the mapper skip those.
  The layout is per profile (`tof_left`, `tof_center`, `tof_right`); robot 4
  has two angled sensors and no centre.
- **No battery telemetry** (no free pin). A drained pack looks like a robot
  that never joins Wi-Fi, or like motors that are driven but never turn; the
  boot banner's `last_reset=BROWN-OUT` line is the only hint.
- **Sensor addresses are volatile**: they survive ESP32 resets and LPn toggles
  but not a sensor power cycle. The bench sketch's `SEL` hold is saved to
  flash and skips the sequence at boot until `INIT`.
- **State packets arrive at about 16 Hz, not 20**: reading three ToF sensors
  takes 0.7 s of every second of loop time. Within the host's limits.
- **Scan matching is modest**: bounded corrections, no pose graph; on the
  maze captures it yields a map equivalent to plain odometry.

## IMU: WT901 on all three Plus robots (2026-09-24 to 26)

The BNO085 sensor boards built for robots 2 and 3 never act on a write, and a
full board-by-base swap matrix put the fault on those boards' connector-to-DI
path. Rather than repair them, the compact robots got a WitMotion WT901 on I2C
line 2 (GPIO41 SDA, GPIO42 SCL, ESP32 internal pull-ups, 100 kHz), built with
`-DRRV2_IMU_WT901` (`rrv2_wt901` / `rrv2_wt901_ota`). `src/imu_wt901.cpp`
serves the same `imu::` API as the BNO085 transport: polled from the main loop
every 10 ms, a 24-byte register burst, 6-axis mode so yaw comes from the gyro
and not the magnetometer, 100 Hz output, a quaternion built from the Euler
angles. On 2026-09-26 robot 1's BNO085 board also stopped raising INT (with
two modules, after the swaps), so robot 1 runs the WT901 build too. The
module must sit flat: yaw is about its own Z axis. `yaw_sign.py` finds the
sign from a there-and-back wheel arc and refuses a tilted module.

## Edge-of-ground detection (2026-09-26, built and simulated, no live result yet)

`fleet_explore.py` watches the nearest floor row of each front sensor (the
floor about 8 to 12 cm ahead) and treats a lost floor like a wall: back up,
turn away, with the back-up limited to ground just driven over and a hold
when the floor vanishes under every sensor. On by default in the explorer,
`--no-cliff` switches it off; `host/bench/cliff_watch.py` shows it live.
Replayed on the two robot 1 maze captures: no false alarm while driving.
Passes the simulated table edge. Two live watches on robot 4 recorded no
slide (once a formatting crash, once the robot's link dropped during the
slide), so the hand test on a real edge is still to be done.

## Calibration

- Robot 1: 62 mm wheels, 6 cm track, 3151 / 3068 counts per turn, `swap_sides`
  on, gains 0.02 / 0.01 / 0.05, floor 20, approach speed 0.05 m/s, WT901 yaw
  sign +1. Closed-loop 0.5 m on the WT901: odometry 48.8 / 0.2 cm, tape
  49 / 4.5 cm left, the 4.5 cm being the 3.8° the yaw-sign arc left the robot
  pointing before the run (do the arc before lining up on the tape).
- Robot 2: 62 mm wheels, 38 mm track, motor signs +1 / +1, encoder signs
  −1 / −1, no side swap, WT901 yaw sign +1, 3109 / 3326 counts per turn from
  a floor run (the ratio varies 7 to 9 % between runs: one wheel grips and
  slips). Three 0.5 m runs reached (odometry 48.2 to 48.6 cm; tape 47 / 4.5 cm
  right, then 49 / 9 cm left) with the heading swinging ±10° during the run;
  the gyro and encoders agree on the swings, so the chassis really yaws.
  Profile now: `heading_gain` 3.0, `heading_damping_s` 0.5, cruise 0.10 m/s,
  untested. The tilted WT901 (38° at the last check) is a suspect for the
  wobble and must be seated flat first.
- Robot 4: 62 mm wheels, 60 mm track, ToF layout A right / B left / no
  centre; signs, counts and yaw sign pending.
- Robot 3: placeholder profile.

## Open items

- Robot 2: seat the WT901 flat; a 0.5 m run on the retuned profile; then a
  maze run.
- Robot 1: the radio-sleep-off build over USB (15 s); then a maze run to
  confirm the link holds under load.
- Robot 4: the right-then-left pulse while watched, for its signs; a floor
  run for counts; the live edge test on a table with a spotter.
- Robot 3: the right motor connector on the base (robot on: 3.3 V at the
  encoder supply pin and ground continuity; power off: ohms from the two
  signal pins to LH1 / LH2, GPIO1 / GPIO43); WT901 mounted flat; the
  radio-sleep-off build; then its profile.
- A git remote, so the repository is backed up somewhere.
- IMU sample batching; ToF reads into the ToF task (20 Hz state cadence);
  camera frames into the fleet protocol; a pose graph for long runs.

## Historical operator procedure (not executed by T01a)

```bash
# the standing page server: cards, Start / Stop, live maps
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/fleet_server.py --headless --bind 192.168.8.2 --config configs/fleet.local.json --web 8080
# same, but every connected robot keeps its sensors running (health checks)
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/fleet_server.py --headless --bind 192.168.8.2 --config configs/fleet.local.json --sensors
# over USB: boot log and banner
host/.venv/bin/python host/bench/serial_log.py /dev/cu.usbmodemXXXX --baud 921600 --seconds 40 --send BANNER --after 30
# wheels by chip ID (wheels free or supervised); yaw sign from a wheel arc; closed-loop 0.5 m
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/bench/motor_pulse.py --robot ccac39d9b4dc --speed 2500 --signs=-1,1,1,-1 --swap
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/bench/yaw_sign.py --robot 68b639d9b4dc --write
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/bench/forward_test.py --robot ccac39d9b4dc
# exploration with the page, the edge detector live, one sensor's live grid
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/bench/explore.py --robot ccac39d9b4dc --seconds 120 --web 8080
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/bench/cliff_watch.py --robot 70b48b0af6e8
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/bench/tof_grid.py --robot ccac39d9b4dc --sensor 1
```
