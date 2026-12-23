# The next vine runs: conditions

What to run, under what conditions, and what each run has to show. `README.md` says how the emitter, the page and
the analysis work; `data/notes.md` has what the runs so far showed. Each set rests on the one before it: one robot
must first hold a steady map, then place the LEDs of a vine lying still, then follow one that grows. A second robot
comes only after that.

What was settled on 2026-12-14 and 15 is not run again: nothing is placed before it is seen; two
targets a zone cost nothing and do not help; `words` is read without a mistake.

**No set course.** The robot does not hold a drawn course well enough to repeat one. It is not needed: the overhead video gives the robot's true
path whatever it drives, so every run is judged on its own (`analysis/overhead.py`). Flashing schemes are held
against each other on recorded paths instead (`analysis/schemes_trial.py`).

## Where things stand (2026-12-18, after the runs of 2026-12-17)

| Set | Done | Left |
| --- | --- | --- |
| A1 | run 1 passed (1.4 cm rms, 3.4 degrees); run 2 failed by one stall at 377 s | run 2 again, once the stall is dealt with |
| A2 | | both runs |
| B | | all four |
| C0, C1, C3 | | all |
| C2 | one run, filmed (12_17_1641): the growth is seen as new within seconds, mapped to the tip within 2 cm, LEDs 1 to 4 named and placed within 40 s; four stalls moved its map, after which walls were told as new and the placed LEDs jumped | two runs once the stall is dealt with |
| C4 | two starts on the new rubber, 114 and 104 s, neither reached the steer | both runs |
| W (new, below) | | all |

`data/notes.md`, "Against the videos (2026-12-18)", has the measurements behind this section and the next.

## Before the next run

In this order. The first three are what failed runs on 2026-12-17.

1. **The floor.** Every stall filmed so far (eight, on three days) is on the black tape or within 27 cm to its left
   (`figures/overhead/12_17/stalls.jpg`): three on the tape itself, crossing it or driving along it, and four in one patch of open
   floor about 33 cm below the top wall as the phone sees the arena, where the video shows nothing. Feel the tape's edges and that
   patch by hand for a step, a ridge or something sticky; a thinner tape, or none, is worth a run. Say in the run's note what it was.
2. **The stall in the pose.** A robot that stands with its wheels driving must be known to within a second, what its pose
   claimed meanwhile taken back, and "stuck" let go the moment it moves again. The IMU alone tells (`data/notes.md`); on replays
   that keeps 12_17_1600 within 1.9 cm rms to its end. To go into `rrv2/sensing/mapper.py`, with the range-ahead test, which
   was wrong eleven times in seventeen, kept only for a robot pressed against a wall, and with the travel taken back whichever test
   notices. Then a check with the robot: hold it back by hand for 3 s as it drives; the page says stuck within 1 s and the map does not move.
   The growing vine needs this more than anything of its own: in 12_17_1641 every false "new thing" and every jump of a placed LED
   came after a stall.
3. **The wheels.** The rubber seated so that the robot does not bounce and the wheel cannot work loose (it came off after
   97 s with no warning in the data). Then a caliper across each wheel over the rubber: the videos say it rolls 5% farther a
   turn than the bare wheel (about 65 mm for the profile's 62), and `wheel_diameter_m` of ccac in `rrv2/robots/profiles.py` has to
   say so while the rubber is on.
4. **The firmware.** The IMU is read 50 times a second, not 100, whenever the robot is told to stream within a second of
   starting up (both runs on rubber): `interval` in `firmware/src/imu_wt901.cpp` starts at 20 ms and should start at 10. One line, then flash.
5. **LED places that hold.** A placed LED must not flip between two places when the pose has jumped: what was seen of it while the
   pose was off has to move with the pose's correction, or be left out. And a first place from one standing place (9 to 10 cm off
   in two of four) is to be shown as rough, as a derived one is, until a second place has seen the LED.
6. Later, and only if runs still fail by it: a pose that is 10 cm or more off finding itself again (the walls move it 3 cm a check
   at most), and the gyro's bias in a run that never rests (10.7 degrees in 600 s in 12_17_1544, held by the walls; A2 has fewer walls).
7. **The vine by what returns, in the live map.** Each return's reflectance tells vine from wall, and the vine's returns come
   from the middle of the tube, not its skin (`data/notes.md`, 2026-12-22; `rrv2/sensing/vinebody.py`, so far only run afterwards by
   `analysis/body.py`). To go in, in this order: the map told which cells are vine, so that a wall drawn again by a pose that
   jumped is not shown as a new thing, and the walls the robot finds itself by leave the vine out; the robot kept a tube's
   half width off the centreline, where it now takes the vine's middle for its face; the LEDs looked for a tube's half width from
   the centreline, not within 5 cm of an occupied cell, and placed by bearings as well as by the chain. Then C2 again, and one
   run with the vine against a wall, which this does not find.

