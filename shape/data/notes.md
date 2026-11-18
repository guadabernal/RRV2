# Shape: data notes

- `tof/`: ToF recordings from the Test tab, one row per zone and target of every frame, ambient included.
  Draw one with `python shape/analysis/tof.py shape/data/tof/<run>.csv`, or load it in the website's
  ToF LED viewer (`/tof_led.html`).
- `runs/`: captures from `python web/server.py --record shape`, gzipped: every ToF frame, ambient included,
  with the encoders and IMU.

Names give the local date and time a recording started, as month_day_HHMM. A second recording in the same
minute gets `_2`. Figures are in `shape/figures/`.

## ToF recordings

`11_16_1739_3`, `11_16_1744`, `11_16_1749` and `11_16_1842_2`: 68b6, a marker test from the Test tab's ToF
recording, ambient included. Three recordings of a few frames each were deleted.
