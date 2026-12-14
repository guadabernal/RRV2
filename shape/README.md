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
- The vine experiments (the vine's IR LEDs switched from this PC, and which LED is where): next.
- `data/notes.md` says what each recording and run was. Figures go in `figures/`.

## The vine experiments

An inflated vine robot lies in the maze, fixed to the floor, with IR LEDs at fixed points along one or two of its
sides. The PC that runs the robots also switches the LEDs, through an Arduino Mega, and every change of an LED goes
into the run's capture at the time it happened. A robot explores (or is driven by hand) and maps; afterwards
`analysis/vine.py` says which LED is where.

### The emitter driver

- **The board**: an Arduino Mega 2560 R3 on the PC's USB, running `transmitter/mega_emitter`. From that folder:
  `pio run -t upload` (add `--upload-port COM5` if it picks the wrong port), or open `mega_emitter.ino` in the
  Arduino IDE (board: Arduino Mega or Mega 2560; library: Adafruit NeoPixel). It compiles; it has not been run on a
  board yet.
- **The LEDs**: the IR_LED_Module boards, one WS2811F and one 940 nm LED each, chained 5V / DATA / GND, IN to OUT
  (the arrow on the back). The chain's 5 V comes from its own supply, never from the Mega: supply + to the first
  module's 5V pad, supply GND to its GND pad and to a GND pin of the Mega. Mega pin 6, through 330 to 470 ohm, to
  the first module's DATA. Each LED draws about 20 mA when lit. LED n is the n-th module from the Mega, counted
  from 0.
- **On or off, nothing between**: a lit LED's module is sent 255 on all three outputs and a dark one 0, so the
  chip never dims the LED.
- **The indicator**: pin 13 (the board's own LED) is high whenever any LED is on. A visible LED on that pin, in the
  phone's view, times a video against the capture, as the red LED did on 2026-11-23.
- Plain LEDs, one a pin, work too (wiring: one LED a pin, and the pins in order), each through a transistor.
- The Mega sends the chain its state again twice a second, so a chain powered up after the board, or a module that
  lost its state, does not stay lit unseen.

`python rrv2/emitters/link.py COM5 --leds 20` (or no port: it finds the Mega) checks the board with no server
running: what answered, each LED in turn for half a second, then all together three times, with every change the
board reports and how long after it the PC heard. `python rrv2/emitters/verify_led.py` (LED verification), left
running, blinks LEDs 0 to 7 every time the Mega is plugged in, the rate alternating along the chain (even LEDs 1 s on
and off, odd ones a quarter second; `--led` and `--ms` pick others), until Ctrl-C: plug in each LED board, or the
chain, in turn and watch it on a phone.

`python web/server.py` finds the Mega by itself (`--emitter COM5` names its port; `--emitter sim` is a pretend one,
for trying the page). On the **Shape** tab: set the wiring (how many LEDs), click each LED's button to see that it
lights (a phone camera shows 940 nm faintly) and that the buttons' order is the order along the vine, and fill in
the **vine layout**: each LED's `channel` (its place in the chain), `s_m` (how far along the vine it is), its `side`,
and `xy` if its place has been measured, in metres from the robot's start mark, x the way the robot faces at Start
and y to its left. The layout is kept in `data/vine.json` and written into every run.

### Flashing schemes

| scheme | what the LEDs do | which LED is which |
| --- | --- | --- |
| `steady` | on, and left on | for the bench: a robot only notices a light that comes on |
| `single` | one LED on and off | there is only one |
| `sequence` | one LED at a time, each flashing `flashes` times before the next | by when it is seen |
| `together` | all on and off in step | nothing in the light says: only their order along the vine |
| `codes` | every LED repeats its own 15-bit frame, all in step (7.5 s at 500 ms a bit); with `frames` and a pause, in bursts | read from the light alone (`rrv2/sensing/ir.py`), and by the schedule |
| `binary` | all on once, then one flash for each bit of the LED's number | by the schedule only; five flashes tell 15 LEDs apart |

The Mega keeps the time of a scheme and reports every change with its own clock; the PC lines the two clocks up
every two seconds (`rrv2/emitters/link.py`). Records in a capture, all `event: "emitter"`: `snapshot` (what there is
and what it is doing, at the top of every run), `scheme` (the scheme, whole), `state` (the LEDs lit from this moment:
`on`; its `host_time` is when they changed), `start`, `stop`, `armed`. The driver's own log, `data/emitter/<date>.jsonl`,
holds the same for the whole session, run or no run.

### Running them

On the **Explore** tab, **vine experiment** sets up a run of each; change anything before Start. Write what is where
under **note**. Every run is a capture in `data/runs/`.

| | what | settings | then |
| --- | --- | --- | --- |
| 0 | Does the ToF see through the vine's clear skin? Robot still, the material (or the tube) a measured distance in front of sensor B, a wall a measured distance behind. One run for the bare wall, one for each material. | by hand, nothing flashing; note: `film 200 mm, wall 600 mm` | `analysis/material.py <bare wall> <clear> <fabric> --sensor B` |
| 00 | Can a robot's own ToF light off the metal extrusions be told from the LEDs? One run with the LEDs dark, one with them flashing in step, the robot exploring past the extrusions. | on IR: carry on (so both runs drive alike) | `analysis/vine.py <run>`: the pulses in step with an LED and not, `pulses.csv` |
| 1 | How well does one robot map the vine, no LEDs? | explore, nothing flashing | `analysis/vine.py <run>` or `dust/analysis/replay.py`: the map |
| 2 | Map for 3 minutes, then one LED at a time; the robot keeps going and turns to centre each LED it sees. | on IR: turn to centre it, only in step with the emitter; keep moving when the map is done; `sequence`, 10 flashes each, 180 s after Start | `analysis/vine.py <run>` |
| 3 | The same, all LEDs at once. | as 2, with `codes` (or `together`) | `analysis/vine.py <run>` |

- **Turn to centre it** (`rrv2/explore/irhold.py`, `runner.py`): a robot that sees a pulse turns on the spot until the
  light is straight ahead (within 4 degrees), watches for **watch** seconds, and carries on exploring. It does not
  turn again to an emitter it has watched from much the same side, and takes no new one for 12 s after each. With
  **approach to** set it also creeps forward until what is ahead is that near. Every track is in the capture
  (`ir_track`: start, centred, end, with the robot's pose and how far off the thing ahead was).
- **Only in step with the emitter**: a pulse counts only if an LED was switched on in the 0.45 s before the frame
  that shows it. An LED already lit when it comes into view is passed over until its next flash.
- **Keep moving when the map is done**: the maze may be mapped before the three minutes are up, and a robot with
  nothing left to explore drives home and stands there. With this ticked it goes instead to the place it can stand
  that is farthest from where it has been lately, then the next, until STOP ALL (`rrv2/explore/mission.py`
  `keep_moving`; each place is a `patrol` record in the capture). A run with it ticked never ends by itself.
- **Stopping**: STOP ALL ends the run, closes its capture and puts out the LEDs that Start set flashing. A scheme
  played from the Shape tab plays on until **All off**.
- **If exploring fails**: pick the robot under **arrow keys drive** and drive it with the arrow keys. It leaves the
  mission, and the run carries on by hand with the same map and capture. Or start **drive: by hand** from the
  beginning. Nothing guards a robot driven by hand.
- Try other schemes by setting them on the Shape tab; **flash the LEDs** on the Explore tab plays whatever is set
  there, the set time after Start, and ends it with the run. Or play and stop them by hand from the Shape tab
  during a run: that is recorded just the same.

### Afterwards

`python shape/analysis/vine.py shape/data/runs/<run>.jsonl` replays the run for the robot's poses and the map, then
(`rrv2/sensing/leds.py`) places each LED where the frames that show it lit, while the schedule says it is on, cross
on the map: on or beside an obstacle, since an LED sits on the vine. An LED's ID is its schedule's, so this works
for every scheme; LEDs flashing in unison are told apart only by their order along the vine. One smooth chain is
then fitted through the LEDs with the layout's spacing, which also gives a place to the LEDs no robot saw. It
reports the lag between the two clocks, each LED's place with how many frames and viewpoints it rests on, the error
against `xy` where the layout has it, the codes read blind, and the pulses that were not an LED. It writes
`figures/vine/<run>/`: `leds.csv`, `pulses.csv`, `map.png`, `scores.png`, `timeline.png`.

`python shape/analysis/synthetic.py --scheme codes` makes a pretend capture with a known answer (a walled arena, a
vine, six LEDs) in `data/synthetic/`, to check `vine.py` against. `python tests/pretend_robot.py`, with the server
started with `--emitter sim`, is a robot that is not there, in the same arena: it rehearses a whole run, page and
all, with no robot, no vine and no Mega.

## Emitters for moving trials (2026-11-23: an Uno on its own)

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
