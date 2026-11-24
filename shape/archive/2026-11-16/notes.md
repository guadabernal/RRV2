# Shape: data notes, 2026-11-16 (archived 2026-11-23)

The bench tests before the moving trials: ToF recordings from the Test tab of 68b6 standing still while an
Arduino blinked IR LEDs through a schedule of tests. `tof/` holds the recordings, one row per zone and target of
every frame, ambient included; `figures/` the figures drawn from them, and in `raw_runs/` each recording's zones.
Draw one with `python shape/analysis/tof.py shape/archive/2026-11-16/tof/<run>.csv --out <folder>`, or
`shape/analysis/led.py` for the LED tests.

Names give the local date and time a recording started, as month_day_HHMM. A second recording in the same
minute gets `_2`.

## ToF recordings

`11_16_1739_3`, `11_16_1744`, `11_16_1749` and `11_16_1842_2`: 68b6, a marker test from the Test tab's ToF
recording, ambient included. Three recordings of a few frames each were deleted.

`11_16_1749` and `11_16_1842_2` hold one full pass of the LED tests; `shape/analysis/led.py` draws their
`_ambient`, `_frame`, `_leds` and `_tests` figures. The LED schedule does not fit `11_16_1744` (the tests were
already running when it started) or `11_16_1739_3` (2.7 s, no LED), so those have none.
