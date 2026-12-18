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
- `truth/`: for runs filmed from above, what the phone video says: the robot's path and heading ten times a second
  (`<run>_track.csv`), where Start falls in the video and where the LEDs lie (`<run>.json`), all in the pixels of one
  picture of the arena (`arena.jpg`, 880 pixels a metre). Made by `analysis/overhead.py track`; only ever used to
  check, never to place anything.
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
LED from the light alone without a mistake. (As first analysed, with the LEDs' places unknown; below they are checked against the
videos.)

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

**Where the robot and the LEDs were** (`data/truth/`, `analysis/overhead.py`): the robot is followed through the
video by its own picture, turned to fit, which gives its place and the way it faces; each run's picture is laid on
one picture of the arena by what does not move in both, so the phone may stand differently from day to day. A run's
map is laid on the arena by the whole path at once. The LED boards (the dark boards on the wire beside the blue
marks) are read off by eye. Places are good to 1 to 2 cm (the vine itself crept up to 1.5 cm in a run), the robot's
heading to a few degrees. LED 5's board is not seen as such: it is taken one wire length (16 cm) past LED 4, beside
the tip, and is less sure. Along the chain the boards are 12 to 16 cm apart.

How far off the LEDs were placed, in these runs and those of 2026-12-15, is in one table below ("The LEDs").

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
  36 of 36 and 5.7 of 6, with a book of 30 words 36 of 36 and 5.0 of 6, none of 560 readings misnamed. Frames
  or codes longer than a view (15-bit frames at 500 ms, 31-bit Gold codes) name none on the set course.
- **On the robots**: `words` was run on 2026-12-15 (below); the set course, one scheme a run, was dropped. `beacons.md` lists
  what is still to be checked.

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
of the hallway. The moving half of set 2 (2b) was not run; 12_15_1803,
on two targets, was mapped both ways instead (below).

### What the two days' runs showed (2026-12-16)

All replayed through the code as it now is, and held against the overhead videos. `<run>_video.mp4` in
`figures/vine/<run>/` has each beside its map, the robot's outline, the LEDs and the new cells drawn on both.

**The map shifts because the heading drifts, more than because the wheels slip.** Heading came from the IMU's own
chip, and nothing measured it against the walls: the check against the map only ever moved the robot sideways. The gyro
reads about 0.12 degrees a second while the robot stands still, the same in every run. The chip takes some of it off,
leaving 0.03 to 0.05 in most runs, and took none off in 12_15_1719 and 1725. The gyro's scale is right: over 18 full
turns it is within 0.2% of the video in the middle. Encoder slip, with the smaller wheel
believed, cost 2 to 8 cm over 7 to 11 m. The pose graph could not mend it: it looks for a match within 9 degrees,
and found none in 12_15_1719, 1725 or 1803.

The pose is now worked out in two steps, both live and the same in a replay. The gyro is added up without its
bias, which is learned whenever the robot stands still and before Start, and the heading is held while it stands
(`rrv2/sensing/odometry.py` `Heading`). Then, as the robot goes, what it has just seen is laid on the walls as they
were first seen, in x, y and heading at once, and the answer counts as much as the walls can tell: along a bare wall it says
nothing of how far along (`rrv2/sensing/matching.py`). Against the videos (`figures/overhead/score.csv`, `score.png`):

| Run | Length (s) | Position, rms (cm) | Position, 95% (cm) | Heading at the end (deg) | Heading at the end, IMU alone (deg) |
| --- | --- | --- | --- | --- | --- |
| 12_14_1725 | 330 | 1.7 | 3.1 | 2.1 | 11.7 |
| 12_14_1731_2 | 403 | 2.0 | 3.5 | 1.4 | 9.4 |
| 12_14_1739 | 432 | 1.6 | 2.8 | -0.8 | 9.9 |
| 12_15_1719 | 301 | 1.9 | 3.0 | 3.8 | 24.1 |
| 12_15_1725 | 301 | 1.8 | 3.2 | 3.7 | 30.2 |
| 12_15_1756_2 | 68 | 0.6 | 1.3 | 2.5 | 0.8 |
| 12_15_1800 | 46 | 0.4 | 0.7 | 0.9 | 3.0 |
| 12_15_1803 | 420 | 1.4 | 2.8 | 3.6 | 5.9 |

Only returns on walls already known to both sides of them are matched. The rest, wall seen for the first time, lie on nothing
known and would pull every match back: on the pretend robot, whose heading is known, that held the opening spin 5 degrees
short, and 1.4 without. The position error above does not show such a thing, since a run is laid on the video as a
whole, so look at the heading too.

