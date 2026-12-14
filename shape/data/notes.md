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
| 11_23_1843 | ccac, start unknown | d27ed33 + per-start recording | `transmitter/continuous_codes` | Explore, 284 s, stopped by hand | 10 bright sharp events (rise 1076 to 12759 kcps/SPAD over the zone's background; walls going by rose 699 at most, gradually). No freeze for IR yet. |
| 11_23_1914 | ccac, start unknown | d27ed33 + freeze for IR | `transmitter/burst_codes` | Explore with freeze for IR, rise 850, 413 s, stopped by hand | 6 freezes (59, 150, 166, 183, 200, 333 s; held 35, 15, 15, 10, 10, 33 s); 4 the emitter, 2 not. |
| 11_23_1938 | ccac, start unknown | d27ed33 + freeze for IR, end on stop | `transmitter/burst_codes`, LED 0 (pin 2) a red LED | Explore with freeze for IR, rise 850, 482 s, stopped by hand | 10 freezes; 4 the emitter (58, 163, 239, 434 s; pulsing 27, 12, 26, 15 s), 6 not (3, 29, 41, 210, 221, 423 s; one pulse each, every LED dark). |
| 11_23_2137 | ccac, start unknown | d27ed33 + freeze for IR, end on stop | `transmitter/burst_codes`, LED 0 (pin 2) a red LED | Explore with freeze for IR, rise 1300, 18 s, stopped by hand (a false start; recorded to dust by mistake, moved here) | 1 freeze (1.2 s, one pulse): LED 2, the last bits of a burst. No video. |
| 11_23_2138 | ccac, start unknown | d27ed33 + freeze for IR, end on stop | `transmitter/burst_codes`, LED 0 (pin 2) a red LED | Explore with freeze for IR, rise 1300, 245 s, stopped by hand (recorded to dust by mistake, moved here) | 3 freezes, all the emitter, all LED 2: 18 and 104 s (pulsing 19 and 23 s), 217 s (one pulse, LED 2 swept past in a turn). |
| 11_23_2203 | 68b6 and ccac, starts unknown | d27ed33 + freeze for IR, end on stop | not noted | Explore with freeze for IR, rise 1300, 126 s, stopped by hand | After the spin neither robot was sent anywhere: the mission then waited for the maps to be joined (it no longer does), and they were only for part of the run. 1 freeze (68b6, 18 s, one pulse as it turned); no frame of the codes read. |
| 11_23_2206 | 68b6 and ccac, starts unknown | d27ed33 + freeze for IR, end on stop | not noted | Explore with freeze for IR, rise 1300, 159 s, stopped by hand | The maps were not joined, and both robots stood after the spin. 4 freezes: 68b6 twice on one pulse (14 and 44 s); ccac twice on LED 2 (44 and 143 s), 6 frames of its code read on sensor C. |
| 11_23_2220 | 68b6, start unknown | d27ed33 + freeze for IR, end on stop | not noted | Explore with freeze for IR, rise 1300, 11 s, stopped by hand | A false start: no freeze. |
| 11_23_2326 | 68b6 and ccac, starts unknown | d27ed33 + that night's changes, not committed | not noted | Explore with freeze for IR, rise 1300, 182 s, stopped by hand | Failed: the robots hardly moved (1 and 3 cm). The pose graph's solve took 81 s with the PC busy, the mission waited on it in the spin until 108 s, and from then each robot held the other for "peer localization uncertainty" (headings held unsure by 25 degrees). |
| 11_23_2349 | 68b6 and ccac, starts unknown | d27ed33 + that night's changes, not committed | not noted | Explore with freeze for IR, rise 1300, 318 s, stopped by hand | The maps were never joined. Both robots were frozen for IR most of the run (68b6 216 s, ccac 276 s). |
| 11_23_2356 | 68b6 and ccac, starts unknown | d27ed33 + that night's changes, not committed | not noted | Explore with freeze for IR, rise 1300, 123 s, stopped by hand | The maps were never joined. ccac was 83 s in its spin, frozen for IR for most of it. |
| 11_23_2358 | 68b6 and ccac, starts unknown | d27ed33 + that night's changes, not committed | not noted | Explore with freeze for IR, rise 1300, 132 s | ccac was disconnected from the start and never ran; 68b6 explored alone, and was stuck once (wheels turning, robot not). |
| 11_24_0001 | ccac, start unknown | d27ed33 + that night's changes, not committed | not noted | Explore with freeze for IR, rise 1300, 248 s, stopped by hand | One robot: explored, frozen for IR 34 s in all. |
| 11_24_0006 | ccac, start unknown | d27ed33 + that night's changes, not committed | not noted | Explore with freeze for IR, rise 1300, 124 s, stopped by hand | One robot: explored, frozen for IR 22 s in all. |

Each run has a phone video: `figures/<run>_video.mp4` is the video beside the map as it grew, the ambient IR of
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
is not committed: the captures record `d27ed33-dirty`. `analysis/freezes.py` and `rrv2/sensing/ir.py` `read_frames`,
named below, are part of it.

## The vine runs of 2026-12-14

ccac alone, placed with no start pose (each run's map has its own frame; 12_14_1658, 1725 and 1739 lie turned
against the others), code d8b1e5a (the tree's only change, `rrv2/emitters/verify_led.py`, does not run in a
mission). The vine, clear skin, in the maze; where it lay is not in the captures (every note is empty): the
phone videos of each run give it, and the robot's, to come. Emitter: the Mega (`transmitter/mega_emitter`) with
a chain of WS2811F boards on its USB 5 V, no separate supply; 7 checked with `verify_led.py`, one lost in setting
up, so 6 on the vine (LED n the n-th from the Mega). Figures: `figures/<run>_map.png` and `figures/raw_runs/`
(`dust/analysis/replay.py`), `figures/vine/<run>/` (`analysis/vine.py`, no layout).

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

## What the stand trials were to test, from these runs

The stand trials were built for emitters that pulse a period as their ID, with a logger timing the emitter's
edges. The runs above used the 15-bit codes instead, and settle most of what the stand was for
(`python shape/analysis/freezes.py shape/data/runs/<run>.jsonl`). No stand trial has been recorded. Left for
the stand: the bearing to an emitter against a measured place, at 5 cm and 10 cm (`shape/README.md`).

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