## W. The wheels: bare against rubber (5 runs, new)

Yesterday's two runs on rubber drove 2 m each, one bouncing and one losing a wheel, and neither crossed the patch where the
bare wheels stall: they show no gain, and could not have shown one.

| Set | Setting | What | Length | Runs |
| --- | --- | --- | --- | --- |
| W1 | **standing still, LEDs dark** (driven by hand, arrow keys) | across the stall patch, away from the top wall, 10 times, at full speed; back round the side each time | as long as it takes | 1 on bare wheels, 1 on rubber |
| W2 | **pose check: explore and keep moving, LEDs dark** | as A1, from the starts of 12_17_1544 and 12_17_1600 | 300 s | 2 on rubber |
| W3 | the same | one more on the bare wheels, the same day, the wheels wiped | 300 s | 1 |

W1 before item 1 above is done, if the floor is to be the test; after it, W1 says whether the floor is cured. All filmed.
Afterwards, with the runs on bare wheels after `--old`:

    python shape/analysis/wheels.py <rubber run> ... --old 12_17_1544 12_17_1600 <W3 run>

**Rubber is worth keeping if**, in both W2 runs: no stall (video or IMU); spread, short and sideways each at or under the bare
wheels' middle (3.8%, 4.8%, 1.7 cm a metre), and turning on the spot no less even than theirs (spread 11% or less, where
yesterday's rubber gave 17 and 20); shaking 2 deg/s or less; and in W1 fewer stalls than the bare wheels in the same ten crossings.
If the rubber only matches the bare wheels, the bare ones stay: they need no fitting and no change to the profile.

## Every run

- **Robot**: ccac, charged, wheels and sensor windows wiped. Set it down, then **leave it standing at least 10 s
  before Start**: that is when it learns its gyro's bias.
- **Arena**: nothing moved within a set but the vine where the set says so; the floor seam taped; blinds down.
- **Vine**: six LEDs, LED 0 nearest the base and the Mega, on the side the robot drives on.
- **Layout**: none, ever.
- **Phone**: overhead, fixed, the whole arena and the Mega's indicator LED in view, from before Start to after STOP ALL.
  It may stand elsewhere from one day to the next, but not move within a run. One still picture with the robot
  lifted out, at the start of each set.
- **Page**: pick the run under **vine experiment**; write the vine's position, and anything odd, under **note**.
- The emitter starts once a run and is left alone, but for letting LEDs out.
- A run counts when it lasted its time, the phone filmed all of it, and the page showed no "frames left out" or "has
  stopped".

## A. Does one robot's map hold still? (4 runs)

| Set | Setting | Where | Length | Runs |
| --- | --- | --- | --- | --- |
| A1 | **pose check: explore and keep moving, LEDs dark** | the arena, the vine taken out | 600 s | 2, from different starts (one passed on 2026-12-17: one to go) |
| A2 | the same | a larger space with a way round (a loop of 6 m or more), filmed from above if it can be | 600 s | 2 |

**Pass, A1**, in both runs: position within 3 cm rms of the video and no worse in the last minute than in the
first; heading within 6 degrees at the end; no wall drawn twice. (The replays of the eight filmed runs give 0.4 to 2.0 cm
and up to 3.8 degrees; 12_17_1544, the first run the pose was not set by, 1.4 cm and 3.4 degrees.) **A2** has the same marks where it is filmed. Where it is not, tape the start: the robot comes home
within 5 cm of the tape, and the loop's walls meet.

**If A1 fails**: look at `score.png`. Heading drifting off steadily is the gyro's bias, so stand longer before Start; a jump is
a wrong match to the walls, so send the capture. **If only A2 fails**, long bare walls are the likely cause: the vine work can go on in the
arena, and the larger space waits. A jump with the robot standing and its wheels driving is a stall:
`python shape/analysis/wheels.py <run>` lists them, by the video and by the IMU. Whether softer tyres help is set W.

## B. A vine lying still, elsewhere (4 runs)

| | |
| --- | --- |
| Setting | **words: explore, turn to each LED and read it** |
| Length | 420 s |
| Vine | inflated, taped at both ends and once in the middle. Position B: the same base, bent the other way. Position C: along the far wall, 15 cm or more off it |
| Runs | 2 in each position, from different starts |

**Pass**: no light named wrongly; 5 of 6 LEDs placed in 420 s; the middle error 4 cm or less, none over 10; the truth
inside the 95% ellipse for 9 in 10; position as in A. C is the hard one for what lies behind the vine: the wall is real
and near, and must come back once seen from the side.

