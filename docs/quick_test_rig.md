> **Reference copy (2026-09-15).** README of the evolved quick-test rig (`~/dev/newBoardTest/marker_study`, 2026-07-28) from which RRV2's host tools were copied byte-for-byte. Its "Offline validation" section records the test suite being removed; RRV2 restored it under `host/tests/`. The real captures this rig produced live in `~/dev/robot-data/marker_study/`.

# marker_study — VL53L5CX tape/940 nm LED feasibility rig

This repository captures all per-zone outputs of a VL53L5CX while testing two
candidate localization markers:

- **3M Scotchlite 03456 retroreflective tape**, expected primarily in
  target-0 `signal_per_spad` with a ToF range;
- **a 940 nm IR emitter**, expected primarily in `ambient_per_spad`, with no
  independent range peak and possible local degradation of active ranging.

## Recommended path: the short feasibility test

The project is now configured for a **roughly 20-minute test**, rather than a
full sensor-characterization campaign. Read [QUICK_TEST.md](QUICK_TEST.md),
flash the firmware, then run:

```bash
cd host
python quick_test.py both --synth   # offline rehearsal
python quick_test.py both           # real tape + LED test
```

The real run produces one directory per marker under `data/`, containing raw
CSV/meta plus:

```text
quick_maps.png
quick_bearing.png
quick_strength.png
quick_range.png       # tape
quick_blinding.png    # LED
quick_metrics.csv
quick_summary.txt
```

Run only one marker with `python quick_test.py tape` or
`python quick_test.py led`.

## What changed for the quick test

- Stock SparkFun builds with **one target per zone now work**. Two targets are
  still supported, but are not needed to answer the feasibility question.
- Firmware defaults to **8x8, 10 Hz, 400 kHz I2C** for conservative bench
  reliability.
- The startup banner is emitted only after the initial ranging-start result is
  known.
- A failed `stopRanging()` aborts configuration instead of continuing in an
  uncertain sensor state.
- LEDC attach/write status is checked and reported as `led_pwm_ok`.
- The runner applies a deterministic configuration, refuses overwrite, checks
  every frame's tag/config/LED state, rejects surviving transition frames, and
  detects sequence gaps inside each capture.
- New paired-position plans live in `configs/trials/quick_tape.yaml` and
  `quick_led.yaml`.
- `host/quick_report.py` analyzes every pair explicitly rather than selecting
  only the first S2/S3 phases.

The original `tape_pilot.yaml`, `led_pilot.yaml`, `plot_grid.py`, and
`analyze.py` remain available for a longer follow-up, but the quick workflow is
the appropriate first hardware test.

## Hardware summary

### Sensor

| VL53L5CX breakout | ESP32-S3-Zero |
|---|---|
| 3V3 | 3V3 |
| GND | GND |
| SDA | GPIO8 |
| SCL | GPIO9 |

The Qwiic-style board is supplied from regulated 3.3 V and includes local
components/pull-ups; do not assume its 3V3 pin is a 5 V-tolerant regulator
input.

### LED

Fast direct-drive option for one generic emitter:

```text
GPIO13 -- 220 ohm -- LED anode
GND ---------------- LED cathode
```

The original low-side MOSFET circuit is also supported and is preferable for a
stronger 5 V / approximately 20 mA test. The code uses 20 kHz, 8-bit PWM and
starts with the output low. Use a **two-lead emitter**, not a 1738/1838/etc.
receiver part from the kit.

### Tape

Cut a 2 in x 2 in square of the supplied 3M tape, mount it flat, and add a
matte hinged cover so covered/exposed frames differ without moving the
fixture.

Full wiring and placement instructions are in [QUICK_TEST.md](QUICK_TEST.md).

## Firmware setup

1. Install Arduino-ESP32 2.x or 3.x and the SparkFun VL53L5CX library.
2. Select Waveshare ESP32-S3-Zero or ESP32S3 Dev Module.
3. Enable **USB CDC On Boot**.
4. Flash `firmware/marker_study/marker_study.ino`.
5. Close the Arduino Serial Monitor before running Python.

No `VL53L5CX_NB_TARGET_PER_ZONE` edit is required for the quick test. The host
accepts a banner value of 1 or 2 and leaves target-1 CSV cells blank when the
firmware reports 1.

## Host setup

```bash
cd host
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

`pyserial` is the required serial package. Do not install the unrelated PyPI
package named `serial`.

## Orientation

Raw zone indices are always stored. On the first real `quick_test.py` run, the
launcher automatically performs the two-position wizard before collecting
marker data. It asks for the tape square at scene top-right and top-left, using
the viewpoint **from behind the sensor, looking out along its optical axis**.
The saved transform is copied into each trial's `meta.json` and reused until
the sensor is remounted. Use `--reorient` to replace it, or
`--allow-uncalibrated` only for visibility-only captures.

## Data integrity

ESP32-to-host frames are COBS encoded and `0x00` delimited. Each ranging frame
contains its actual resolution, target count, LED state/duty, sharpener,
target order, mode, integration time, frequency, sequence number, timestamp,
tag, and all sensor arrays. CSVs preserve raw zone order.

The quick runner accepts a capture only when:

- all tags match the phase;
- the expected sensor/LED fields match;
- configuration is stable throughout the block;
- no `led_transition=1` frame remains after settling;
- sequence numbers are consecutive inside the block.

The authoritative byte layout and command grammar are in
[PROTOCOL.md](PROTOCOL.md).

## Manual tools

```bash
python runner.py ../configs/trials/quick_tape.yaml
python runner.py ../configs/trials/quick_led.yaml
python quick_report.py ../data/<trial_id> --no-show
python plot_grid.py ../data/<trial_id> --no-show
python analyze.py ../data/<trial_id>
```

The first three commands are the recommended quick path. `plot_grid.py` and
`analyze.py` are retained for the original four-layer study.

## Offline validation

The offline test suite (`host/tests/`) and the synthetic-device rehearsal
(`--synth`) were removed on 2026-07-28 after validation passed on this
machine; a backup of the removed files is at
`~/Downloads/marker_study_synth_backup_20260728.tar.gz`. The remaining
offline check is:

```bash
cd host
python -m compileall -q .
```

See [VALIDATION.md](VALIDATION.md) for the exact checks completed for this
package before the harness was removed.

## Project layout

```text
marker_study/
  QUICK_TEST.md
  README.md
  PROTOCOL.md
  firmware/marker_study/marker_study.ino
  configs/trials/
    quick_tape.yaml
    quick_led.yaml
    tape_pilot.yaml
    led_pilot.yaml
  host/
    quick_test.py
    quick_report.py
    runner.py
    link.py
    protocol.py
    orient.py
    plot_grid.py
    analyze.py
  data/
```
