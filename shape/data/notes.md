# Shape: data notes

- `tof/`: ToF recordings from the Test tab, one row per zone and target of every frame, ambient included.
  Draw one with `python shape/analysis/tof.py shape/data/tof/<run>.csv`.
- `runs/`: captures from the Explore tab with **record to** shape (or `python web/server.py --record shape`),
  gzipped: every ToF frame, ambient included, with the encoders, IMU, commands and the mission's decisions. From
  2026-12-14 a run also holds what the vine's IR LEDs did (`emitter` records: the scheme, and every change at the
  time it happened), the vine's layout (`vine`), and the label and note typed at Start (`experiment`, in the
  mission's first record).
- `emitter/`: the emitter driver's own log of every session, run or no run: the same `emitter` records.
- `vine.json`: the vine's layout as saved on the Shape tab: which LED is where along it, and their measured
  places if known.
- `truth/`: for runs filmed from above, where Start falls in the phone video, the map-to-picture fit, and each
  LED's place read from the video (below).
- `synthetic/`: pretend captures with a known answer (`analysis/synthetic.py`), and
  `rehearsal_12_14_0126.jsonl.gz`: a rehearsal of experiment 2 with `tests/pretend_robot.py` and a pretend emitter
  (no robot, no vine, no Mega), kept to try `analysis/vine.py` on. Not kept in git.

Names give the local date and time a recording started, as month_day_HHMM. A second recording in the same
minute gets `_2`. Figures are in `shape/figures/`.

The bench tests of 2026-11-16 (the Test tab's ToF recordings of the LED tests), their figures and their notes are
in `shape/archive/2026-11-16/`.

## Runs

| Run | Robot | Code | Emitter | What | Outcome |
| --- | --- | --- | --- | --- | --- |
| 11_23_1843 | ccac, start unknown | d27ed33 + per-start recording | `archive/2026-11-23/continuous_codes` | Explore, 284 s, stopped by hand | 10 bright sharp events (rise 1076 to 12759 kcps/SPAD over the zone's background; walls going by rose 699 at most, gradually). No freeze for IR yet. |
| 11_23_1914 | ccac, start unknown | d27ed33 + freeze for IR | `archive/2026-11-23/burst_codes` | Explore with freeze for IR, rise 850, 413 s, stopped by hand | 6 freezes (59, 150, 166, 183, 200, 333 s; held 35, 15, 15, 10, 10, 33 s); 4 the emitter, 2 not. |
| 11_23_1938 | ccac, start unknown | d27ed33 + freeze for IR, end on stop | `archive/2026-11-23/burst_codes`, LED 0 (pin 2) a red LED | Explore with freeze for IR, rise 850, 482 s, stopped by hand | 10 freezes; 4 the emitter (58, 163, 239, 434 s; pulsing 27, 12, 26, 15 s), 6 not (3, 29, 41, 210, 221, 423 s; one pulse each, every LED dark). |
| 11_23_2137 | ccac, start unknown | d27ed33 + freeze for IR, end on stop | `archive/2026-11-23/burst_codes`, LED 0 (pin 2) a red LED | Explore with freeze for IR, rise 1300, 18 s, stopped by hand (a false start; recorded to dust by mistake, moved here) | 1 freeze (1.2 s, one pulse): LED 2, the last bits of a burst. No video. |
| 11_23_2138 | ccac, start unknown | d27ed33 + freeze for IR, end on stop | `archive/2026-11-23/burst_codes`, LED 0 (pin 2) a red LED | Explore with freeze for IR, rise 1300, 245 s, stopped by hand (recorded to dust by mistake, moved here) | 3 freezes, all the emitter, all LED 2: 18 and 104 s (pulsing 19 and 23 s), 217 s (one pulse, LED 2 swept past in a turn). |
| 11_23_2203 | 68b6 and ccac, starts unknown | d27ed33 + freeze for IR, end on stop | not noted | Explore with freeze for IR, rise 1300, 126 s, stopped by hand | After the spin neither robot was sent anywhere: the mission then waited for the maps to be joined (it no longer does), and they were only for part of the run. 1 freeze (68b6, 18 s, one pulse as it turned); no frame of the codes read. |
| 11_23_2206 | 68b6 and ccac, starts unknown | d27ed33 + freeze for IR, end on stop | not noted | Explore with freeze for IR, rise 1300, 159 s, stopped by hand | The maps were not joined, and both robots stood after the spin. 4 freezes: 68b6 twice on one pulse (14 and 44 s); ccac twice on LED 2 (44 and 143 s), 6 frames of its code read on sensor C. |
| 11_23_2220 | 68b6, start unknown | d27ed33 + freeze for IR, end on stop | not noted | Explore with freeze for IR, rise 1300, 11 s, stopped by hand | A false start: no freeze. |
| 11_23_2326 | 68b6 and ccac, starts unknown | d27ed33 + that night's changes, not committed | not noted | Explore with freeze for IR, rise 1300, 182 s, stopped by hand | Failed: the robots hardly moved (1 and 3 cm). The pose graph's solve took 81 s with the PC busy, the mission waited on it in the spin until 108 s, and from then each robot held the other for "peer localization uncertainty" (headings held unsure by 25 degrees). |
| 11_23_2349 | 68b6 and ccac, starts unknown | d27ed33 + that night's changes, not committed | not noted | Explore with freeze for IR, rise 1300, 318 s, stopped by hand | The maps were never joined. Both robots were frozen for IR most of the run (68b6 216 s, ccac 276 s). |
| 11_23_2356 | 68b6 and ccac, starts unknown | d27ed33 + that night's changes, not committed | not noted | Explore with freeze for IR, rise 1300, 123 s, stopped by hand | The maps were never joined. ccac was 83 s in its spin, frozen for IR for most of it. |
| 11_23_2358 | 68b6 and ccac, starts unknown | d27ed33 + that night's changes, not committed | not noted | Explore with freeze for IR, rise 1300, 132 s | ccac was disconnected from the start and never ran; 68b6 explored alone, and was stuck once (wheels turning, robot not). |
| 11_24_0001 | ccac, start unknown | d27ed33 + that night's changes, not committed | not noted | Explore with freeze for IR, rise 1300, 248 s, stopped by hand | One robot: explored, frozen for IR 34 s in all. |
| 11_24_0006 | ccac, start unknown | d27ed33 + that night's changes, not committed | not noted | Explore with freeze for IR, rise 1300, 124 s, stopped by hand | One robot: explored, frozen for IR 22 s in all. |

Each run has a phone video: `archive/2026-11-23/figures/<run>_video.mp4` is the video beside the map as it grew, the ambient IR of
each sensor's brightest zone below with the freezes shaded, 3x from Start (11_23_2138's to 180 s, 1:00 of video). Start is 9.1, 19.2, 20.3 and 5.9 s into the
phone's IMG_3044, 3046, 3048 and 3049 (11_23_2137 has none). For 11_23_1938 and 11_23_2138 that comes from the red LED (below): the robot's zones and the LED
agree within 0.04 s at it (0.06 s for 11_23_2138). For the other two it comes from when the robot first moves in the video, 2.45 s after
Start as 11_23_1938 shows it (1.1 s to the first wheel command, 1.4 s more before it is seen to turn). The phone
videos cut to the runs (from Start to 3 s after the stop) are kept on this machine only, in
`.private/videos/<run>_phone.mov`.

**11_23_1843**: the emitter's pulses repeat every 7.5 s (16% of them in the busiest quarter second of a 7.5 s
cycle; 7 to 9% for 6, 7, 8 or 90 s), the continuous sketch's frame.

