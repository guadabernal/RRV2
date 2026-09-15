> **Reference copy (2026-09-15).** Verbatim README of the original `marker_study` rig (M1-M4, Waveshare ESP32-S3-Zero, Arduino IDE) as of 2026-07-23. Kept because it is the only full write-up of the command reference, CSV column dictionary, trial YAML schema, tests, and the judgment calls that RRV2 inherited unchanged. Board, pin, and LED differences for the robot are in the top-level `README.md`. Paths such as `firmware/marker_study/marker_study.ino` refer to the retired rig (that Waveshare-board sketch, 2026-07-28 version, is kept verbatim as `docs/marker_study.ino`); in RRV2 the firmware is `src/main.cpp` and the tests are `host/tests/`.

# marker_study — VL53L5CX fiducial-marker characterization rig

## 1. What this is

How do two candidate fiducial markers appear in the field of view of a
VL53L5CX 8x8 multizone time-of-flight sensor, for robotic localization?

1. **Retroreflective tape** (silver, glass-bead) — a passive target
2. **940 nm IR LED** — an active emitter

The core insight the whole rig is built around: **the two markers land in
different output channels of the same sensor frame.** Tape returns the
sensor's own VCSEL light, so it appears in `signal_per_spad` **with a valid
`distance_mm`** — bearing AND range. The LED emits photons uncorrelated with
the VCSEL pulse timing, so it produces no histogram peak; but the sensor
measures ambient with the emitter off every frame, so the LED appears in
`ambient_per_spad` — bearing only, no range — and partially blinds the active
measurement in its zones (`nb_spads_enabled` drops, `target_status` slides to
1/3). There is no mode to select: **one capture with the LED lit yields both
channels**, sampled a few hundred microseconds apart.

Everything else here exists to make the comparison trustworthy: raw-index
CSVs, an empirically calibrated orientation transform, a four-layer baseline
stack (S0–S3) whose successive differences each isolate one contribution, and
offline tests against a synthetic device so the pipeline is provably working
before hardware is attached.

Nothing at the repo root is touched; the robot code there is reference only.

