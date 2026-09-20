# RRV2 — robot sensor + interface

Firmware and host tooling for the assembled robot: Seeed XIAO ESP32S3 Plus on
the custom carrier, VL53L5CX ToF sensor on the sense board, DRV8410 dual
H-bridge with quadrature encoders. This is the live descendant of the
`marker_study` rig (2026-07-22 → 07-28): the wire protocol is unchanged
([PROTOCOL.md](PROTOCOL.md), still v1, plus the additive §6 motor commands)
and the host tools that produced the rig's captures run here unmodified.

## Wi-Fi fleet, OTA, and live waypoint GUI

The C++ firmware now supports Wi-Fi streaming and password-protected OTA.
The computer's fleet server handles **1–4 robots** with factory chip IDs,
per-robot hardware/calibration profiles, full sensor captures, encoder-based
waypoint guidance, and a native live GUI. Every Wi-Fi packet carries a robot
ID and connection session. The initial preset is **0.5 m forward** for the
selected robots, with command acknowledgments and onboard motor timeouts.

Start with the two-robot simulator:

```bash
uv venv --python 3.12 host/.venv-fleet
uv pip install --python host/.venv-fleet/bin/python -r host/requirements-fleet.txt
host/.venv-fleet/bin/python host/fleet_server.py --demo
```

See **[Wi-Fi fleet setup and two-robot test](docs/WIFI_FLEET.md)** for router
settings, initial USB installation, calibration, running on physical robots,
and OTA upload commands. [Fleet protocol](docs/FLEET_PROTOCOL.md) specifies the
new network framing; the existing USB format is unchanged. Example geometry
must be measured and marked calibrated before a physical robot can move.

## Layout

```
RRV2/
├── platformio.ini            rrv2, rrv2_ota, bringup, conntest, tofinit
├── src/main.cpp              VL53L5CX + COBS wire protocol + MOT/ENC motor commands
├── src/fleet_network.cpp     Wi-Fi streaming, command routing, ArduinoOTA
├── src/tof_multi.cpp         three VL53L5CX on one bus via the LPn decoder (include/tof_multi.h)
├── include/fleet_*.h         network config, packet format, command guards
├── src/bringup.cpp           motor ramp / encoder direction / I2C scan / ToF id probe
├── src/conntest.cpp          USB/serial/I2C/SPI connection test (env conntest)
├── src/tofinit.cpp           three-sensor bring-up bench sketch (env tofinit)
├── PROTOCOL.md               authoritative wire spec (v1 + §6 RRV2 extensions)
├── configs/trials/           trial YAMLs (schema below)
├── host/                     Python host tools (venv in host/.venv)
│   ├── link.py, protocol.py             serial link, COBS, frame pack/unpack
│   ├── fleet_server.py, fleet_gui.py    concurrent fleet server + native live GUI
│   ├── fleet_navigation.py             per-robot odometry + waypoint guidance
│   ├── fleet_protocol.py, fleet_sim.py  Wi-Fi framing + simulated TCP robots
│   ├── orient.py                        two-position orientation wizard (run after mounting)
│   ├── runner.py, quick_test.py         trial state machine; one-command tape/LED test
│   ├── quick_report.py, plot_grid.py, analyze.py     figures + metrics from a trial dir
│   ├── collect_round.py, collect_video_round.py      robot rounds: idle → motors → idle
│   ├── plot_depth3d.py, plot_video_html.py, plot_tof3d_html.py   timeline viewers
│   └── tests/                           offline suite + synthetic device (no hardware)
├── docs/                     reference docs inherited from the rig (see below)
└── data/                     captures + generated figures (git-ignored)
```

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

## Boards and pins

Every GPIO each robot uses is recorded in one file per board under
`include/boards/`, selected at build time:

