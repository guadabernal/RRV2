# RRV2 — robot firmware and host tools

Firmware and host tooling for a small fleet of ESP32-S3 robots built on the
Seeed XIAO ESP32S3 and a custom carrier: VL53L5CX time-of-flight sensors, a
WT901 or BNO085 IMU, a DRV8410 dual H-bridge with quadrature encoders, and on one robot
an OV3660 camera. Each robot streams its sensors over Wi-Fi to a Python fleet
server with a live GUI, takes drive commands from it, and accepts over-the-air
firmware updates. The USB serial protocol of the original `marker_study` rig
is unchanged ([PROTOCOL.md](PROTOCOL.md), v1 plus the §6 motor commands), so
the rig's capture and analysis tools run here as they are.

## Fleet

| Robot | Module | Board file | Build envs | Sensors |
|---|---|---|---|---|
| 1 | XIAO ESP32S3 Plus, 16 MB, sphere chassis | `include/boards/plus.h` | `rrv2_wt901`, `rrv2_wt901_ota` | 3 × VL53L5CX behind an LPn decoder, WitMotion WT901 over I2C line 2 (its BNO085 board is retired; `rrv2` keeps that driver) |
| 2, 3 | compact chassis, same Plus carrier | `include/boards/plus.h` | `rrv2_wt901`, `rrv2_wt901_ota` | 3 × VL53L5CX behind an LPn decoder, WitMotion WT901 over I2C line 2 |
| 4 "CAM" | XIAO ESP32S3 Sense, 8 MB + 8 MB PSRAM | `include/boards/cam.h` | `rrv2_cam_nocam`, `rrv2_cam_nocam_ota` (camera-free); `rrv2_cam` with the OV3660 driver | 2 × VL53L5CX on one bus, angled 35° left and right; OV3660 camera (driver left out at present) |

Recorded state of each robot, historical observations, and open items are in
[STATUS.md](STATUS.md). The [redacted inventory](docs/inventory/README.md)
keeps unknown deployment revisions explicit. The
[2026-09-30 software baseline](docs/validation/baseline/2026-09-30.md) records
66 passing host tests and all twelve firmware builds; no hardware was tested.

Robots are told apart by their factory chip ID, which is the `robot_id` in the
USB banner, the `rrv2-<id>.local` hostname, and the key in the fleet server's
per-robot profile file. Every robot is built from the same sources: the board
file selected by the env's `-DRRV2_BOARD_*` flag supplies the pin map and
sensor topology, and the git-ignored `include/robot_local.h` supplies the
Wi-Fi credentials, fleet token, OTA password, and per-unit hardware flags.

## Layout