The position error is about what the truth itself is good to, and does not grow with time in any run. The settings of the
match were chosen on these same runs, so the next ones are the test. What this
does not show: these are replays, so the robot drove where the pose of the day sent it; every run is in the one
small arena, about 1.2 m across, with walls always in view.

In the videos the robot's drawn outline sits 1 to 3 cm behind the robot. About half of that is the pose at that moment. The rest
does not change: turning on the spot, ccac pivots within 0.2 to 0.7 cm of the middle of its body, where the CAD outline
(`rrv2/robots/profiles.py`) has the middle 1.5 cm behind the axle. So its front may reach about 1 cm farther ahead than the guard
takes it to, whose margin is 1 cm. Not corrected: it wants a ruler first (`experiments.md`). A larger space, or a long bare corridor, is not tried.

**One target a zone, not two.** Two cost nothing (above) but do not help. A second return is usable in half the
zones facing the vine, but a solid wall's edge, or the floor below it, gives one nearly as often, so it does not say
that a thing is clear. And the second return has to be chosen from: on 12_15_1803, the one long run with two, the
map from each zone's strongest return has 818 suspect cells and from its nearest 972, with 262 against 285 of them on
the floor behind the vine and the vine itself mapped the same (`analysis/targets.py --map`,
`figures/targets/12_15/12_15_1803_map.png`). The map now takes the strongest, which is what the one-target firmware
sends. The chain of LEDs remains what says which returns came through the vine.

**The LEDs.** `words` is read without a mistake: 241 lights named in the four runs that flashed it, 239 of them the LED
the emitter's record says, the other 2 too short to check against it, none another LED. Nothing was placed, or named, before the LEDs came on. Final places against the video (cm, LEDs
0 to 5; `*` derived from the LEDs either side, `-` not placed):

| Run | LEDs on from (s) | 0 | 1 | 2 | 3 | 4 | 5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 12_14_1725 | 181 | 3.7 | 2.1* | 3.1* | 4.1 | 1.1 | 4.8 |
| 12_14_1731_2 | 91 | 2.1 | 2.4 | 3.5 | 1.1 | 2.4 | 9.1 |
| 12_14_1739 | 91 | 0.8 | 1.2 | 1.0 | 1.2 | 0.6 | 1.5 |
| 12_15_1719 | 121 | - | 2.4 | 0.8 | 2.0 | 1.9 | - |
| 12_15_1725 | 121 | 1.9 | 0.5 | 1.2 | 2.8 | 3.2 | 5.4 |
| 12_15_1800 (46 s) | 1 | - | 0.7 | 3.7 | 7.5* | 10.1 | - |
| 12_15_1803 | 1 | 2.8 | 1.8 | 3.4 | 2.3 | 2.2 | 2.9 |

38 of 42 placed, 2.2 cm off in the middle, 5.0 at nine in ten, 10.1 at most; the truth is inside the 95% ellipse for
37 of the 38. Every large error is an LED seen from one or two places in a short time or over a narrow angle. The two
`sequence` runs (12_14_1725 and 1731_2) take the schedule from the emitter's record, which a robot in the field does not
have: one LED at a time cannot be read from the light. In 12_15_1803 the first LED was placed at 8 s and all six by 91 s.