**11_23_1938**, ground truth: LED 0 (pin 2) was a red LED in view of the phone, near the middle of the picture,
switching with the IR LEDs. Read from the video at every frame it gives the emitter's frames: the first burst
starts 58.5 s after Start, the next ones 90.1 s apart (the Uno's clock runs 0.13% fast), each frame 7.51 s, within
24 ms of a straight line. Nothing was sent before 58.5 s. Against it:
- The 4 freezes with pulses still coming (58, 163, 239, 434 s) are the emitter. The zone that saw it matches LED 2's
  frame (pin 4) in the first three, 99 to 100% of its frames, and LED 3's (pin 5) in the last, 98%; any other LED
  matches 77 to 83%.
- The 6 freezes on one pulse alone (3, 29, 41, 210, 221, 423 s) came with every LED dark. Each was while ccac turned
  with a wall 56 to 105 mm from the zone that fired: a one-frame spike, or a level that steps up and stays, often
  alternating frame by frame, in two sensors at once (A and B at 29 and 210 s). Most likely ccac's own ToF
  illumination, the 940 nm of one sensor off the close wall into the next one's view; standing still, it holds
  steady, so no second pulse comes and the freeze ends after 10 s. 11_23_1914's two at 183 and 200 s are the same
  (walls 56 to 80 mm).
- The rise does not tell them apart: 861 to 3442 kcps/SPAD over the zone's background for the emitter, 890 to 1225
  for the others. Nor does the range: 1914's emitter freezes at 149 and 165 s were 69 to 72 mm from a wall. A
  second pulse would.

**11_23_1914** against the burst timing (no red LED then): the pulses fit bursts starting 59.2 s + 90k s (39 of 42
edges inside them): the freezes at 59, 150, 166 and 333 s were the emitter. No freeze in the burst at 239 s: no
LED in view. Where the emitter was is not recorded for either run.

**11_23_2138**, the same way: bursts from the red LED at 10.1, 100.2 and 190.3 s after Start (Uno 0.14% fast
against the phone). Every freeze was the emitter, LED 2 (pin 4) each time:
- 18 and 104 s: the zones match LED 2's frame on 98% of their frames (other LEDs 75 to 80%). The first burst had
  been on 7.5 s before ccac, still spinning, saw it.
- 217 s, one pulse: inside the third burst, while LED 2 alone of the IR LEDs was on (216.9 to 217.9 s). A flash of
  1348 then 1150 kcps/SPAD crossed two neighbouring zones of sensor C in 0.1 s as ccac turned (16 deg/s) from a
  wall 90 mm off to open space 440 mm off; dark before and after. LED 2 went by in the turn, so no second pulse.
- 11_23_2137 (no video; the Uno's frames from 11_23_2138 carried back 55 s): its freeze at 1.2 s came 4.0 s into
  the last frame of a burst, as LED 2's `11` bits came on, lit 1.0 s as they are, 5000 to 7000 over a dark zone.
  The burst ended 3.5 s later.

At rise 1300 neither run froze for anything but the emitter. All 8 false freezes of 11_23_1914 and 11_23_1938
started on rises of 890 to 1225, under 1300; but the first pulses of some of their emitter freezes rose only 853
to 952, so at 1300 those would have frozen later, or not at all.

The code that ran 11_23_1843 and later (freeze for IR, a capture for every Start, and that night's other changes)
was not committed when it ran: the captures record `d27ed33-dirty`. Freezing for IR, `analysis/freezes.py` and
`rrv2/sensing/ir.py` `read_frames`, named below, were removed on 2026-12-15 and are to be had from commit `6f68439`:
a robot now turns to an LED and reads it (`rrv2/explore/irhold.py`, `rrv2/sensing/beacons.py`), and the Uno sketches
are in `archive/2026-11-23/`.

## The vine runs of 2026-12-14

ccac alone, placed with no start pose (each run's map has its own frame; 12_14_1658, 1725 and 1739 lie turned
against the others), code d8b1e5a (the tree's only change, `rrv2/emitters/verify_led.py`, does not run in a
mission). The vine, clear skin, in the maze; where it lay is not in the captures (every note is empty): the
phone videos of each run give it, and the robot's, to come. Emitter: the Mega (`transmitter/mega_emitter`) with
a chain of WS2811F boards on its USB 5 V, no separate supply; 7 checked with `verify_led.py`, one lost in setting
up, so 6 on the vine (LED n the n-th from the Mega). Figures, all in `figures/vine/<run>/`: `<run>_map.png`,
`<run>_points.png` and `<run>_motion.png` (`dust/analysis/replay.py`), the rest by `analysis/vine.py` (no layout).

| Run | Experiment | Emitter | What | Outcome |
| --- | --- | --- | --- | --- |
| 12_14_1637 | 1, by hand | no LEDs, Mega unplugged | Driven with the arrow keys past the vine, 139 s, stopped by hand | The vine is seen, as a band of points 5 to 8 cm wide where the maze walls give a line, mostly suspect cells; a few points of the wall behind it. |
| 12_14_1658 | 1 | no LEDs | Explore, 182 s, stopped by hand | Stuck 4 times (5 s), the wheels slipped 7% of their travel, no room to turn twice. The vine again mostly suspect. |
| 12_14_1702 | 1 | no LEDs | Explore, 109 s | Went home by itself at 84 s with the map unverified: 72 frontier cells it could not fit through, 582 suspect cells. |
| 12_14_1721 | 2 | `sequence` armed for 180 s | Stopped at 72 s, before any LED came on | A false start. |
| 12_14_1725 | 2 | `sequence`, 6 LEDs, 10 flashes of 1 s each, from 180 s | Explore and keep moving, track, gate, 330 s, stopped by hand | 2 tracks (267, 290 s), both centred. LEDs 4 and 5 placed; 0 to 3 not seen. 2 of 45 pulses not an LED, both refused by the gate. |
| 12_14_1731 | 2 | `sequence` armed | Stopped at 5 s | A false start. |
| 12_14_1731_2 | 2 | `sequence`, as 1725, from 90 s | As 1725, 404 s, stopped by hand | 6 tracks, all centred. All 6 LEDs placed, on obstacles, and in chain order along one line with no layout given; neighbours 13 to 15 cm apart but 27 cm between 4 and 5 (the lost board?). Each LED's schedule matches the light at its place 0.53 to 0.92, the next LED's 0.03 at most. 3 of 138 pulses not an LED. |
| 12_14_1739 | 3 | `codes`, 6 LEDs, 500 ms a bit, from 90 s | As 1725, 435 s, stopped by hand | 8 tracks, all centred. LEDs 1, 2, 3 placed (2 in open space); 0, 4 and 5 refused, their evidence best where LED 3's schedule matches better: the codes share much of their timing (every LED lights the `111`), so the next LED matches 0.48 to 0.51 against 0.59 to 0.96. Codes read blind: 22, 8 the right LED, 14 none, 0 wrong. 91 of 422 pulses not an LED (8 with every LED dark, ccac turning 9 cm from a wall at 92 s); the gate is open 25% of the run with codes against 12% with `sequence`. |

So far: the ToF sees the clear vine, but not as a wall: as a spread of returns the map leaves suspect, with some of
the wall behind still seen. One LED at a time places all of them; all at once with codes places half, but names an
LED from the light alone without a mistake. Nothing is checked against where the LEDs truly were: that waits for
the videos and a layout with `xy`.

### The vine runs against the phone videos

Each run but 12_14_1731 (over before filming began) has a phone video from above, IMG_3312 to 3318, kept on this
machine only: `.private/videos/12_14/`, and cut to the runs (Start to 3 s after the stop) as
`.private/videos/<run>_phone.mov`. `figures/vine/<run>/<run>_video.mp4` is the video beside the map as it grew, the ambient
of each sensor's brightest zone with the stretches of IR tracking shaded, and the LEDs' schedule, 3x
(`analysis/video.py`).

Where Start falls in each video comes from the robot's motion, not the files' clocks (the phone's ran 10 s ahead
of the PC's): the robot seen from above (a dark blob against the floor, every frame) fitted to the replayed path,
and beside it the wheels' speed matched to the blob's speed, which agree within 0.15 s. The robot is first seen
to move 1.9 to 2.8 s after Start when exploring.

| Run | Video | Start in the video (s) | Stop (s) | By wheel speed (s) |
| --- | --- | --- | --- | --- |
| 12_14_1637 | IMG_3312 | 29.52 | 167.82 | 29.59 |
| 12_14_1658 | IMG_3313 | 11.01 | 193.50 | 10.97 |
| 12_14_1702 | IMG_3314 | 9.72 | 118.77 | 9.86 |
| 12_14_1721 | IMG_3315 | 13.67 | 85.58 | 13.51 |
| 12_14_1725 | IMG_3316 | 4.58 | 334.89 | 4.64 |
| 12_14_1731_2 | IMG_3317 | 17.94 | 421.38 | 17.92 |
| 12_14_1739 | IMG_3318 | 37.08 | 471.59 | 37.10 |

**Where the LEDs were** (`data/truth/<run>.json`, for the three runs with LEDs on): the phone did not move
between IMG_3316, 3317 and 3318, so one camera is fitted over the three (map to picture, a rigid fit per run to
the robot seen from above), and each LED board, the dark board on the wire beside its blue mark, is put in the
run's map frame through it, taken 6 cm up on the side of the tube. A level and a tilted camera fit differ 1.1 cm
and the vine crept up to 1.5 cm during a run (it jumps and settles; the camera does not), so the places are good
to about 1.5 cm. LED 5's board is not seen as such: it is taken at the end of the dark wire beside the tip, and
is less sure. Along the chain the boards are 12.1, 14.6, 16.2, 16.0 and 15.7 cm apart, not 27 cm between 4 and
5. The file is also a layout for `vine.py --layout`, and the camera for `video.py --camera`.

**Two ways of placing the LEDs, against them** (`analysis/against_video.py`, `figures/vine/12_14_against_video.png`;
error in cm, LEDs 0 to 5; `-` not placed, `*` never seen, derived from the LEDs either side):

| Method | 12_14_1725 | 12_14_1731_2 | 12_14_1739 | Placed | Median |
| --- | --- | --- | --- | --- | --- |
| Schedule-matched back-projection | - - - - 4.4 3.8 | 3.4 5.3 5.7 3.8 2.6 24.0 | - 10.1 0.6 1.6 - - | 11 of 18 | 3.8 |
| Bearings per stand, joint chain | 11.8 5.0* 1.4* 6.5 3.9 6.7 | 2.2 3.4 3.6 1.1 4.2 13.2 | 2.1 1.0 0.7 1.2 1.6 3.0 | 18 of 18 | 3.5 |

- **Schedule-matched back-projection** (the analysis of the day of the runs; its places are kept as
  `figures/vine/<run>/leds_backprojection.csv`): every map cell is given evidence by the frames that show its
  direction lit while the emitter's record says an LED is on, on or beside an obstacle; an LED is at its best
  cell. No LED is given another's name. Its two bad places: LED 5 in 12_14_1731_2 was seen from two places
  4 degrees apart, one bearing in effect, and was put on the wall behind it; LED 1 in 12_14_1739 took light that
  was LED 0's and LED 2's. It refuses LEDs whose on-times it cannot tell apart, half of them with `codes`.
- **Bearings per stand, joint chain** (`rrv2/sensing/leds.py`, what `analysis/vine.py` now runs): each stretch
  the robot stands still is fitted with all the LEDs' on-times at once, none negative, so light is shared out
  between LEDs that flash together and a rise of 80 kcps/SPAD is enough where a single frame needs 400; the
  100 frames of a 10 s watch are one bearing, not 100; how bright an LED looks gives its range to a factor of
  1.3 (rise x distance^2 is about 100 kcps/SPAD m^2: 104, 77 and 117 on the three runs, each from the other
  two); the lit zone's own range only says "no nearer than", and is read in frames the zone is dark in; and all
  six are placed together as a chain, neighbours about 15 cm apart, over a lattice of places near something
  mapped. Every LED lies nearest its own true place. The truth is inside the 95% ellipse for 14 of the 18.
- **The schedule.** For 12_14_1739 it is read from the light, with no more than the code book
  (`rrv2/sensing/beacons.py`): 35 of 239 light curves named, all 35 the LED the emitter's record says, the clock
  read 25 ms after the record's (95% within 7 ms). The two `sequence` runs cannot be read from the light (every
  LED flashes alike): their schedule is the emitter's record (`vine.py --emitter-clock`), which a robot in the
  field does not have.
- **What limits it.** Parallax: the LEDs seen over 60 degrees or more are 0.6 to 3.4 cm off; LED 5 of 12_14_1731_2 (four
  stands over 7 degrees) is 13 cm off and LED 0 of 12_14_1725 (one stand) 12 cm. Then heading: against the
  robot's course in the video the replayed heading is 2 to 5 degrees off early and 6 to 8 degrees late in
  12_14_1725 and 12_14_1731_2, within 2 degrees in 12_14_1739; the place is right to 1 to 2 cm. A constant yaw
  or timing correction does not help (fitted on one run it makes the others worse), nor do frames in which an
  LED was on and nothing lit.

**When each LED was placed** (`history.csv`; `rrv2/sensing/locate.py`, given at every moment only what had been
seen by then; seconds after Start, `*` derived):

| Run | LEDs on from | First placed (s), LEDs 0 to 5 |
| --- | --- | --- |
| 12_14_1725 | 181 | 318 318* 320* 306 267 284 |
| 12_14_1731_2 | 91 | 97 113 135 151 292 325 |
| 12_14_1739 | 91 | 124 118 118 118 118 106 |

As first given the 18 places were 4.2 cm off in the middle and 12.7 at most; as the runs ended, 3.5 and 13.5.
In 12_14_1725 LED 0 was seen once, at 316 s: 1.5 s of sensor C at 120 to 270 kcps/SPAD, coming and going with the
record's flashes. LEDs 1 and 2 were never seen and rest on LEDs 0 and 3. Until 2026-12-15 the video of that run
showed LEDs 0 to 2 from its first frame, and all six where the whole run placed them: the video gave an LED with no
light curve of its own no starting time. It is now drawn from `history.csv`, map included.

**What the runs showed, with the videos:**
- The clear vine is mapped at its near face in the three runs with LEDs: under its outline 35 to 42% of cells are
  occupied, 20 to 37% suspect, 11 to 17% free, and its robot-facing edge lies 2 cm (median) from an occupied
  cell. In experiment 1 (12_14_1658, 12_14_1702) it stayed mostly suspect, and 12_14_1702 went home with the
  map unverified.
- A lit zone's own range is not the LED's: within 20% of the true distance at 43% of the places the robot stood,
  and through the vine (over 1.3 times) at 38%. The live track's guess of the LED's place (its pose and the range
  ahead) is 3 to 10 cm from an LED that was on for 11 of 16 tracks (7 cm median) and 16 to 38 cm for the rest
  (12_14_1731_2 at 291 s: 79 cm said, 42 cm true). From 2026-12-15 the guess takes the nearer of the range ahead
  and the range by brightness.
- Tracking: 16 tracks in the three runs, every one centred by the robot's own account. Against the video an LED
  that was on during the track lay within 10 degrees of straight ahead at the end of 13 (6 degrees median, under
  5 for 6 of them); two were 13 and 21 degrees off, and one, 12_14_1739 at 372 s, faced no LED at all.
- With `sequence` an LED flashes for 20 s in every 120 s, and the robot faced the right way for one or two of an
  LED's three turns. It kept watching for 10 s after an LED's turn had ended: in 12_14_1731_2 it stood with
  LED 4 flashing 12 to 27 cm behind it. In 12_14_1725 the LEDs came on at 180 s with the robot 40 to 85 cm away
  and mostly facing away: LEDs 0 to 3 were never usefully seen.
- The gate ("only in step with the emitter") was off while a scheme was only armed: 12_14_1721 tracked its own
  ToF light at 10 s, 16 cm from a wall, with every LED dark. The gate used the emitter's clock, which a robot
  does not share, and is gone: light now counts when it lasts two frames on one bearing.
- The server fell behind itself: in 12_14_1739 packets were stamped up to 4.5 s after the robot sent them (99% within
  3.4 s, 25 ms in the middle), in bursts of up to 248 in a tenth of a second, worst late in the run, while the pose graph
  was solved and the maps made again. A robot's guard stops it at 0.5 s without a ToF frame. Played back through the
  code of 2026-12-15 (`analysis/live.py`, on the desktop PC, not the laptop) no packet waits more than 0.14 s.
- The seam down the middle of the floor: 12_14_1658 stuck on it (140 s) and read it as a cliff; taped over from
  12_14_1721 on, the black tape still reads as a cliff from beside it (8 times in 12_14_1739) and 12_14_1725
  stuck on it at 316 s.

### Reading the LEDs with no clock shared (2026-12-15)

In the field the vine and the robot are separate systems, so nothing a robot does may rest on when the emitter
switches. `beacons.md` has the reading that was done on how beacons are told apart, the candidates, and the
trials. In short:

- **The scheme**: `words`: every LED lit all the time, each repeating its own 13-bit word at 300 ms a bit, no
  turn of one word near a turn of another (a cyclically permutable code), with no start mark and no pause.
- **The reader** (`rrv2/sensing/beacons.py`): each light held on its bearing in the world, held against every
  word at every shift, named only when it follows one word well and better than any other over a word and two
  bits. On 12_14_1739's real light (15-bit frames, 500 ms a bit) it names 35 curves, none wrongly, where waiting
  for the sync word named 8.
- **The trials** (`analysis/schemes_trial.py`, `figures/vine/beacons_schemes.png`): schemes replayed on the three
  recorded paths (36 LEDs to name) and on a set course the robot never stops on (6 to name). One LED at a time,
  with or without a start mark and a hand-over by silence, names none without the emitter's clock. `words` names
  36 of 36 and 5.7 of 6, with a book of 30 words 36 of 36 and 5.0 of 6, no LED misnamed in 571 readings. Frames
  or codes longer than a view (15-bit frames at 500 ms, 31-bit Gold codes) name none on the set course.
- **To do on the robots**: the set course (`routes/vine_pass.json`), one scheme a run (the Explore tab's
  set-route experiments), and the checks `beacons.md` lists.

### The vine in the 3-D points (2026-12-15)

Which ToF returns come from behind the clear vine, and why (`figures/vine/12_14_cloud_section.png`,
`12_14_cloud_chain.png`; every zone range of the three runs as a ray from the replayed pose, against the tube
as the video shows it, 13 cm across; 412 120 zone-frames whose ray crosses its footprint within 1.2 m):

- It is not rays passing over the top. Of the rays, 24% meet the floor first, 20% pass over, 56% strike the
  tube; every return from behind the vine in the mapper's height band came from a zone wholly on the tube.
- The firmware asks each zone for one target, the strongest (`firmware/src/sensors.cpp`). The skin and the wall
  behind both return light, and the zone gives whichever wins, or a blend: of the zones wholly on the tube 54%
  read the near skin, 15% inside or the far skin, 10% behind, 9% nothing, 11% in front.
- Low and square on reads the skin; high and oblique reads through:

| Where the ray strikes | Near skin | Behind |
| --- | --- | --- |
| 0 to 4 cm up | 68 to 72% | 5% |
| 6 to 8 cm up | 45% | 9% |
| 8 to 10 cm up | 24% | 19% |
| 10 to 13 cm up | 10% | 59% |
| within 15 degrees of square on | 80% | 1.5% |
| 45 to 60 degrees off | 51% | 14% |

- The through-returns are not cleanly the wall: 47% lie within 5 cm of it, 48% fall short (a blend of skin and
  wall), 5% past it. The sensor's own sigma does not sort them (5 mm or more flags 58% of them and 17% of skin
  returns).
- A solid wall reads 2.6 to 5.3 cm beyond its base in the picture (medians of 3.6, 2.7 and 4.3 cm on the three
  runs): a range bias, taken off in this study and nowhere else.
- **The chain says where the vine is.** A ray that crosses the line through the LEDs below the tube's height,
  with its return more than a tube's width beyond, is from behind the vine: 78% of those flagged are returns
  from behind (97% counting anything deeper than the skin), and 99% of the returns from behind between the first
  LED and the last are flagged (52% of all: the rest strike beyond the last LED; 88% with the line carried on
  10 cm). With the chain placed by the analysis, not the truth: 81% and 69%.
- **`analysis/vine.py` now does this** (`rrv2/sensing/leds.py` `Corridor`; `corridor.png`), and so does the live map (`rrv2/explore/vinewatch.py`): cells
  reached mostly through the vine, and fewer than 4 times otherwise, are let go, and the tube's strip is made
  occupied, between neighbouring LEDs that are placed and no farther. Suspect cells in the map go from 985 to 617,
  540 to 384 and 837 to 521 on the three runs; under the strip, occupied cells go from 145 to 343, 178 to 330
  and 145 to 327. It cannot tell the vine beyond the first and last LED seen, or what truly lies behind the
  vine, and it follows a chain placed wrongly.
- A 3-D cloud alone shows an obstacle about 12 cm tall with a steady near face (38 to 54% of returns within
  1.5 cm of one surface from 1.5 to 9 cm up), not a tube: a free cylinder fit is unstable (radius 4 to 17 cm)
  and an upright plane fits nearly as many points.
- Two targets a zone is the direct cure, and has a build of its own (`firmware/platformio.ini` `plus_two`), not yet
  run on a robot: `experiments.md`, set 2.

### The LEDs' light against the ranging (2026-12-15)

`beacons.md` has the table (`figures/vine/12_14_ambient_ranging.png`). The light an LED puts in a zone costs that
zone its range, not its accuracy: usable 99% of frames with under 30 kcps/SPAD added, 86% at 100 to 300, 54% at
300 to 1000, 27% at 1000 to 3000, and 60% in the frame after it goes dark; the range that is read is not biased.
It is the 4 to 6 zones looking at the LED, about 2% of a round of readings for each LED in view, and the map does
not change. So the LEDs stay lit half the time, and a zone's range is taken from the frames it is dark in: not
from a frame its ambient is 100 kcps/SPAD or more over its own dim level, or the frame after (`leds.py`
`SPOILT_RISE`). The bench tests of 2026-11-16, with peaks of 98 000 kcps/SPAD and the whole array aglow, were the
far end of this.

## The runs of 2026-12-15 (`experiments.md`)

ccac alone, the vine in position A (as on 2026-12-14, not moved all day), 6 LEDs on the Mega, no layout, phone
overhead for the runs in the arena. Code a45e641. Firmware: the Nov 6 build for step 1, then the day's source as
`plus` (one target, built 17:33:57) and `plus_two` (two targets, built 17:40:40), flashed over Wi-Fi from the MacBook
Air. Set 2b (the set route) was tried once and dropped, with set 4, because the wheels slip too much to repeat a
course; set 5 skipped (one robot); vine positions B and C of set 3 not run (the vine was not moved).

**0. The computer**: `analysis/live.py` on 12_14_1739, MacBook Air M2, on battery and plugged in: "this computer
keeps up" both times. Packets dealt with 3.6 ms late in the middle, 99% within 22 ms, the latest 48 and 45 ms, none
over 250 ms; the server 21% of a core, the LED placing 11% of another, no frame dropped, 42 lights read.

| Run | Set | Firmware | Where | What | Outcome |
| --- | --- | --- | --- | --- | --- |
| 12_15_1719 | 1, run 1 | Nov 6 | alcove | dark for 120 s, then words; 301 s, stopped at 300 s | Nothing before the LEDs came on at 120.7 s. First word read 128.7 s (LED 4), first LED placed 142.4 s. 7 tracks, 4 read (LED 4 three times, LED 2), 3 refused. LEDs 1 to 4 placed at times, 0 and 5 never. |
| 12_15_1725 | 1, run 2 | Nov 6 | alcove | as 1719 | Nothing placed or read before 120.7 s, but a track at 10.8 s on a faint light (peak 1007) with every LED dark, 9 s, ended "nothing lit any more": the robot's own light, refused. First LEDs placed 126.2 s; all 6 by 240 s, in chain order, 13 to 17 cm apart. 6 tracks, 5 read. |
| 12_15_1739 | 2a | one | hallway, plain wall 0.30 m | standing still, LEDs dark, 60 s | below |
| 12_15_1741 | 2a | two | the same, not moved | as 1739 | below |
| 12_15_1743 | 2a | two | hallway, plain wall 0.60 m | as 1739 | below |
| 12_15_1745 | 2a | one | the same, not moved | as 1739 | below |
| 12_15_1747 | 2a | one | hallway, plain wall 1.20 m | as 1739 | below |
| 12_15_1748 | 2a | two | the same, not moved | as 1739 | below |
| 12_15_1752 | 2a | two | arena, square on to the middle of the vine, 0.30 m | as 1739 | below |
| 12_15_1753 | 2a | one | the same, not moved | as 1739 | below |
| 12_15_1756 | 2b | one | alcove | set route, LEDs dark | Started before the phone was filming; stopped at 20 s. Does not count. |
| 12_15_1756_2 | 2b | one | alcove | set route, LEDs dark | Stopped by its guard at 68.5 s, "something in the way" on the way to waypoint 2 (0.5, -0.33), about 9 cm from the wall below; the wheels slipped 25% of their travel. Set 2b dropped. |
| 12_15_1800 | 3, A | one | alcove | words, explore and read | Stopped itself at 45.6 s: having turned to LED 2 in the alcove, "no room to turn, 3 times in a row". Read LEDs 1 and 2. Does not count. |
| 12_15_1803 | 3, A, run 1 | two | alcove | words, explore and read; 420 s, then STOP ALL | All 6 LEDs placed by 91 s, in chain order from (0.14, 0.22) to (0.82, -0.08), +-1.7 to 2.0 cm (LED 0 +-4.0, one stand). 15 tracks, 14 read (LEDs 1, 3 and 4 four times each, 2 and 5 once), 1 "nothing lit any more"; every read's spot 2 to 18 cm from its own LED's place. Stuck once, freed itself. |

**2a, one target against two** (`analysis/targets.py`, `figures/targets/12_15/`): the same robot standing still,
the firmware flashed between two runs at each place, the order alternated (one-two, two-one, one-two, two-one).
Two targets cost nothing: 10.03 to 10.04 frames a second from each sensor with either, none lost, the longest wait
147 to 174 ms with one and 148 to 195 with two; usable ranges and scatter the same (100%, and 1.5, 2.2 and 4.5 mm at
0.3, 0.6 and 1.2 m; 89% facing the vine). Facing the vine a second target is usable in 51.5% of the zones, 215 mm
behind the first in the middle (sensor B's middle zones: the skin at 322 mm, the second at 602). At the plain wall a
second target came in 5%, 52% and 28% of zones at 0.3, 0.6 and 1.2 m, 0.1 to 1 m behind: floor, ceiling or the end
of the hallway. The map keeps the nearest usable target of a zone (`rrv2/sensing/pointcloud.py`), so with two it
keeps the skin. The moving half of set 2 (2b) was not run, so whether the maps are better is not shown: set 3 runs
on two targets from 12_15_1803.

Still to do: the LEDs' places in 12_15_1719, 1725 and 1803 from the videos (`data/truth/`), and `analysis/vine.py`
on them.

## What the runs of 2026-11-23 settled

From the freezes of those runs (`analysis/freezes.py`, removed on 2026-12-15, in commit `6f68439`). The stand
trials planned for the same questions were never run and are removed too; a bearing is now checked against a
video (above).

- A frozen robot is as still as a stand asks: in every freeze the encoders did not change and the gyro stayed
  under 0.005 rad/s (the stand's limit is 0.05).
- Which LED: read from the capture alone, with no video (`rrv2/sensing/ir.py` `read_frames`). Every frame read
  in a freeze the red LED places gave the LED the notes above name: LED 2 in 11_23_1938 at 58, 163 and 239 s and
  LED 3 at 434 s, LED 2 in 11_23_2138 at 18 and 104 s. 11_23_1914's freezes at 59 and 332 s were LED 2. Its
  freezes at 149 and 165 s, the emitter by the burst timing, gave no frame: the emitter was at the edge of
  sensor A's view, 290 to 500 kcps/SPAD.
- How big a rise is an emitter: as above (850 and 1300).
- Timing: a sensor does not read its zones at the same moment. Of the zones one pulse lit, some showed it a ToF
  frame (100 ms) after the first, the same zones most times: zone 60 of sensor A in 10 pulses of 10 (11_23_1938,
  434 s), zone 44 of sensor B in 5 of 7, 6 of 8 and 4 of 7 (11_23_1938 at 58 and 239 s, 11_23_1914 at 332 s).
  As on 11_16_1749. A pulse is timed to a frame, no better, and the red LED already puts the robot's clock and
  the emitter's within 0.04 to 0.06 s.
- The footprint: a few zones. 2 to 5 zones at a quarter of the peak or more, the peak 1,100 to 20,000 kcps/SPAD
  over the zone's dark level. From the same place it comes out the same: in 11_23_2206 ccac stood through two
  bursts 100 s apart and sensor C put LED 2 at azimuth -8.4 degrees both times, elevation +1.0 and +1.3 (peak
  14,600 and 16,000). Where the LEDs were is not recorded, so how right a bearing is, these runs cannot say.
- Range: the zone an LED lights gives no range while it is lit (54 to 73% of its frames valid in these freezes,
  none on 11_16_1749), so the distance to an emitter is not read from the frames that show it.