| Robot | Module | Env | Pin map | ToF | IMU | Camera |
|---|---|---|---|---|---|---|
| 1 | XIAO ESP32S3 Plus, 16 MB | `rrv2`, `rrv2_ota` | `include/boards/plus.h` | 3 on I2C line 1 behind the LPn decoder (SEL GPIO9/10) | BNO085 on SPI PLUS 1 (13/12/11, CS 38, INT 39, RST 40) | none |
| 2, 3 | copies of robot 1 | `rrv2`, `rrv2_ota` | `include/boards/plus.h` | as robot 1 | as robot 1 | none |
| 4 "CAM" | XIAO ESP32S3 Sense, 8 MB + PSRAM | `rrv2_cam`, `rrv2_cam_ota` | `include/boards/cam.h` | 2 on I2C line 1 (8/7), A's LPn on GPIO9, B's tied high | not attached; must be I2C | OV3660, GPIO10-18/38-40/47/48 |

The fleet is four robots: robot 1 (`ccac39d9b4dc`, the verified build),
robots 2 (`68b639d9b4dc`) and 3 as exact copies of it, and robot 4 with the
camera (`70b48b0af6e8`). Chip IDs tell them apart;
every robot runs the same `include/robot_local.h` network settings. All GPIOs
on the Plus carrier are spoken for, so there is no battery-voltage telemetry:
a drained pack looks like a robot that never joins Wi-Fi (2026-09-19). Left
and right in the board files mean the chassis side, verified by driving one
wheel at a time; the carrier's AIN/RH silkscreen is the left wheel. Four
DRV8410 controller boards were tested and all drive identically. Motors need
about 80 % PWM to start moving; 40 % does not overcome stiction.

`include/board_config.h` picks the file from `-DRRV2_BOARD_PLUS` or
`-DRRV2_BOARD_CAM`; `include/robot_local.h` (git-ignored) can still override
any guarded pin for a single unit. The boot banner reports `board=` and
`tof_positions=`. Robot 2's motor and encoder pins match robot 1; both mappings were verified
by driving one wheel at a time.

### Known hardware faults

- **Robot 1 IMU reset line (2026-09-19).** The BNO085's RST pin does not reset
  the chip even though GPIO40 drives its pad to 0 V; the breakout's reset path
  is suspect since the PS0/PS1 jumper rework. **The IMU only starts from a cold
  power-up. After every OTA update or USB reconnect, switch the robot's battery
  off and on or the IMU stays offline** (HELLO without the IMU bit, log
  `imu: reset ok, INT after 0 ms` then `handshake stuck`). Details in
  `include/boards/plus.h`. Not being repaired for now.

## Three ToF sensors on one bus

The sense board carries three VL53L5CX on I2C line 1 (GPIO8/7) behind an
SN74LVC139 + LVC86 network that drives each sensor's LPn. Select bits are
GPIO9 (LSB) and GPIO10 (MSB); a physical ENABLE switch (active low) gates all
three. Every VL53L5CX boots at 0x29, so `src/tof_multi.cpp` brings them up one
at a time and moves A/B/C to 0x2A/0x2B/0x2C (7-bit) on every boot. Addresses
survive ESP32 resets and LPn toggles but not a sensor power cycle; a sensor
that has ranged keeps answering with LPn low, so warm sensors are stopped and
re-initialised first. `main.cpp` streams position A over USB and Wi-Fi and
retries the bring-up if the sensors appear after boot. Bench tools:
`pio run -e tofinit -t upload` (INIT/SCAN/WALK/SEL/PINS/LPNTEST/RAWID/STOPRAW
over a 115200 monitor) and `pio run -e conntest -t upload`.