```
RRV2/
├── STATUS.md                     fleet status: what works on which robot, critical details, open items
├── platformio.ini                build envs (table below)
├── src/
│   ├── main.cpp                  robot firmware: USB protocol, motors/encoders, sensors, fleet link, OTA
│   ├── fleet_network.cpp         Wi-Fi fleet client: TCP stream, command guard, ArduinoOTA
│   ├── tof_multi.cpp             multi-sensor VL53L5CX bring-up (three bus topologies)
│   ├── imu_bno085.cpp            BNO085 SHTP-over-SPI transport in its own task
│   ├── imu_wt901.cpp             WT901 over I2C (line 2), same imu:: API; built with -DRRV2_IMU_WT901
│   ├── camera_stream.cpp         CAM board: HTTP viewer, JPEG capture, MJPEG stream, sensor standby
│   ├── bringup.cpp               bare-metal console: motor ramp, encoder direction, I2C scan
│   ├── conntest.cpp              connection test: USB, both I2C lines, BNO085 over SPI/I2C/UART
│   ├── tofinit.cpp               ToF bench sketch: assignment sequence, select-line holds, pin drive
│   └── camtest.cpp               camera test for the Sense: JPEG over USB
├── include/
│   ├── board_config.h            selects a board file from the build flag
│   ├── boards/plus.h, cam.h      every GPIO each robot uses, plus sensor topology
│   ├── robot_local.example.h     template for the private include/robot_local.h
│   ├── fleet_config.h            network defaults and RRV2_HAS_* hardware flags
│   ├── fleet_wire.h              fleet packet format and command guard (shared with the host tests)
│   ├── fleet_network.h, tof_multi.h, imu_bno085.h, camera_stream.h
├── arduino/                      stand-alone Arduino IDE sketches for bench checks
│   ├── bno085_serial/            BNO085 over SPI: prints each handshake stage and the readings
│   └── encoder_serial/           both encoders: counts, deltas and raw pin levels; l / r pulse a motor
├── PROTOCOL.md                   USB wire protocol (v1 + §6 motor commands)
├── docs/
│   ├── FLEET_PROTOCOL.md         Wi-Fi fleet protocol
│   ├── WIFI_FLEET.md             network setup, first install, calibration, OTA
│   ├── VALIDATION_*.md           validation records
│   └── marker_study*, quick_test* reference docs inherited from the rig
├── configs/
│   ├── fleet.example.json        per-robot profile template → fleet.local.json (ignored)
│   └── trials/*.yaml             trial plans for the rig tools
├── host/
│   ├── fleet_server.py           fleet server: sessions, recorder, waypoint controller, exploration, live maps
│   ├── fleet_gui.py              Tk dashboard
│   ├── fleet_web.py              HTTP page: live map, camera, per-robot Start / Stop / Reset, STOP ALL
│   ├── fleet_navigation.py       robot profiles, odometry (encoders + gyro heading), guidance
│   ├── fleet_explore.py          random maze exploration on the three front ToF sensors
│   ├── fleet_map.py              live occupancy map with scan matching
│   ├── fleet_protocol.py         packet layouts shared with the firmware
│   ├── fleet_sim.py              simulated robots (optional box arena)
│   ├── bench/                    serial_log, motor_pulse, forward_test, heading_watch, explore, tof_grid, enc_watch
│   ├── postprocess/              maze_map.py: occupancy map from a capture (README inside)
│   ├── link.py, protocol.py, runner.py, quick_test.py, collect_*.py, plot_*.py, analyze.py, orient.py
│   └── tests/                    offline suite, synthetic device, fleet integration tests
└── data/                         captures, maps and figures (ignored)
```

## Firmware

### Build environments

