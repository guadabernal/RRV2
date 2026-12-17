# The next vine runs: conditions

What to run, under what conditions, and what each run has to show. `README.md` says how the emitter, the page and
the analysis work; `data/notes.md` has what the runs so far showed. Each set rests on the one before it: one robot
must first hold a steady map, then place the LEDs of a vine lying still, then follow one that grows. A second robot
comes only after that.

What was settled on 2026-12-14 and 15 is not run again: nothing is placed before it is seen; two
targets a zone cost nothing and do not help; `words` is read without a mistake.

**No set course.** The wheels slip too much to repeat one. It is not needed: the overhead video gives the robot's true
path whatever it drives, so every run is judged on its own (`analysis/overhead.py`). Flashing schemes are held
against each other on recorded paths instead (`analysis/schemes_trial.py`).

## Once, before the first run

1. The laptop: pull the code, and play one run through it, since finding the pose is more work than it was:
   `python shape/analysis/live.py shape/data/runs/12_14_1739.jsonl.gz` (7 minutes) must end with "this computer keeps up".
   `pip install opencv-python-headless` wherever the videos will be tracked.
2. ccac: the one-target firmware, `pio run -e plus_ota -t upload ...`. It carries the two-target build since 12_15_1803.
3. The Mega: `pio run -t upload` from `transmitter/mega_emitter` (version 2, which can keep LEDs dark that are still
   inside the vine). With the older one the page says so when an LED is let out.
4. A ruler on ccac: from the wheels' axle forward to its foremost edge. The CAD says 41.5 mm; the videos suggest about 10 mm
   more. If so, the outline in `rrv2/robots/profiles.py` is wrong for the guard.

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
| A1 | **pose check: explore and keep moving, LEDs dark** | the arena, the vine taken out | 600 s | 2, from different starts |
| A2 | the same | a larger space with a way round (a loop of 6 m or more), filmed from above if it can be | 600 s | 2 |

**Pass, A1**, in both runs: position within 3 cm rms of the video and no worse in the last minute than in the
first; heading within 6 degrees at the end; no wall drawn twice. (The replays of the eight filmed runs give 0.4 to 2.0 cm
and up to 3.8 degrees.) **A2** has the same marks where it is filmed. Where it is not, tape the start: the robot comes home
within 5 cm of the tape, and the loop's walls meet.

**If A1 fails**: look at `score.png`. Heading drifting off steadily is the gyro's bias, so stand longer before Start; a jump is
a wrong match to the walls, so send the capture. **If only A2 fails**, long bare walls are the likely cause: the vine work can go on in the
arena, and the larger space waits. Softer tyres are worth a run of A1 only if
`python dust/analysis/replay.py <capture>` says the wheels slipped over 15% of their travel.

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

A1 twice, B in position B once, C0, C1 once, C2 twice. Those six runs say whether the map holds, whether the LEDs are
placed elsewhere than in position A, and whether growth is followed.

## Afterwards

For each run, with `<t>` where Start falls in the phone video, to half a second:

    python shape/analysis/overhead.py track <run> --video <phone video> --start <t>
    python shape/analysis/overhead.py score <run>
    python shape/analysis/vine.py shape/data/runs/<run>.jsonl.gz
    python shape/analysis/video.py shape/data/runs/<run>.jsonl.gz --phone <phone video> --leds shape/figures/vine/<run>/history.csv

`track` says whether `<t>` was right, and what to put instead. Between `track` and `vine.py`, read the LED boards off
`data/truth/<run>_arena.jpg` into `leds_px` of `data/truth/<run>.json`. For set C add `--pictures` to `track`, with the seconds
after Start at which each LED had come out, and after the steer: `overhead.py` says how the places are then written.
Another place (A2) is another arena: give `track` a name for it, `--arena hall`, and about how many pixels of the video a metre is,
`--px-per-m 400`. If the walls of the old one are moved, give it a new name too.
