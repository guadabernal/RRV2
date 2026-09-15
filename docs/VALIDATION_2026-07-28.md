> **Historical (2026-09-15).** Validation record of the quick-test rig package as of 2026-07-28. RRV2's own verification is in the top-level `README.md`.

# Validation status

This package was prepared for a short feasibility test, not for a full
characterization campaign.

## Completed offline

- `python -m pytest -q`: **28 host tests passed**.
- `python -m compileall -q host`: all host modules parsed successfully.
- `python quick_test.py both --synth --synth-targets 1 --no-show`: completed the
  complete tape and LED workflows using the stock-library-like one-target frame
  format; all CSV, metadata, metrics, summaries, and PNG figures were produced.
- Protocol packing/decoding and one-/two-target frame paths are covered by the
  test suite.
- The firmware COBS encoder was separately exercised with randomized and
  adversarial payloads in a native C++ sanitizer harness.
- The sketch source was syntax-checked against lightweight Arduino/SparkFun
  stubs for Arduino-ESP32 core 2.x and 3.x API branches and for one and two
  targets per zone.

## Not completed in this environment

- A full Arduino build against the exact Arduino-ESP32 core and SparkFun
  VL53L5CX library installed on the user's computer.
- Upload to the Waveshare ESP32-S3-Zero.
- Physical validation of GPIO13 PWM/current, I2C waveforms, sensor startup,
  USB pacing, or optical marker response.

Treat the first real run as a hardware smoke test. The runner will stop rather
than quietly accept a sensor-offline banner, failed LEDC setup, wrong frame
configuration, transition-contaminated frames, or a sequence gap inside a
capture.

## Addendum — 2026-07-28, on this machine

- All 28 host tests passed here after a pandas 3.x compatibility fix
  (`.to_numpy(dtype=float, copy=True)` in `quick_report.py` and
  `plot_grid.py`; pandas 3 copy-on-write returns read-only views).
- The full synthetic rehearsal (`quick_test.py both --synth`) completed for
  both marker plans.
- The firmware compiled successfully against the locally installed
  Arduino-ESP32 core 3.3.7 and SparkFun VL53L5CX library for
  `esp32:esp32:waveshare_esp32_s3_zero` — this closes the "full Arduino
  build" gap listed above. Stock one-target-per-zone library, USB CDC On
  Boot enabled by default on that board.
- The offline test suite (`host/tests/`), synthetic device, its generated
  `data/quick_*` outputs, and the `--synth` flags were then removed to slim
  the codebase. Backup of everything removed:
  `~/Downloads/marker_study_synth_backup_20260728.tar.gz`.
