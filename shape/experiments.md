# The next vine runs: conditions

What to run, under what conditions, and what each run has to show. `README.md` says how the emitter, the page and
the analysis work. The order below matters: each set rests on the one before it.

## Every run

- **Robot**: one Type A robot (ccac, as on 2026-12-14), charged, wheels and sensor windows wiped. The same robot for
  a whole set.
- **Arena**: the maze as on 2026-12-14, the floor seam taped, nothing moved within a set. Room lights as they are for
  the whole set; blinds down, no sun on the floor (sunlight is ambient IR).
- **Vine**: inflated, taped to the floor at both ends and once in the middle (it crept 1.5 cm during a run on
  2026-12-14). Six LEDs, LED 0 nearest the Mega, on the side the robot drives on.
- **Layout**: before the first run, Shape tab, template for 6 LEDs, then the distance of each LED along the vine, measured
  with a tape (`s_m`), and the tube's width. Leave `xy` null: the places come from the video, and nothing places by them.
- **Phone**: overhead, fixed, the whole arena and the Mega's indicator LED in view, filming from before Start to after
  STOP ALL. Do not touch it within a set. One still photo with the robot lifted out, at the start of each set.
- **The emitter** starts once a run and is left alone: if a scheme is stopped and played again in the middle of a run
  its clock starts over, and what is read after that does not fit what was read before.
- **Page**: pick the run under **vine experiment**, and write the vine's position and the firmware under **note**.
- A run counts when it lasted its time, the phone filmed all of it, and the page showed no "frames left out" or
  "has stopped".

## 0. The computer (no robot)

On the MacBook Air, once plugged in and once on battery, with the browser and everything else as in a run:

    python shape/analysis/live.py shape/data/runs/12_14_1739.jsonl.gz

It plays that run through the live code at the speed it happened, 7 minutes. **Pass**: it ends with "this computer
keeps up". If it does not: close other programs and plug in; if it still does not, run with **read the LEDs' words**
unticked, which turns the live LED placing off and leaves the capture whole for `vine.py`.

## 1. Nothing seen, nothing placed (2 runs)

| | |
| --- | --- |
| Setting | **dark for 120 s, then words**: explore, turn to each LED, read; LEDs dark until 120 s |
| Length | 300 s, then STOP ALL |
| Start | the alcove at the vine's base end, as the set route's start |
| Varies | nothing; repeat once |

**Pass**: no LED on the map, no "lights read" and no cells "seen only through the vine" before 120 s; the first LED
appears after 124 s at the earliest (a word is 3.9 s); every LED shown is one the phone video shows lit in front of the
robot beforehand. **If it fails**: stop, the runs after it mean nothing.

## 2. One target a zone or two (14 runs)

Two targets may let a zone report the clear skin and the wall behind it, where one target reports only the stronger.
It makes a ToF packet 1.9 kB instead of 1.2, and three sensors' reading about half of the sensor bus's time instead of
a third, so it must be shown to cost nothing first. ST's guide (UM2884) does not say how far apart two surfaces must be to count as two: 2a shows it.

Firmware: `pio run -e plus_ota -t upload ...` for one target, `pio run -e plus_two_ota -t upload ...` for two, from the
computer that has `include/robot_local.h`. Same robot, battery above half, LEDs dark. Do 2a for one target, then for
two; 2b in the order one, two, two, one, one, two, so that a battery running down is not taken for the firmware.

| Set | Setting | Where | Length | Runs |
| --- | --- | --- | --- | --- |
| 2a still | **standing still, LEDs dark** (by hand, nobody drives) | square on to a bare wall, the sensors at 0.3, 0.6 and 1.2 m from it; and square on to the middle of the vine from 0.3 m | 60 s each | 4 with each firmware |
| 2b moving | **set route, LEDs dark** | `routes/vine_pass.json` from its start | one lap | 3 with each firmware |

    python shape/analysis/targets.py <all 14 captures>

**Two targets are kept if**, against one target: frames a second are no lower than 9.8 a sensor; frames lost stay under
1%; the longest wait between frames is under 500 ms (a robot stops at that); usable ranges fall by no more than 1
point; the scatter grows by no more than 10%; and on the route the map's sharpness (`cells_per_1000`) and the distance
between views of one wall (`apart_mm`) stay within what the three runs of one firmware differ by.
**They are worth having if**, as well, facing the vine a second target is usable in a good share of the zones
(`second_percent`), and on the route fewer cells are seen only through the vine (`vine.py`, "let go").
Otherwise go back to one target for all that follows.

## 3. Explore and read, live (9 runs)

| | |
| --- | --- |
| Setting | **words: explore, turn to each LED and read it** |
| Length | 420 s, then STOP ALL |
| Vine positions | A: as on 2026-12-14. B: the same base, bent the other way. C: along the far wall, 15 cm or more off it |
| Runs | 3 in each position, the robot starting from a different place each time, within a position |

**Records**: when each LED was first placed and how far off (`history.csv`, against the video), LEDs placed of 6, lights
named wrongly, and whether the robot still planned sensibly with the vine in the map. **Pass**: no light named
wrongly; every LED called observed was lit in a robot's view first; 5 of 6 placed within 420 s; the middle error 5 cm
or less; the truth inside the 95% ellipse for 9 of 10. C is the hard one for the corridor: the wall behind is real and
near, and must come back once seen from the side.

## 4. The set route, one scheme against another (9 runs)

| | |
| --- | --- |
| Settings | **set route: words, 300 ms**, **words, 200 ms**, **15-bit frames, 500 ms** |
| Length | one lap |
| Vine | position A, not touched for all nine |
| Runs | 3 of each, in turn (300, 200, frames, 300, ...), not three in a row |

**Records**: LEDs named, named wrongly, and how long each took (`curves.csv`). Expected from the trials: words at 300 ms
names 5 to 6 of 6, the 15-bit frames none. **200 ms bits are taken only if** they name as many with none wrong.

## 5. Two robots and the LEDs (if there is time: 3 runs)

Two robots, start poses not entered, each put down where it can see at least two of the same LEDs, on different sides of
the room, **words, explore and read**. Two robots' maps were joined in the wrong place in the maze on 2026-11-23 and 24. Now, once both
have observed two of the same LEDs, the LEDs say where to look for the match, and the returns still have to bear it
out. **Records**: whether and when the maps join, and where (`leds` records in the capture, `move`). Tried on made-up
data only so far: a first look, with no pass mark.

## Afterwards

For each run: `python shape/analysis/vine.py <capture>`, then the LEDs' places from the video into
`data/truth/<run>.json` (`data/notes.md` says how), then `vine.py` again with `--reuse`.