| Env | Board | Purpose |
|---|---|---|
| `rrv2` | Plus | BNO085 variant retained for compatibility, USB upload |
| `rrv2_ota` | Plus | same image over Wi-Fi (`espota`, password from `RRV2_OTA_PASSWORD`) |
| `rrv2_wt901`, `rrv2_wt901_ota` | Plus | the same firmware with a WT901 on I2C line 2 instead of the BNO085 (recorded robots 1–3) |
| `rrv2_cam` | Sense | robot firmware for robot 4, USB upload |
| `rrv2_cam_ota` | Sense | same over Wi-Fi |
| `rrv2_cam_nocam`, `rrv2_cam_nocam_ota` | Sense | the same board with the camera driver left out (robot 4's current build) |
| `bringup` | either | bare-metal console at 115200: motor ramp, encoder direction, I2C scan |
| `conntest` | either | connection test at 115200: `SCAN`, `SPI`, `UARTRVC` |
| `tofinit` | either | ToF bench sketch at 115200 (commands below) |
| `camtest` | Sense | camera test at 115200: `SNAP` sends a JPEG as base64 |

```bash
pio run -e rrv2 -t upload --upload-port /dev/cu.usbmodemXXXX     # first install, also lays down the OTA partitions
export RRV2_OTA_PASSWORD=$(sed -n 's/.*RRV2_OTA_PASSWORD "\(.*\)"/\1/p' include/robot_local.h)
pio run -e rrv2_ota -t upload --upload-port 192.168.8.164        # every update after that
pio run -e rrv2_cam_ota -t upload --upload-port 192.168.8.201    # robot 4
```

### What the robot firmware does at boot

1. Puts the H-bridge into coast before anything else and starts a 10 ms timer
   that enforces motor leases and runs the per-wheel speed loop (a PI
   controller on encoder counts/s, symmetric slow-decay drive) even if the
   main loop stalls.
2. Starts Wi-Fi and the fleet client (`fleet_network.cpp`): modem sleep off,
   11 dBm transmit power, outgoing packets batched into one TCP segment per
   25 ms (all three overridable in the local header). The OTA listener comes
   up as soon as the network does.
3. Brings up the ToF sensors (`tof_multi.cpp`) in a separate task, so a
   misbehaving sensor cannot hold up the boot, the network, or OTA. Every
   VL53L5CX powers up at 0x29, so they are enabled one at a time and given
   their own addresses (0x2A, 0x2B, 0x2C); sensors still powered from a
   previous run are recognised at their addresses and re-initialised.
   Uploads run at 400 kHz; a sensor that stalls its upload is abandoned after
   20 s, the I2C driver is rebuilt, and the sequence retries (three attempts
   per boot). Ranging runs at 1 MHz with a per-boot fallback to 400 kHz. Any
   present sensor puts the subsystem online: position A streams over USB and
   Wi-Fi, the others over Wi-Fi. If no sensor answers, the loop keeps looking
   every 3 s. The sequence's log lines are held until the fleet link is up,
   so a boot can be watched from the fleet server.
4. Starts the IMU task (`imu_bno085.cpp`) when the board file has one.
5. Prints the banner (`robot_id`, `board`, `fw_build`, `last_reset`,
   sensor and IMU status) and enters the loop: USB commands, motor service,
   fleet poll, sensor frames, IMU samples.

### Configuration

- `include/robot_local.h` (copy of `robot_local.example.h`, git-ignored):
  Wi-Fi SSID and password, the host's IPv4 address and port, the 32-hex fleet
  token, the OTA password, `RRV2_HAS_MOTORS/ENCODERS/TOF`, and optional pin
  overrides. The same file is compiled into every robot.
- `include/boards/*.h`: the complete pin map of each board and its ToF
  topology. Left and right mean the chassis side.
- `platformio.ini`: the env picks the board file and the flash/PSRAM layout.

### Sensors

**ToF.** `tof_multi` supports three ways of putting several VL53L5CX on the
I2C lines, selected by the board file:

| Topology | Board | How sensors are isolated at boot |
|---|---|---|
| `TOF_TOPOLOGY_DECODER` | Plus | one bus, an SN74LVC139 + LVC86 network drives each LPn from two select GPIOs; a physical ENABLE switch gates all |
| `TOF_TOPOLOGY_ONE_LPN` | CAM | one bus, one controllable LPn (the other tied high) |
| `TOF_TOPOLOGY_PER_BUS` | — | one sensor per I2C line, addresses unchanged |

The bus runs at 1 MHz with a 400 kHz fallback. Config commands over USB act on
position A; the other positions copy A's settings at boot.

**IMU.** Two options behind one `imu::` API, chosen by the build env. On
robots 1, 2 and 3 a WitMotion WT901 sits on I2C line 2 (GPIO41/42, internal
pull-ups, 100 kHz), polled from the main loop with a 10 ms requested interval in 6-axis mode; its
Euler angles are turned into the same quaternion packet. The retained BNO085 build variant
drives its IMU over SPI by a small SHTP transport that follows
the no-WAKE rules: every transaction happens inside an INT window, host writes
ride the next window, and the sensor is serviced from its own task so INT is
answered within a millisecond. The game rotation vector (gyro and
accelerometer, no magnetometer, so the heading is relative to power-up and
immune to indoor steel), calibrated gyro, and accelerometer at 100 Hz go to
the fleet as IMU packets; `IMU` over USB prints the latest sample.

**Camera.** When built with `rrv2_cam` and camera initialization succeeds,
the CAM firmware runs a small HTTP server
(`camera_stream.cpp`); the recorded robot 4 deployment excludes this driver.
`http://<robot>/` is a viewer page with Play and Pause,
`/capture` returns one JPEG, and the MJPEG stream is on port 81 at `/stream`
(its own server, so the controls stay responsive). The page loads paused. The
sensor runs at 10 MHz, the stream is capped at 10 fps, and Pause, closing the
page, or 30 s without a request puts the sensor into software standby and
stops its clock: it runs hot at full rate. Frames are not part of the fleet
protocol. `camtest` is the USB-only test sketch for the same sensor.

**Sensors run only on request.** A fleet host that has sent SENSORS on (the
server does so for a waypoint or an exploration, or for every robot with
`--sensors`), or a USB host holding the port with streaming on, keeps the ToF
sensors ranging and the IMU at 100 Hz. A merely connected host leaves them
idle. One second after the last request ends the ToF sensors are stopped and
put in the VL53L5CX low-power mode (firmware and configuration retained, so a
wake takes milliseconds) and the IMU drops to a 4 Hz keep-alive rate, which it
needs because without a WAKE line it can only be reconfigured inside its own
report windows. The bring-up at boot still starts every sensor once, so the
boot log shows their health, then idles them.

### USB commands

All the v1 commands in [PROTOCOL.md](PROTOCOL.md) (`PING`, `CFG`, `BANNER`,
`RES`, `FREQ`, `SHARP`, `TAG`, …), the §6 motor commands (`MOT L|R|B <pct>
<ms>`, `MOT STOP`, `ENC`), `SPD <leftCps> <rightCps> <ms>` (speed-loop drive
with the current CONFIG signs), and `IMU` (latest sample) and `IMURST
LOW|HIGH|RUN` (park the IMU reset line for a meter). Serial is 921600; frames are
COBS-framed binary, commands are ASCII lines. USB motion commands are refused
while the fleet controller owns the motors.

### Bench sketch commands (`tofinit`, 115200)

`INIT` runs the assignment sequence and starts ranging on every sensor found;
`SCAN` lists bus addresses; `WALK` steps through the four select states and
lists who answers in each; `SEL 00|01|10|11` parks a select state (kept across
resets until `INIT`); `LPNTEST` checks that an assigned address survives an
LPn toggle and measures how fast a board drops off the bus; `RAWID <hex>` and
`STOPRAW <hex>` talk to a sensor through raw registers; `BUSCLR` runs I2C bus
recovery; `PINS` dumps the select GPIOs' register configuration; `DRIVE
<gpio> 0|1|z`, `PATTERN`, `PATTERN2` park the sensor-connector lines for a
meter.

## Network

Robots connect to the host's TCP port 7447 and speak the fleet protocol in
[docs/FLEET_PROTOCOL.md](docs/FLEET_PROTOCOL.md): HELLO with capabilities and
the shared token, STATE at 20 Hz (encoders, PWM, RSSI, heap), TOF frames per
sensor with a sensor index, IMU samples at 100 Hz, LOG lines, and host
CONFIG (profile signs and gains), SENSORS (run or idle), DRIVE_SPEED (wheel
speeds in counts/s), raw DRIVE and STOP commands guarded by session,
sequence, lease, and age checks. Setup, calibration, exploration, the live
map page and OTA are in [docs/WIFI_FLEET.md](docs/WIFI_FLEET.md).

## Host

```bash
uv venv --python 3.12 host/.venv-fleet                                    # Tk 8.6 for the GUI
uv pip install --python host/.venv-fleet/bin/python -r host/requirements-fleet.txt
host/.venv-fleet/bin/python host/fleet_server.py --demo                   # two simulated robots
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/fleet_server.py --config configs/fleet.local.json
```

- **`fleet_server.py`, `fleet_gui.py`, `fleet_navigation.py`**: server,
  recorder, waypoint controller and the Tk dashboard (per-robot cards, a
  sensor selector for the ToF heatmap, IMU and all streamed values, Forward
  and Explore buttons). Profiles hold each robot's geometry, signs, gains,
  side swap, gyro-heading switch and camera URL. Captures go to
  `data/fleet_*.jsonl` with every packet and command.
- **`fleet_explore.py`**: random maze exploration on the three front ToF
  sensors: forward, ease off and steer away from the closer wall, back up
  when blocked, gentle arc through a random angle away from the closer side;
  edge-of-ground detection on the nearest floor row of the same sensors.
- **`fleet_map.py`**, **`fleet_web.py`**: a live occupancy map per calibrated
  robot (ToF rays from the odometry pose interpolated at each frame's time,
  scan matching for drift correction) and the HTTP page that shows it next to
  the robot's camera stream with per-robot Start / Stop / Reset map and STOP
  ALL (`--web PORT` on the server or the explore script).
- **`postprocess/`**: `maze_map.py` replays a capture through the same mapper
  and renders it; README inside.
- **`bench/`**: `serial_log.py` (a robot's USB boot log, optionally sending a
  command), `motor_pulse.py` (pulse each wheel by chip ID with raw PWM or,
  with `--speed`, through the speed loop; `--swap` for crossed sides),
  `forward_test.py` (closed-loop 0.5 m through the waypoint controller),
  `heading_watch.py` (IMU yaw against the encoder heading while the robot is
  turned by hand), `yaw_sign.py` (finds and stores the IMU yaw sign from a
  there-and-back wheel arc), `explore.py` (headless exploration with a live status
  line, optional `--web`), `cliff_watch.py` (the edge-of-ground detector
  live, without driving), `tof_grid.py` (one sensor's 8×8 grid live, for
  mounting orientation), `enc_watch.py` (encoder counts while wheels are
  turned by hand).
- **Rig tools** (`host/.venv`, `requirements.txt`): `quick_test.py`,
  `runner.py`, `collect_round.py`, `collect_video_round.py`, `orient.py`, the
  `plot_*.py` viewers, `analyze.py`, `quick_report.py`.

### Tests (offline, no hardware)

```bash
cd host && .venv/bin/python -m pytest -q tests
```

The 62 tests cover the USB protocol and every command against the synthetic
device, the dihedral transforms and trial runner, and the fleet: Python/C++
packet compatibility (the C++ command guard is compiled and run, including
the speed, config and sensor commands), bad and fragmented packets, duplicate
IDs, token checks, per-robot fault isolation, lease expiry, reconnects,
calibration gating, side-swapped profiles, gyro heading with encoder
fallback, exploration in a simulated box without wall contact, the live map
and scan matcher, the web page's endpoints, and full captures with three
simulated sensors per robot.

## Differences from the marker_study rig

| | marker_study | RRV2 |
|---|---|---|
| Board | Waveshare ESP32-S3-Zero | XIAO ESP32S3 Plus (16MB flash) |
| Build | Arduino IDE | PlatformIO (`pio run -t upload`) |
| I2C | SDA=8, SCL=9 | SDA=**GPIO8**, SCL=**GPIO7** (sense-board I2C Line 1) |
| Marker LED | GPIO13 MOSFET | none — GPIO13 belongs to the SPI PLUS bus. Banner reports `led_gpio=-1`, `led_pwm_ok=0`; `LED ON`/`BLINK` answer `ERR`. LED trial phases will fail by design; tape/visibility captures work. |
| Motion indicator | edit library platform.h | `-DVL53L5CX_DISABLE_MOTION_INDICATOR` build flag in platformio.ini |
| Motors | none | DRV8410 + encoders, `MOT`/`ENC` commands (PROTOCOL.md §6) |

`configs/orientation.json` is deliberately **not** carried over: the dihedral
transform depends on how the sensor is mounted, and the robot mount is new.
The first real `quick_test.py` run launches the two-position wizard
automatically (or run `host/orient.py`).

## Trial YAML schema

`configs/trials/*.yaml`. `tape_pilot.yaml` and `led_pilot.yaml` are the fully
commented long-form examples implementing the S0–S3 stack; the quick plans
(`quick_tape.yaml`, `quick_led.yaml`, `quick_*_center.yaml`) extend the same
schema with a top-level `setup_commands` list applied before the first phase,
a per-phase `expect:` map that every captured frame is validated against
(resolution, freq, sharpener, order, mode, LED state), and a `pairs:` list of
reference/active phases that `quick_report.py` analyses.

```yaml
trial:                      # ground truth copied into every row
  marker_type: tape         # tape | led | none
  distance_m: 1.0           # phases may override distance_m/bearing_deg/yaw_deg/lighting
  bearing_deg: 0.0
  yaw_deg: 0.0
  lighting: "indoor, ceiling lights on"
defaults:                   # per-phase fallbacks
  capture_frames: 30        # ~2 s at 15 Hz
  settle_s: 0.5             # wait after commands/prompt before capture
  countdown_s: 30           # manual-phase countdown; Enter skips
drift:                      # optional; omit to skip bracketing
  frames: 10
  sig_threshold_kcps: 80    # pre/post bracket disagreement => drift_flag=1 on all rows
  amb_threshold_kcps: 10
  prompt_post: "Restore the starting scene."
assert:                     # post-phase change detection floors
  sig_floor_kcps: 80
  amb_floor_kcps: 10
phases:                     # ordered; five types
  - name: s3_tape           # manual: prompt + countdown, then capture
    type: manual            # led_on | led_off: send LED command, settle, capture
    scene_state: S3         # S0|S1|S2|S3
    tag: s3                 # stamps frames in-band; <=32 bytes
    prompt: "Uncover the tape."
    # optional: capture_frames, settle_s, countdown_s, distance_m, ...
  - name: cfg               # set_config: run commands, settle, capture
    type: set_config        # (capture_frames: 0 => commands only, no capture)
    scene_state: S3
    tag: cfg
    commands: ["MODE AUTO", "INTEG 12"]
  - name: s3_sweep          # config_sweep: expands into one capture per variant
    type: config_sweep      # marker placement is expensive; config is free and
    scene_state: S3         # unrecoverable in post — sweep while it's placed
    tag: s3sw               # variant tag = "<tag>-<suffix>"
    variants:
      - {suffix: sh0, commands: ["SHARP 0"]}
      - {suffix: sh20, commands: ["SHARP 20"]}
    restore: ["SHARP 5"]    # sent after the last variant
```

Runner behaviors: post-phase one-line change summary vs the most recent
capture with a *different* scene state (`[r]etry/[c]ontinue/[a]bort` when a
scene-changing phase shows no change); drift bracket before the first phase
and after a restore prompt at the end; Ctrl-C / `LinkError` still close the
CSV and write the sidecar; LED + blink + tag are cleared at teardown. Each
trial writes `data/<trial_id>/frames.csv` (one row per frame, 855 columns;
dictionary in `docs/marker_study_reference.md` §6) plus a `meta.json` sidecar
with the banner, resolved YAML, orientation, and per-phase summaries.

## Analysis metrics

`analyze.py` (long-form trials) prints a table and writes
`data/<trial_id>/metrics.csv`. The marker channel is `signal_per_spad` for
tape and Δ`ambient_per_spad` for the LED; all differencing skips
`led_transition == 1` rows.

- marker zone set + core blob, from the S3−S2 delta in the marker channel
- contrast ratio, marker zones vs background zones
- blob centroid (raw + display coords) and bearing/elevation in degrees
- contamination count: above-threshold 8-connected neighbours of the core
  blob (blooming)
- `target_status` distribution, marker vs background zones (S3)
- `nb_spads_enabled` delta (S3−S2) in marker zones
- distance error in tape zones vs recorded ground-truth `distance_m`
- ambient-leak check (tape): ambient in the tape zones must be statistically
  identical between S2 (covered) and S3 (exposed); PASS/FAIL by permutation test
- `top_zones_by_delta`, always reported so a too-high `--threshold` is a
  number you read off and pass back, never a dead end

`quick_report.py` (quick plans) analyses every reference/active pair in
`pairs:` and writes `quick_metrics.csv` (detected, bearing, strength, range for
tape, blinding for LED), `quick_summary.txt`, and the `quick_*.png` figures.

## Reference docs (`docs/`)

- `FLEET_PROTOCOL.md` — the Wi-Fi fleet protocol: envelope, packet kinds,
  handshake, command guard, capture format.
- `WIFI_FLEET.md` — router requirements, first USB install, robot profiles and
  calibration, the physical 0.5 m test, maze exploration, the live map page,
  OTA updates.
- `VALIDATION_2026-07-28.md`, `VALIDATION_WIFI_2026-09-15.md` — validation
  records of the rig package and of the fleet software.
- `marker_study_reference.md` — the original rig README: command reference,
  CSV column dictionary, run order, known deviations.
- `quick_test_rig.md`, `QUICK_TEST.md` — the 20-minute feasibility plan the
  `quick_*.yaml` implement.
- `marker_study.ino` — the rig firmware `src/main.cpp` was ported from.

## Lineage

As of 2026-09-15 this folder is the only live copy of the rig code. The earlier
copies (`~/dev/marker_study`, `~/dev/newBoardTest`, and their zips) were
retired. The real captures they produced live in
`~/dev/robot-data/marker_study/` with their own `orientation.json`, and re-plot
with the tools here.