**Status: M1–M4 complete.** Firmware, `orient.py`, `runner.py`,
`plot_grid.py`, `analyze.py`, and offline test suites all exist and pass
offline. Hardware bring-up is the next step (see §12 and "verified on
hardware only" in §10).

## 2. THE platform.h EDIT — first, and after every library update

The frame layout carries **2 targets per zone**, compiled into the
**installed SparkFun library**, not this sketch. On macOS:

```
~/Documents/Arduino/libraries/SparkFun_VL53L5CX_Arduino_Library/src/platform.h
```

Change (library default is `1U`):

```c
#define 	VL53L5CX_NB_TARGET_PER_ZONE		2U
```

and uncomment (static scene; motion data is wasted bytes):

```c
#define VL53L5CX_DISABLE_MOTION_INDICATOR
```

**A library update silently reverts this file.** Three tripwires:

1. The sketch **refuses to compile** (`#error`) if the value isn't 2 — a
   reverted `platform.h` is caught at build time, not after a wasted session.
2. The boot banner prints `nb_target_per_zone=` as actually compiled (catches
   a stale binary); `link.py` prints a screaming warning and **`runner.py`
   refuses to start a trial** if it isn't 2 (`--force` overrides).
3. `PROTOCOL.md` §2 makes the host-side check mandatory.

Data captured with the value at 1 is missing the second return per zone
**forever**; the session must be re-run.

## 3. Hardware & wiring

Board: **Waveshare ESP32-S3-Zero** (ESP32-S3FH4R2, native USB CDC, no UART
bridge). GPIO21 is the onboard WS2812 — leave it alone.

### VL53L5CX breakout (SparkFun Qwiic-style: onboard 3.3 V regulation + pull-ups)

| breakout | ESP32-S3-Zero |
|---|---|
| 3V3 | 3V3 |
| GND | GND |
| SDA | GPIO8 |
| SCL | GPIO9 |
| INT | *not wired* — firmware polls `isDataReady()` |

I2C runs at **1 MHz** (`Wire.setClock(1000000)`): a 2-target 8x8 frame is
~1.9 kB of I2C per frame; at 400 kHz that read eats half the 66 ms frame
period. **Keep the cable short** (a few cm of Qwiic cable). If init fails at
1 MHz the firmware retries at 400 kHz and says so (§12).

### 940 nm IR LED driver (low-side N-MOSFET)

```
GPIO13 ──100Ω──┤ gate           5V (VBUS pin) ── 180Ω ── LED anode
               │  N-MOSFET                              LED cathode ── drain
gate ──10kΩ── GND               source ── GND
```

- (5 V − ~1.3 V Vf) / 180 Ω ≈ **20 mA** continuous — the resistor sets peak
  current; LEDC PWM duty (~20 kHz, 8-bit) is the safe average-power knob.
- Use a logic-level MOSFET (fully on at 3.3 V gate: AO3400-class; 2N7002 is
  fine at 20 mA).
- Firmware drives GPIO13 **LOW before anything else in `setup()`**, then
  attaches LEDC at duty 0 — the LED cannot glitch on at boot (the 10 kΩ
  pulldown covers the reset window before code runs).
- GPIO13 is on the S3-Zero's main 2x9 header. Alternative: GPIO14
  (castellated pads) — change `LED_GATE_PIN`, re-flash; the banner prints
  `led_gpio=` so logs stay self-describing.

## 4. Setup

### Firmware (Arduino IDE, flashing from the MacBook)

1. **Arduino-ESP32 core 2.x or 3.x.** The sketch handles the LEDC API change
   (`ledcSetup`/`ledcAttachPin` → `ledcAttach`) via
   `ESP_ARDUINO_VERSION_MAJOR`. Core 1.x is not supported.
2. Board: **Waveshare ESP32-S3-Zero** (or *ESP32S3 Dev Module*).
3. **Tools → USB CDC On Boot: Enabled** — mandatory; there is no UART bridge.
4. Install the **SparkFun VL53L5CX Arduino Library**, make the §2 edit.
5. Open `firmware/marker_study/marker_study.ino`, compile, flash. First-ever
   flash may need BOOT (GPIO0) held while plugging in.
6. Expect a **~1–3 s pause inside sensor init** — `begin()` uploads an ~84 kB
   firmware blob over I2C every boot. The log frames narrate it; not a hang.

### Host (Python 3.10+, macOS)

```bash
cd marker_study/host
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

The serial package is **pyserial** (imported as `serial`). Never
`pip install serial` — an unrelated package that shadows the import.

## 5. Command reference

Host→ESP32: ASCII lines, `\n`-terminated, ≤96 chars, case-insensitive verb
(TAG's argument keeps its case). Every command returns exactly one ACK frame:
`ACK <VERB> [detail]` or `ERR <reason>`. Wire format details: `PROTOCOL.md`.

| command | ACK | errors / notes |
|---|---|---|
| `PING` | `ACK PONG` | link check |
| `BANNER` | `ACK BANNER` | re-emits the banner (cached values) first |
| `CFG` | `ACK CFG res=.. freq=.. mode=.. sharp=.. order=.. integ=.. tag=.. led=.. duty=.. blink=.. stream=.. nbtgt=.. i2c_hz=.. cmd_seq=..` | one line, read-back values |
| `TAG <string>` | `ACK TAG <string>` | `ERR` if >32 bytes; **ASCII only** (command lines are ASCII — the runner validates this at YAML load); case + inner spaces preserved |
| `TAG` | `ACK TAG (cleared)` | |
| `LED ON` | `ACK LED ON` | drives the **remembered** duty (default 255) |
| `LED OFF` | `ACK LED OFF` | drives 0, keeps the remembered duty |
| `LED DUTY <0-255>` | `ACK LED DUTY <n>` | re-applies immediately if driven; `ERR` out of range |
| `LED BLINK <0\|1>` | `ACK LED BLINK <n>` | toggle per emitted frame; see §11 marking rule |
| `SHARP <0-99>` | `ACK SHARP <n>` | config dance; ACK echoes silicon read-back |
| `ORDER CLOSEST\|STRONGEST` | `ACK ORDER <x>` | config dance |
| `MODE CONT\|AUTO` | `ACK MODE <x>[ integ=<n> (clamped)]` | config dance; entering AUTO re-clamps a stale integration time |
| `INTEG <ms>` | `ACK INTEG <n>` | `ERR` in CONT mode; `ERR` outside 2..ceiling, message names the ceiling (≈16 ms at 8x8/15 Hz); >255 ms rejected (header is uint8) |
| `FREQ <hz>` | `ACK FREQ <n>[ integ=<i> (clamped)]` | 1–15 at 8x8, 1–60 at 4x4; `ERR` names the ceiling; in AUTO, re-clamps integration to the new ceiling |
| `RES <16\|64>` | `ACK RES <n> freq=<f>[ (clamped from <old>)][ integ=<i> (clamped)]` | clamps frequency (and, in AUTO, integration) to the new ceilings and says so |
| `START` / `STOP` | `ACK START\|STOP` | frame streaming; sensor keeps ranging |
| anything else | `ERR unknown command: <verb>` | overlong line → exactly one `ERR`, rest discarded |

Config-touching commands run the **dance**: `stopRanging` → apply → read back
→ `startRanging` → ACK with read-back values. On failure ranging is restarted
anyway and the reply is `ERR`; if the restart itself fails the sensor is
marked offline (visible via `BANNER`, `sensor_online=0`). `cmd_seq` in the
banner counts accepted commands, so a lost ACK can be diagnosed after the fact.

## 6. CSV column dictionary

One file per trial: `data/<trial_id>/frames.csv`, one row per frame, flushed
per row. **855 columns.** Sidecar `meta.json` holds the banner, resolved
trial YAML, orientation, git commit, host info, timestamps, drift verdict,
and per-phase summaries.

### Metadata columns (23, in order)

| column | type | source | meaning |
|---|---|---|---|
| `trial_id` | str | runner | `<yaml stem>_<YYYYmmdd_HHMMSS>` unless `--trial-id` |
| `phase_name` | str | runner | expanded phase, e.g. `s3_sweep[sh0-st]`; `drift_pre`/`drift_post` for brackets |
| `phase_index` | int | runner | index in the expanded phase list (−1 pre-bracket, 9999 post-bracket) |
| `scene_state` | str | YAML | `S0..S3`, or `DRIFT` for bracket rows |
| `marker_type` | str | YAML | `tape` / `led` / `none` |
| `drift_flag` | 0/1 | runner | 1 on **every** row if the pre/post brackets disagreed (post-pass) |
| `led_state` | 0/1 | frame header | actual drive during this frame |
| `led_duty` | 0–255 | frame header | commanded duty (remembered across `LED OFF`) |
| `led_transition` | 0/1 | frame header | conservative straddle mark — **filter these rows in any differencing** |
| `distance_m` | float | YAML (phase override) | ground-truth marker distance |
| `bearing` | float deg | YAML | ground-truth marker bearing (+right, viewpoint §8) |
| `yaw_deg` | float deg | YAML | marker surface yaw vs boresight |
| `lighting` | str | YAML | free-text room lighting |
| `sharpener` | 0–99 | frame header | silicon truth, not runner intent |
| `target_order` | 0/1 | frame header | 0=closest 1=strongest |
| `ranging_mode` | 0/1 | frame header | 0=continuous 1=autonomous |
| `integration_ms` | int | frame header | meaningful in autonomous mode only |
| `ranging_freq` | Hz | frame header | |
| `seq` | uint32 | frame header | per-boot count of **emitted** frames; config dances pause emission but never skip `seq`, so a gap always means lost frames (torn USB writes — check `serial_short_writes`) |
| `esp_ms` | uint32 | frame header | `millis()` at frame read |
| `host_ts` | float | link.py | UNIX epoch seconds at host receive |
| `silicon_temp` | int | frame header | **always −128** (sentinel, §11) |
| `tag` | str | frame header | in-band tag current at capture |

### Zone columns (raw indices, zone = row*8 + col, NO orientation applied)

| pattern | count | type | unit / meaning |
|---|---|---|---|
| `z{i}_amb` | 64 | uint32 | `ambient_per_spad`, kcps/SPAD — the LED channel |
| `z{i}_spads` | 64 | uint32 | `nb_spads_enabled` |
| `z{i}_ntgt` | 64 | uint8 | targets detected (0..2) |
| `z{i}_t{j}_sig` | 128 | uint32 | `signal_per_spad`, kcps/SPAD — the tape channel |
| `z{i}_t{j}_sigma` | 128 | uint16 | range sigma, mm |
| `z{i}_t{j}_dist` | 128 | int16 | distance, mm — **only meaningful where status is 5 (or 9)** |
| `z{i}_t{j}_status` | 128 | uint8 | ST UM2884: 5 = valid, 9 = 50%-confidence valid, else invalid |
| `z{i}_t{j}_refl` | 128 | uint8 | reflectance %, clips at 255 |

i = 0..63 (zone-major), j = 0..1 (target). In a 4x4 capture zones 16–63 are
empty cells. Nothing is downcast: tape signal can exceed 65535 and stays u32
end to end.

## 7. Trial YAML schema

`configs/trials/*.yaml` — `tape_pilot.yaml` and `led_pilot.yaml` are fully
commented working examples implementing the S0–S3 stack.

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
CSV and write the sidecar; LED + blink + tag are cleared at teardown.

## 8. Run order — a real session

All scene directions here and in every tool mean: **from behind the sensor,
looking out along its optical axis.**

1. §2 `platform.h` edit → flash firmware (§4). **Close the Serial Monitor.**
2. `cd host && source .venv/bin/activate`
3. Offline sanity (no hardware needed, §9): `python protocol.py`
4. **Orientation calibration** — `python orient.py` — banner prints (check
   `nb_target_per_zone=2`), then the two-position wizard: baseline, object at
   scene TOP-RIGHT, object at scene TOP-LEFT. It prints the landing table for
   all 8 dihedral transforms, names the unique match, and saves
   `configs/orientation.json` on confirm. One position is *not* enough — two
   transforms match any single corner. `--view` re-plots anytime.
5. **Tape pilot** — `python runner.py ../configs/trials/tape_pilot.yaml`
   (~7 min: S0 → S1 → S2 → S3 → 6-variant sweep → second distance; watch the
   per-phase change lines — redo a phase on the spot if one says NO CHANGE).
6. **LED pilot** — `python runner.py ../configs/trials/led_pilot.yaml`.
7. **Plots** — `python plot_grid.py ../data/<trial_id>` → `grid.png` (scene
   rows × 4 channels) + `diff_grid.png` (S1−S0, S2−S1, S3−S2, diverging).
   The applied transform is printed in the figure title — if it says
   `identity` and you calibrated something else, the orientation file is
   stale.
8. **Metrics** — `python analyze.py ../data/<trial_id>` → table +
   `metrics.csv`, including the **ambient-leak check** on the tape trial.

## 9. Tests — all offline, no hardware

From `host/` (each also runs under pytest):

| command | covers | expected tail |
|---|---|---|
| `python protocol.py` | COBS vectors incl. 254-block edges, fuzz, 8x8+4x4 frame round-trips | `protocol.py self-test: OK ...` |
| `python tests/test_transforms.py` | dihedral group properties; 1-position ambiguity == 2; 2-position uniqueness | `test_transforms: OK ...` |
| `python tests/test_link_offline.py` | COBS resync past garbage/torn frames, banner parse, ACK routing | `test_link_offline: OK ...` |
| `python tests/test_commands_offline.py` | every verb's ACK/ERR, read-back into headers, LED duty memory, transition marking, blink, overlong-line rule | `test_commands_offline: OK ...` |
| `python tests/test_runner_offline.py` | full mini-trial: 855-col CSV, sidecar, sweeps, drift flagging, plots + metrics consumption, leak-detector FAIL path | `test_runner_offline: OK ...` |

Beyond the suites, the **entire pilot can be rehearsed without hardware** —
prompts, countdowns, change summaries, CSV, sidecar, plots and metrics:

```bash
python runner.py ../configs/trials/tape_pilot.yaml --synth
python plot_grid.py ../data/<trial_id> --no-show && python analyze.py ../data/<trial_id>
```

(A demo tape/LED marker appears on `s3`-tagged phases; pyserial is not
required for the `--synth` path.)

`tests/synth_device.py` is the **executable spec** of the firmware: same
command semantics, same ACK strings, tag-switchable scenes, LED-coupled
ambient. Host-side logic is therefore fully exercised offline; the firmware
C++ itself is reviewed against the same spec but **verified on hardware
only** (§10).

## 10. Implemented vs. deliberately not

**Implemented:** everything in PROTOCOL.md v1; two-position orientation
wizard; five phase types incl. config sweeps; drift bracketing; 855-column
live CSV + sidecar; scene + difference grids; metrics incl. ambient-leak
check; synthetic device + five offline suites.

**Deliberately not implemented:**
- **Live view** — replaced by the post-phase change summary, by design.
- **WiFi** — `USE_WIFI 0` stub only, serial-only by design.
- **INT pin** — polling `isDataReady()`; can be added later without protocol change.
- **Real silicon temperature** — see §11.
- **4x4 analysis** — the wire format, CSV, and firmware support `RES 16`,
  but `plot_grid.py`/`analyze.py` assume 8x8 captures (4x4 rows appear as
  mostly-empty zone columns).
- **Blink-mode capture and analysis** — under the conservative marking rule
  (§11) every post-flip frame carries `led_transition=1` and nothing
  downstream consumes it, so the pilot YAML deliberately captures no blink
  phase. Add a `set_config` phase with `LED BLINK 1` once the paired-frame
  analysis is designed — decide that after seeing real LED strength.

**Verified on hardware only** (offline tests cannot reach these): the real
config dance against silicon (setter failures, restart-fail → offline path);
LEDC output on GPIO13 on both core 2.x and 3.x; 1 MHz I2C stability and the
400 kHz fallback; one-frame-per-sensor-frame pacing at 15 Hz; USB short-write
counting under host stalls; boot banner on a real reset and the BANNER nudge
path; whether the conservative `led_transition` envelope truly covers the
sensor's pipelining; real INTEG/FREQ acceptance ranges.

## 11. Known deviations & sentinels

- **`silicon_temp` is always −128.** The SparkFun library's bundled ST ULD
  predates the `silicon_temp_degc` results field (verified against the
  library source). Kept in the layout for stability; the fix would be moving
  to ST's current ULD, not guessing. (PROTOCOL.md §5.)
- **`led_transition` is a conservative approximation, not a guarantee.** The
  sensor pipelines; the firmware marks the first frame after any LED level
  change because it *may* have integrated across it. Under `LED BLINK 1`
  every post-flip frame is marked, so strict discard-marked analyses cannot
  use blink data; blink analysis must use the per-frame `led_state` and
  accept a few percent contamination. (PROTOCOL.md §5.)
- **`INTEG` > 255 ms is rejected** even though the library allows up to
  1000 ms — the wire-v1 header field is uint8. Irrelevant in practice (the
  15 Hz ceiling is ~16 ms).
- **Config columns are silicon truth**: what the sensor read back, not what
  was commanded. A rejected setting is visible as an unchanged column.
- **Drift is flagged, never enforced**: `drift_flag=1` rows stay in the CSV;
  filtering is the analyst's decision.

## 12. Troubleshooting

| symptom | cause | fix |
|---|---|---|
| build fails with `#error VL53L5CX_NB_TARGET_PER_ZONE != 2` | library `platform.h` reverted (fresh install or update) | redo the §2 edit |
| banner shows `nb_target_per_zone=1` | stale binary flashed before the edit | rebuild + re-flash; the runner refuses to start trials in this state |
| `init: VL53L5CX NOT FOUND` / fallback to 400 kHz | wiring, power, or cable too long for 1 MHz | check 3V3/GND/SDA8/SCL9, shorten cable; `i2c_hz` in the banner shows what's actually in use |
| `port is busy — close the Arduino IDE Serial Monitor` | something else holds the port | close it; only one process can own the port |
| script hangs opening the port | used `/dev/tty.usbmodem*` | always `/dev/cu.*`; `link.py` refuses `tty.` explicitly |
| `ModuleNotFoundError: serial` or weird serial API errors | the bogus PyPI `serial` package is installed | `pip uninstall serial pyserial && pip install pyserial` |
| nonzero `serial_short_writes` in banner | host stopped draining USB mid-run; torn frames were dropped | check the host script didn't stall; frames with `seq` gaps are the casualties |
| no banner within 15 s | wrong firmware, board didn't enumerate, or USB CDC On Boot disabled | re-flash with CDC enabled; try BOOT-button entry |
| frames stop after a config command | the dance's restart failed; firmware marked sensor offline | send `BANNER`, check `sensor_online=0` + logs; power-cycle |
| every zone masked gray in plots | scene beyond range or grazing floor (status ≠ 5) | expected behavior — that's the mask doing its job |
| wizard reports AMBIGUOUS or NO match | weak peaks or object not clearly in the named corner | re-run with the object nearer / decisively in each corner |

## 13. Where judgment calls were made (flagged guesses)

- **Detection thresholds** — `analyze.py` uses `max(8*MAD, floor)` **on the
  centered delta** (the grid-wide median is removed first, so the LED's
  diffuse room bounce can't turn all 64 zones into "marker"; the removed
  offset is reported as `channel_offset`). Floors: 250 kcps (signal) / 8 kcps
  (ambient); the YAML assert/drift floors (80/10) are sized to expectations,
  **not** measured hardware noise. Tune all of them against the first real
  S0 capture. The threshold **fails open, not closed**: `analyze.py` always
  reports `top_zones_by_delta` (top 8 zones with raw values) even when
  nothing clears the floor, and `--threshold <kcps>` overrides the floor —
  so a too-high setting is a number you read off and adjust at the bench,
  never a dead end.
- **Contamination metric** — defined as core-adjacent (8-connected) zones
  pushed above the detection threshold. An invented, documented definition;
  refine when real blooming data exists.
- **LED contrast formula** — median marker Δambient / median |background
  Δambient| (background spread can be ~0, so it's a robust-ish ratio, not a
  textbook quantity).
- **Bearing geometry** — 45° FoV / 8 = 5.625°/cell, uniform-angle
  approximation (ignores tan() nonlinearity; ≲0.6° error at the frame edge).
- **Blink contamination magnitude** — "a few percent" assumes readout latency
  of a few ms against the 66 ms period; not measured.
- **Sweep restore failures abort the trial** (LinkError path) rather than
  continuing with unknown config — chosen as the safer default.
- **Synthetic device realism** — noise levels, LED blinding factors (spads
  ×0.3, status→3), and scene presets are plausible inventions for pipeline
  testing, not sensor models. Don't tune analysis constants against them.
- **arduino-esp32 core 2.x LEDC path** — compile-guarded and reviewed, but
  only the 3.x path can be said to be current; both are hardware-untested here.

## Layout

```
marker_study/
  README.md              this file
  PROTOCOL.md            authoritative wire-format spec (v1)
  firmware/marker_study/marker_study.ino
  host/
    requirements.txt
    protocol.py          frame pack/unpack — mirrors PROTOCOL.md exactly
    link.py              port discovery, COBS decode, dispatch, command+ACK
    orient.py            two-position orientation wizard — run first
    runner.py            trial state machine + live CSV + sidecar
    plot_grid.py         scene grid + difference grid (CSV-only)
    analyze.py           metrics incl. ambient-leak check (CSV-only)
    tests/
      serial_stub.py     pyserial stand-in so tests run anywhere
      synth_device.py    executable spec of the firmware + scene model
      test_transforms.py test_link_offline.py test_commands_offline.py
      test_runner_offline.py
      fixtures/mini_trial.yaml
  configs/
    trials/tape_pilot.yaml led_pilot.yaml
    orientation.json     written by orient.py --save
  data/                  gitignored; trial dirs land here
```