Verified 2026-09-18 on robot `ccac39d9b4dc`: cold and warm boots, all three
ranging 8x8 @10 Hz, two OTA updates over the Opal bench router with the robot
on its own power. Every fault found during bring-up was a cold solder joint
(GPIO10 to the decoder, B's LPn plug); the boards and firmware were fine.
Three ranging sensors plus Wi-Fi exceed the XIAO's 3.3 V regulator; give the
sensors their own regulator before running the fleet firmware for real.

## Build and flash

```bash
pio run -t upload              # main firmware (env rrv2); PlatformIO fetches the SparkFun library
pio run -e bringup -t upload   # bare-metal bring-up console, then a serial monitor at 115200
```

## Host

```bash
cd host
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # once
.venv/bin/python quick_test.py both --synth --no-show    # offline rehearsal, no hardware
.venv/bin/python quick_test.py tape                      # real capture workflow
.venv/bin/python runner.py ../configs/trials/quick_tape.yaml
.venv/bin/python collect_video_round.py --pct 80 --ms 500   # robot round: idle → both motors → idle
```

Serial: 921600 (native CDC), frames are COBS-framed binary, commands are
plain ASCII lines — a serial monitor can type `PING`, `CFG`, `BANNER`,
`MOT B 60 500`, `ENC`, etc.

### Tests (offline, no hardware)

```bash
cd host && .venv/bin/python -m pytest -q tests
```

Tests cover COBS/link resync, every command's ACK/ERR against the synthetic
device (`tests/synth_device.py`, the executable spec of the firmware),
dihedral transforms, a full mini-trial through the runner, and the quick
tape/LED workflow end to end. `--synth` on `runner.py` and `quick_test.py`
rehearses a whole trial against that same synthetic device. The synthetic
device models the sharpener read-back quantization of the real silicon
(`SHARP 5` reads back as 4), which is why the quick plans expect 4.

## Verified on hardware (2026-07-30)

Flash → boot banner (`sensor_online=1`) → `PING`/`TAG` ACKs → 30/30 frames at
exactly 10 Hz with consecutive seq numbers, 64/64 valid zones, zero COBS
decode errors, via `host/link.py` + `host/protocol.py` unmodified. The same
evening `collect_video_round.py` captured three robot rounds with both motors
driven (`MOT B -80 80 500`) and two still rounds, all five with zero timeline
gaps (`data/robot_video_20260730_*`).

## Robot integration status / next steps

- **Motors + encoders are in `src/main.cpp`.** DRV8410 on D2–D5, quadrature
  encoders D0/D6/D1/D7 (read with **no internal pulls** — the carrier has
  50k/100k dividers). `MOT L|R|B <pct> <ms>` timed runs, `MOT STOP`, and `ENC`
  per PROTOCOL.md §6; `collect_round.py` / `collect_video_round.py` use them.
  Encoder counts also stream at 20 Hz in the Wi-Fi fleet STATE packets.
  The legacy USB ranging frame layout remains unchanged.
- BNO085 IMU on CN1 (SPI) not yet brought up.
- Second I2C line (GPIO41/42) and the SN74LVC139/86 multi-sensor select
  scheme not yet in use.
- No bridge yet from these captures to the SLAM estimator in
  `~/dev/tempTOFPrototype` (it reads a per-recording
  `imu.csv` / `odom.csv` / `tof.csv` / `ground_truth.csv` layout). That needs
  the IMU and in-frame encoder counts first.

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

- `marker_study_reference.md` — the original rig README, verbatim: command
  reference, CSV column dictionary, run order, tests, known deviations and
  sentinels, and the judgment calls behind the design.
- `quick_test_rig.md` and `QUICK_TEST.md` — the 20-minute feasibility plan
  the `quick_*.yaml` implement.
- `VALIDATION_2026-07-28.md` — validation record of the rig package.
- `marker_study.ino` — the Waveshare-board rig firmware that `src/main.cpp` was ported from, verbatim.

## Lineage

As of 2026-09-15 this folder is the only live copy of the rig code. The earlier
copies (`~/dev/marker_study`, `~/dev/newBoardTest`, and their zips) were
retired. The real captures they produced live in
`~/dev/robot-data/marker_study/` with their own `orientation.json`, and re-plot
with the tools here.