**What else went wrong.** 12_15_1800 stopped itself at 46 s: turned to an LED in the alcove, it asked for the same
turn three times in under a second, had no room for it, and gave up the mission. A robot now turns the other way
round when the short way has no room, and inches forward before it gives up (`rrv2/explore/runner.py`). 12_15_1756_2, the
set route, ended at a wall with a quarter of its wheel travel slipped: the course itself was laid right (from
the robot's true start the LEDs lie about 2 cm at most from where it was drawn for), so it was the driving that went off it. A
course laid down beforehand cannot be repeated with these wheels, and with the overhead track it need not be.

### A vine that grows (2026-12-16)

A vine robot lengthens at its tip: new material turns out there, and what has come out stays where it lies unless the
vine is steered. So the map must take up a thing that appears where it has seen free floor, not use it to find the
robot by, and let it go if it moves; and an LED that has been placed should stay, unless all the LEDs beyond it move too.

- **The map** (`rrv2/sensing/mapping.py`): returns where the map has seen only free space, on the cell, round it and
  up to the return's height, are a thing that has appeared. It is mapped at once, not outvoted by the passes from before, is left
  out of the walls the robot finds itself by until it has stood 20 s, and is forgotten when it has been looked
  through 12 times. The page draws it in cyan, with a ring on the part still advancing; the capture has `changes` records.
- **The LEDs** (`rrv2/sensing/leds.py` `since_moved`): an LED's bearings are split in time when two places for it, and for the LEDs
  beyond it, explain them much better than one. Only the later ones then place it.
- **The emitter** sends `GATE`: which LEDs have come out of the tip. Those still inside are kept dark
  (`transmitter/mega_emitter`, version 2), and the page lets them out one by one as the vine grows.

Tried on made-up runs only (`analysis/synthetic.py --grow`, `--swing`), and on the seven still-vine runs above for false
alarms:

| | |
| --- | --- |
| Growth at 1.2 cm/s from 60 s | its first returns at 64 s, shown as new from 82 to 84 s |
| A steer of 24 degrees, which moves LEDs 3 to 5 by 8 to 21 cm | LEDs 3 to 5 found to have moved; all six 2.6 cm off in the middle at the end, 5.4 at most |
| A steer of 14 degrees, which moves them by 5 to 12 cm | the same; 2.3 cm in the middle, 5.0 at most |
| An LED let out | five of six named, in 4 to 108 s, as the robot comes to look; first placed 1 to 24 cm off, from one place |
| Seven runs with the vine still | no LED wrongly taken to have moved; a new thing wrongly seen in two, for 4 to 10 s, and gone again: up to 68 cells at the end of the free-standing wall in 12_14_1725, 17 in 12_14_1739 |

## The runs of 2026-12-17 (`experiments.md`)

ccac alone, 6 LEDs on the Mega (version 2), no layout, phone overhead (the Mega's indicator LED is under a cover and out of
view: a video is timed by the robot's first move). Code 40c759a, from 12_17_1641 with Pause / Resume (this commit).
Firmware `plus` (one target), built 15:16:27 and flashed over Wi-Fi. Started from the PC with the settings of the page's presets.

| Run | Set | Vine | What | Outcome |
| --- | --- | --- | --- | --- |
| 12_17_1544 | A1, run 1 | out of the arena | pose check, LEDs dark, 600 s | Ran its time. Things seen again 10 s or more later lie 2 mm apart (median), no wall drawn twice. Wheels turned with the robot still twice (183, 576 s), freed itself. Not yet held against the video. |
| 12_17_1600 | A1, run 2 | out of the arena | the same, another start | Fails A1: at 377 to 381 s both wheels spun on the seam between the floor plates, the pose ran on about 18 cm, and from then on the map is laid about 20 cm off (the top wall twice). The robot found itself stuck only after 4.5 s, and nothing takes back what was claimed meanwhile. Expected with these robots: they are to be swapped. |
| 12_17_1634 | C2 | one LED out | growing vine | Not filmed: does not count. LED 0 read at 8 s; stopped at 318 s. |
| 12_17_1641 | C2, run 1 | grown by hand from outside the arena, at a pinch point; it grows straight | growing vine, LED 0 out at Start; for each LED: Pause (which lets the next LED out), grow, Resume | 1244 s, ended by the robot tilting against something 3 times. LEDs 1 to 4 named 19 to 36 s, and placed 34 to 40 s, after their pause (the growing included); LED 5 never seen (the tip against the far wall). Of 94 curves named, none another LED. The map moved about 12 cm at 526 s and again at 743 to 803 s, each time with the wheels spinning (dirty), so the whole run leaves LEDs 1 and 4 unplaced. What appeared was flagged from 31 s on, up to 471 cells. |
| 12_17_1809 | C4 | fully out | words, all LEDs from Start | Stopped at 2 min to see to the wheels. Does not count. |
| 12_17_1815 | C4 | fully out, straight, the tip off the wall | words, all LEDs from Start | Stopped by hand at 104 s: a wheel came off. The vine was not moved. All six LEDs placed by 44 s in one straight line, 15 to 16 cm apart; no wheel spin. |

**Pause / Resume** (Explore tab, `rrv2/explore/mission.py` `pause`): the robots stand where they are, everything else
carries on; with a growing vine part of the way out, Pause also lets the next LED out. Rehearsed with the pretend robot
(under 2 mm moved in pauses of 12 to 35 s, moving again 1 s after Resume) and used in 12_17_1641. Safari dropped clicks
on the button while the page redrew it five times a second: it is now redrawn only when it changes.

Not yet done: the videos of these runs; C4 with the vine moved; B; growth with the robot not paused (C3).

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