## C. A vine that grows (9 runs and a bench check)

Growth has been tried on made-up runs only, so this set is where most can go wrong: do C0 and C1 in full before the rest.

**C0, the bench, no robot.** Light one LED while it is still inside the tail of the vine, behind 5, 15 and 30 cm of it,
and look with a phone; then do the same with ccac standing 30 cm off, on **standing still**. If its light shows through, LEDs still inside must
stay dark, which is what the page's **LEDs out of the tip** is for. If it does not, they can all flash from the start,
nobody needs to press anything, and C2 and C3 are run with all six let out.

| Set | Setting | What the vine does | Length | Runs |
| --- | --- | --- | --- | --- |
| C1 | **growing vine: robot standing still** | grows across the robot's view, 0.4 to 0.6 m off, all the way | until 30 s after it stops | 2 |
| C2 | **growing vine: explore and read** | nothing for 60 s; then grows 15 cm, until the next LED is out; stops; press **+**; 30 s; and again, to six LEDs | about 420 s | 3 |
| C3 | the same | nothing for 60 s; then grows without stopping; press **+** as each LED comes out | 420 s | 2 |
| C4 | the same, from a vine fully out and all six LEDs placed | the tip is steered, or pushed, aside by 20 cm or more, once, at about 240 s | 420 s | 2 |

Press **+** when the LED has come out of the tip, not before. Say the speed of growth in the note if it is known. In C4, keep hands
out of the robot's view as far as possible: they are mapped too. Stop the robot (STOP ALL) if the vine is about to pin it
against a wall: the guard stops it at what it sees ahead, not at what comes from the side.

| What is measured | How | Pass |
| --- | --- | --- |
| The map does not shift because the vine grows | `overhead.py score`, as in A | position as in A1 |
| Each light is named soon after it comes out (C1 as well) | `let_out.csv`: let out, named | within 15 s of the robot having it in view, none wrongly |
| New vine is seen as new, and soon | `changes.csv` against the video: from the robot facing it to the first cells flagged | within 10 s of the robot facing it |
| Nothing is seen as new that is not | `changes.csv` before 60 s, and away from the vine | none |
| An LED is placed soon after it comes out (C2, C3) | `let_out.csv`: let out, placed; `leds.csv`: how far off at the end | 4 of 6 placed within 60 s; at the end, 5 of 6 placed, 5 cm or less off in the middle |
| An LED once placed stays (C2, C3) | `history.csv`; "moved" in `vine.py`'s report | no LED said to have moved |
| A vine steered aside is followed (C4) | `leds.csv` against its last place; the old place free again on `map.png` | every LED that moved 10 cm or more found to have, and 6 cm or less off at the end |

In C1 the LEDs are not expected to be placed: from one place a robot has their bearings and only a rough range, and the page leaves
most of them out. C1 is there for what the map makes of the growth, and for the names.

In the made-up runs a steer that moved the outer LEDs by 5 to 12 cm was found; a smaller one may not be. An LED first placed from
one place can be 20 cm off until the robot has seen it from another, so its first place is not judged.

## D. Two robots

Only once A1 and A2 have passed in every run, and B in position B. Its conditions are written then. The LEDs are the likely way to join
two maps: each is named without a mistake, and looks the same from both sides of the vine.

## Order, if time is short

W1 on both wheel sets, W2 twice (a W2 run that passes A1's marks counts as A1's second run), then B in position B once, C0, C1 once, C2 twice, C4 once. W says
which wheels the rest is run on; the others say whether the LEDs are placed elsewhere than in position A, whether growth is
followed, and whether a steer is.

## Afterwards

For each run, with `<t>` where Start falls in the phone video, to half a second:

    python shape/analysis/overhead.py track <run> --video <phone video> --start <t>
    python shape/analysis/overhead.py score <run>
    python shape/analysis/wheels.py <run>
    python shape/analysis/growth.py <run>          # set C: needs the vine's outline over time in data/truth/<run>.json (`vine`)
    python shape/analysis/vine.py shape/data/runs/<run>.jsonl.gz
    python shape/analysis/video.py shape/data/runs/<run>.jsonl.gz --phone <phone video> --leds shape/figures/vine/<run>/history.csv

`track` says whether `<t>` was right, and what to put instead. Between `track` and `vine.py`, read the LED boards off
`data/truth/<run>_arena.jpg` into `leds_px` of `data/truth/<run>.json`. For set C add `--pictures` to `track`, with the seconds
after Start at which each LED had come out, and after the steer: `overhead.py` says how the places are then written.
Another place (A2) is another arena: give `track` a name for it, `--arena hall`, and about how many pixels of the video a metre is,
`--px-per-m 400`. If the walls of the old one are moved, give it a new name too.
