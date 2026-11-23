# Shape detection

Robots move around a space (possibly the maze) and work out where the IR emitters are, from the ambient IR
each ToF zone reads. Every ToF packet carries each zone's ambient (kcps/SPAD) along with its range, so this
needs nothing from the firmware or link that exploring does not.

- Bench tests: **Start ToF recording** on the website's Test tab writes `data/tof/<run>.csv`; open it in the
  ToF LED viewer (the website's `/tof_led.html`) or draw it with `python shape/analysis/tof.py`.
  `python shape/analysis/led.py` draws what the viewer shows as paper figures (IEEE column widths).
- Moving trials: `python web/server.py --record shape` keeps every ToF frame with the encoders and IMU in
  `data/runs/`.
- Routes: `routes/<name>.json` are set courses for the Explore tab's **run** menu (format in
  `rrv2/explore/route.py`). Each robot drives straight legs through its waypoints, the same every run;
  the capture records each waypoint reached and how far off the leg the robot was there.
- Stand trials: below.
- `data/notes.md` says what each recording and run was. Figures go in `figures/`.

## Stand trials

Each emitter pulses its ID: on for about one slot every P slots, P being the ID (`rrv2/sensing/ir.py` decodes
it from each zone's ambient). A stand holds the robot still and one emitter at a measured place, and each trial
marks a stretch of a shape capture with where that was.

The emitter is an Arduino Uno on the PC's USB with `transmitter/transmitter.ino` uploaded, its IR LED on pin 9
(high is on). The same sketch serves both tests: `transmitter/log.py` tells it each trial's period and slot.

1. `python web/server.py --record shape`, power the robot, open the website's **Shape** tab.
2. `python shape/transmitter/log.py` (add the Uno's port, COM5 say, if it does not find it).
3. For each placement, fill in the robot and sensor, the emitter's period P and the slot length, and where the
   stand holds the emitter in the sensor's frame: azimuth positive to the robot's left, elevation positive up,
   distance from the sensor to the LED, and how far the angles may be off (one standard deviation). Mark it
   training or validation. **Start trial**: the logger keeps the emitter dark 1.5 s, so the decoder starts from
   dark frames, then pulses the trial's P and slot. **End trial** once the page shows the ID confirmed, which
   takes up to about 4·P·s from the emitter starting (P2 at 300 ms, 2.4 s; P21, 25 s); the logger stops the
   emitter. Then move the stand.
   - A plain square wave at f Hz is P2 with slots of 1/(2f) s: the old LED sketch's 1 Hz is P2 at 500 ms.
   - **broad** means the emitter's light covers most of the sensor, as its glow does up close: move it back or
     raise **min rise**. The capture keeps every frame, so `stand.py --min-rise` decodes the trials again
     later. On `11_16_1749`'s four 1 Hz tests (sensor B), a min rise of 2000 kcps/SPAD confirmed P2 in all four
     within 3.9 s and nothing in the other tests; the default 50 confirmed two.
4. `python shape/analysis/stand.py shape/data/runs/<run>.jsonl` reports each trial (the IDs decoded afresh, how
   soon, whether the robot stayed still, the footprint and its bearing from the zone geometry alone) and fits
   the stand calibration (`analysis/bearings.py`) per robot and sensor, giving each placement's bearing from a fit
   that left it out. It writes `figures/stand/<run>/`: `trials.csv`, `bearings.csv`, `bearings.png`,
   `calibration.json`. Gzip the capture when done and say what the trials were in `data/notes.md`.

Angles (Test 2): one emitter only, ticked as such, and at least three placements per robot and sensor for
training, spread across the view, with more marked validation. `led.py` counts azimuth positive to the right in
its bracket's frame; the trials use the sensor's frame, positive left.

Timing (Test 1): the logger writes every switch of the emitter to `data/runs/<run>_transmitter.csv`, on this
PC's clock: the Uno stamps each with its own clock, and each trial's stamps are fitted to when they arrived over
USB. `stand.py` finds that file beside the capture and matches every rising edge decoded in each zone the emitter
lit to the nearest logged one (`timing.csv`). A sensor does not read its zones at the same moment: on `11_16_1749`, timed
against `led.py`'s fit of the LED schedule, the lit zones of sensor B fell into two groups about a frame (100 ms)
apart in six of its seven tests; in the first, each zone's edges were within 4 ms of that zone's median.
