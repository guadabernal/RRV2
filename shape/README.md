# Shape detection

Robots move around a space (possibly the maze) and work out where the IR emitters are, from the ambient IR
each ToF zone reads. Every ToF packet carries each zone's ambient (kcps/SPAD) along with its range, so this
needs nothing from the firmware or link that exploring does not.

- Bench tests: **Start ToF recording** on the website's Test tab writes `data/tof/<run>.csv`; draw it
  with `python shape/analysis/tof.py`.
  `python shape/analysis/led.py` draws the LED bench tests of 2026-11-16 as paper figures (IEEE column widths).
- Moving trials: Explore with **record to** shape keeps every ToF frame with the encoders, IMU, commands and the
  mission's decisions in `data/runs/`; **freeze for IR** stands a robot still while an emitter pulses (below).
- The angle test (stand trials, for bearings at 5 cm and 10 cm): below.
- `data/notes.md` says what each recording and run was. Figures go in `figures/`.

## Emitters for moving trials

An Uno, not on the PC, with five IR LEDs on pins 2 to 6, each through 220 ohm to GND, every LED sending its own
15-bit frame (sync `111`, `0`, a 10-bit even-parity payload, `0`), 500 ms a bit: 7.5 s a frame, all five in step.
- `transmitter/continuous_codes/continuous_codes.ino`: the frames over and over. (Its header says 400 ms bits and
  6.0 s frames; the code sends 500 ms bits, 7.5 s frames, and 11_23_1843's pulses repeat every 7.5 s.)
- `transmitter/burst_codes/burst_codes.ino`: four frames (30 s), then all dark for 60 s: a 90 s cycle from power-up.

The payloads are chosen at start-up (at least 4 bits apart, no `111`) and printed over serial at 115200 baud, the
same in both:

| LED | pin | payload | frame |
| --- | --- | --- | --- |
| 0 | 2 | 0000000011 | 111000000000110 |
| 1 | 3 | 0000001100 | 111000000011000 |
| 2 | 4 | 0000110000 | 111000001100000 |
| 3 | 5 | 0001010101 | 111000010101010 |
| 4 | 6 | 0001011010 | 111000010110100 |

Nothing logs when it runs: the bursts are found afterwards from the capture (a robot sees pulses only inside
them, so a fit of the 90 s cycle to the pulses a run saw places them). Freeze for IR needs only the rising edges
(`rrv2/sensing/ir.py` `PulseDetector`); which LED a robot saw is read afterwards from the capture (`read_frames`,
there too).

`python shape/analysis/freezes.py shape/data/runs/<run>.jsonl` goes through a moving run's freezes. A robot
frozen for IR stands still with an emitter in view, so each freeze is a stand trial without the stand: it gives
the emitter's footprint on each sensor that saw it, its bearing from the zone geometry (or by a stand
calibration, with `--calibration`), which LED it was, and the zones that showed its pulses a ToF frame late. It
writes `figures/<run>_freezes.csv`. Where the emitter really was is not in a capture, so these bearings are
checked against nothing: that is what the stand trials are for.

## The angle test: bearings at 5 cm and 10 cm

A stand holds the robot still and one emitter at a measured place, 5 cm or 10 cm from a sensor. The trials
give the bearing to an emitter from its footprint on the sensor, checked against the stand, at the two
distances; `analysis/bearings.py` fits a calibration for each.

The emitter is one LED of the Uno above running `continuous_codes` (with `burst_codes` a trial can fall in the
60 s the LEDs are dark), the other LEDs out of every sensor's view.

1. `python web/server.py`, power the robot, open the website's **Shape** tab.
2. For each placement, pick the robot, the sensor and the distance, and say where the stand holds the emitter
   in the sensor's frame: azimuth positive to the robot's left, elevation positive up. Mark it for training or
   validation. **Start trial**, let the emitter pulse for ten seconds or so (a frame is 7.5 s), **End trial**,
   move the stand. Each trial is a capture of its own in `data/runs/`. While one is open the page shows each
   sensor's peak over its dark level and the zones lit, and below, how many placements each sensor has so far.
3. `python shape/analysis/stand.py shape/data/runs/<the test's captures>` (a pattern such as `11_24_*.jsonl`
   will do: captures with no trial in them are passed over) reports each trial (whether the robot stayed
   still, the footprint, and its bearing from the zone geometry alone) and fits the stand calibration per
   robot, sensor and distance, giving each placement's bearing from a fit that left it out. It writes
   `figures/stand/<first capture>/`: `trials.csv`, `bearings.csv`, `bearings.png`, `calibration.json`. Gzip the
   captures when done and say what the trials were in `data/notes.md`.

- One emitter only, and at least three training placements per robot, sensor and distance,
  spread across the view; four or more, so that each can be left out of a fit of the others. More marked
  validation. A sensor sees 22.5 degrees to each side.
- The angles are in the sensor's frame, not the robot's: at 5 cm an emitter straight ahead of sensor B is far
  off to the side for A and C, which sit 20.5 mm either side of it and look 25 degrees outwards.
- Up close an emitter lights the whole sensor a little, as well as a few zones a lot: on `11_16_1749` (in
  `archive/2026-11-16/`), at 21 cm, every zone rose more than 50 kcps/SPAD while the peak was 80,000 to
  97,000. The footprint's bearing comes from the brightest zones, so this does no harm, unless the peak stops
  rising as the LED comes nearer: then dim the LED.
- `led.py` counts azimuth positive to the right in its bracket's frame; the trials use the sensor's frame,
  positive left.

What the stand was also meant to test, and the runs of 2026-11-23 settled instead (`data/notes.md`): which LED
a zone sees, how big a rise is an emitter, and how well a pulse is timed (a zone can show it a ToF frame late).
