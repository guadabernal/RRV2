# Phase 3 plan: one map that holds together, in a larger space and with several robots

Written 2026-11-11, after the second Phase 2 maze run (`data/explore_20261111T214342Z.jsonl.gz`,
code `1906b3c`), and revised the same day for your answers (section 3). Nothing in this plan is
built. The scripts behind the numbers are in the
git-ignored `data/phase3/` (`run3_events.py`, `run3_drive.py`, `run3_map.py`, `align.py`,
`wall_angle.py`, `incidence.py`).

## 1. The run of 2026-11-11 (second): what it shows

One robot (`ccac`) explored the whole arena in 134 s, with no contact, no guard stop and no tilt.

| | Measured |
| --- | --- |
| Time | 134 s: spin 25 s (19%), driving 77 s (57%), standing to look 28 s (21%) |
| Floor found free | 1.11 m², all in one piece; 56% of it the robot came within 15 cm of, 16% it never came within 30 cm of (the east side, seen from across the arena) |
| Path | 2.81 m by the pose; the wheels turned 3.86 m, turns on the spot included |
| Slip left out of the pose | 63 mm, 2%: 22 mm of it in 40 s of turning on the spot, 8 mm in 3.0 m of driving on |
| Turning on the spot | Wheels turned 1.09 times what the IMU did (2.0 on the bad run, 1.03 to 1.12 on the first) |
| Speed | 61 mm/s where 60 was asked |
| Off the planned path | 8 mm median, 19 mm at the 90th percentile, 26 mm at worst (the plan allows 15) |
| Room to the walls | Never under 26 mm between the outline and the finished map's occupied cells; 74 mm median |
| Looks at doubts | Three, each recorded: one opened more ground, one stayed doubtful, one found nothing there and opened the way north |
| Map against itself | Things seen again lie 3 mm apart (median), 90% within 35 mm |
| End | `complete: false`: 37 frontier cells with no way to them. 33 lie along the east wall and its north corner, where the wall was seen only from across the arena and is drawn with holes; 4 are inside, by the north room's wall end |

What changed since the run that gave up after 0.27 m: eased wheel speeds, slip left out of the
pose, the robot's real outline, stricter evidence, and looks that have to see. Which of those
did the work cannot be told from one run, and this run was on a day the wheels gripped.

What the run did not test: a real thin thing standing in an opening, a floor edge, a tight
opening (under about 18 cm), a push, and anything with two robots.

### Still wrong in this run

- **35 s spent changing its mind.** Between 59 and 93 s the plan gave "doubt moved on" seven
  times: the gate it was sent to look at moved by a few cells as the map filled in, and the robot
  drove back west across the arena for a look. A quarter of the mission.
- **Walls drawn twice where they were first seen at a slant.** The west wall and the north-west
  wall each have a second, tilted trace 2 to 4 cm inside the true one (section 2.2). The map shows
  them as bands of suspect cells along the wall.
- **Far walls are thin evidence.** 100 of the 749 occupied cells were never seen from nearer than
  0.5 m; the east wall is mostly suspect.
- **The east wall was left with holes.** The 37 cells the run ended on are free cells beside
  gaps in a wall the robot never went near. They count as "no way to them" because no robot fits
  beside a wall, so nothing sends the robot to look. The report is honest, and the wall is unfinished.

## 2. Findings that shape the next phase

### 2.1 On a good floor the pose needs no help

Things seen again 3 mm apart over 2.8 m and 2000° of turning. Any correction from the map must
first do no harm here: the scan matcher removed in Phase 2 made exactly this kind of pose worse.

### 2.2 A wall seen at a slant reads short

Each clean return that landed on one of four walls was compared with where its zone's centre
line meets the wall's line, the line taken from near, square-on views (21,578 returns):

| Slant (0° is square on) | Returns | Range read, less the true range | As a share of the range |
| --- | --- | --- | --- |
| 0 to 20° | 10,368 | 0 mm | +0.2% |
| 20 to 40° | 7,617 | 0 mm | -0.1% |
| 40 to 55° | 2,512 | -3 mm | -1.1% |
| 55 to 65° | 723 | -22 mm | -7.6% |
| 65 to 75° | 336 | -58 mm | -17.3% |

Up to 40° the range is right within 4 to 9 mm (one standard deviation) out to 0.5 m. Beyond 55°
the sensor reports about the near edge of its zone, not the middle: a zone is 5.6° wide, and at
60° the near edge of its patch of wall is 7.6% nearer than the centre, at 75° 16% nearer, which is
what was measured. So a wall seen from one spot bends toward the robot at its far ends: the west
wall was drawn 7° off during the spin and 0.4° off when the robot later drove along it. These
returns are not flagged doubtful: the wall slopes smoothly across the zones, which the doubt test
allows on purpose. Only about 5% of wall returns are beyond 55°, and a matcher would try to fit
them.

Added while building Stage 0: the slant is not the whole of the second trace. Taken apart, the
returns from after the spin show the table above (nothing up to 55°, 6% short at 55 to 65°, 15%
at 65 to 75°). The returns from the spin itself read 5% short already at 40 to 55°, from only
15 cm away, where the slant alone gives nothing. During the spin the robot's centre wanders:
when one wheel grips and the other slips the robot turns about the gripping wheel, and the pose,
which takes "no travel" when the wheels disagree in a turn, stands still. Two centimetres of
that over the spin bends a near wall as measured. So the frames of a spin are placed up to a
couple of centimetres off, and that, more than the slant, drew the west wall twice. It is one
more thing the matching of Stage 2 has to put right, and a reason not to trust the spin's
frames more than others'.

### 2.3 Heading: good to a few degrees, and this run cannot say better

Later views fitted against the first 30 s sit best when turned by 0.5 to 3.6° (`align.py`). Part of that is the slant error in the first 30 s (the spin sees every far
wall at a slant), part may be heading drift (earlier captures gave about 5° per 1000° turned),
and part may be walls that are not square to each other. The walls themselves disagree: the middle
wall reads 3° different between early and late views, the north-west wall within 1° between its
two later sets. It needs a test with a known
answer (section 5, test 1).

### 2.4 Pieces of a map can be put together from what they show, given enough in common

One run was cut by time into two pieces, as if each were another robot's map. The second piece
was moved by a random amount (up to 12 cm and 15°) and then found again by sliding its clean
returns over the first piece's (a likelihood field on a 1 cm grid, searched coarse to fine):

| Pieces (run of 2026-11-11, second) | Second piece lying on the first | Found again, median | Wrong (over 3 cm or 3°) |
| --- | --- | --- | --- |
| The spin / the next 34 s | 71% | 4 mm, 0.4° | 0 of 6 |
| First half / second half | 53% | 18 mm, 0.3° | 0 of 6 |
| The spin / the last 40 s | 30% | 31 mm, 1.7° | 5 of 6, one by 32 cm |
| 30 to 70 s / 90 to 134 s | 16% | 35 mm, 1.3° | 6 of 6 |

With a start known as well as a taped mark gives it (moves up to 3 cm and 5°, the search kept
to 8 cm and 10°), the gross failures go: every piece is found within 4 to 35 mm. But with a third
or less in common the answer is still 3 cm off, no better than the tape itself. So a taped start
is as good as a match until the robots share about half of what they see; after that the match
is better.

With half the piece in common it works to about a centimetre and half a degree. With a third or
less it fails, and the score does not say so clearly: the best place beats the next best by only
0.02 to 0.11. An arena of straight walls at right angles looks alike in many places. So content
alone cannot be trusted to place a robot: it needs a starting guess, a measure of how much the
pieces share, and a second opinion before it is believed.

### 2.5 Over a longer stretch, the map does see slip the wheels cannot

On the bad run (2026-11-11, first), 15 s of views fitted against the spin sit best moved back
19 mm and 12 mm and turned 2.4°, and the fit rises from 0.55 to 0.89. That is the 2 cm the wheels
over-read. The check tried in section 11.3 of `phase2_plan.md` failed because 4 cm of travel is
too short a stretch; a stretch of 10 to 15 s is long enough. On the good run the same fit moves
things 5 mm and changes nothing (0.99 to 0.99).

### 2.6 What two robots would do with today's code

Read from the code, not run:

- Each robot's map starts at the pose the operator typed, taken as exact. The shared map is the
  robots' evidence added up.
- A start pose wrong by 5 cm or 5° draws every wall twice. The planner then sees thick or
  suspect walls and narrower openings, which is the failure of the first Phase 2 run again.
- A robot leaves out returns within its radius plus 3 cm of where it believes another robot is.
  With a pose error over 3 cm, each robot maps the other as a thing, and the guard treats it as one.
- Only `ccac` is calibrated. `68b6` and `f0b2` have placeholder signs and mounts.

### 2.7 What a larger space costs today's code

Measured on made-up corridors 2 m wide (`data/phase3/scale.py`):

| Space | Map memory per robot | Planning costs, each robot, each half second |
| --- | --- | --- |
| This arena, 1.2 m | 2 MB | under 0.01 s |
| 10 m of corridor | 38 MB | 0.95 s |
| 30 m of corridor | 298 MB | 13 s |

And one hard limit: the map is a fixed square 8 m across, centred on the start. Anything a
robot sees more than 4 m from where it began is dropped without a word. So a hallway cannot be
explored today, whatever the robot does: the map has to grow as the robot goes, and the planner
has to stop working out costs to everywhere at full detail.

What a hallway does to the sensing is not known. The map takes returns out to 1.2 m, so in the
middle of a hallway 2.5 m wide the robot would see neither wall. A long straight wall fixes the
robot's place across the hallway and its heading, and says nothing about how far along it is.
The floor there has behaved differently from the maze's before. One recording driven by hand
would answer most of this (section 5).

## 3. Your answers, and what they change

| Answer | What it changes |
| --- | --- |
| The maze is about 4 cells of 30 cm across at its longest; the last map's layout was right | The map's walls are 1.21 m and 1.24 m apart, face to face: no error of scale shows. Nothing else is taken from this, and the code still knows nothing of it |
| Which robot is second is undetermined, and not the priority | Work that needs a second robot moves to the end. Until then two runs of `ccac` from two taped marks stand in for two robots: the same matching problem, without the robots seeing each other |
| Start spots can be taped; placing is good to 1 to 3 cm | Start poses are believed to 3 cm, and, as an assumption until measured, 5° (2.4: that is tight enough that a wrong match cannot move a robot far) |
| The heading test can be part of the next physical tests | Stage 0 adds "go home when done", so every run ends on its start mark and gives the test for free |
| The space stays this size for testing, but it must work in a larger one, real hallways, for a demo | The largest change. One robot's map holding together over a long path, and the map and planner growing with the space (2.7), come before anything with two robots |
| An obstruction can be put in an opening in the next tests | Listed in section 5 |

## 4. The plan

The same machinery serves both aims: stretches of path that can be matched to each other and
moved. One robot needs it to keep a long path straight; several robots need it to agree. So it
is built once, for one robot first.

### Method choices

| Choice | Options | Taken | Why |
| --- | --- | --- | --- |
| How two pieces are matched | ICP on points (what NanoSLAM and the nano-drone swarm work use with this sensor); a search over a likelihood field (Olson's correlative matching, Cartographer's scan-to-submap); features on the grid; Hough lines | Search over a likelihood field of clean returns | ICP needs a close start and gives one answer with no account of how sure it is. The search gives the whole score surface: how sharp the best place is in each direction, and how far ahead of the next best. 2.4 shows both are needed. It matches points to points, so unknown cells earn nothing, which was the old matcher's fault |
| What is matched | Single frames; stretches of path | Stretches of about 10 to 15 s or 0.3 m (a submap) | A frame is 3 sensors of 8 zones across. 2.5: 4 cm is too short, 15 s is enough |
| What moves when a correction comes | Every frame's pose; one pose per submap | One pose per submap; frames keep their odometry inside it | The map is already rebuildable from its log with poses (`rebuild()`); odometry is good within a stretch (2.1) |
| How corrections are combined | Apply each as it comes; a pose graph | A pose graph over submap poses, solved in numpy | Corrections from different places must agree; a graph is how that is checked. Tens to hundreds of nodes: no library needed |
| Which matches to believe | Every one over a score; robust kernels; pairwise consistency (PCM) | A match needs enough in common (half), a clear lead, and sharpness in the direction it is used in; between robots, also agreement with a second match or with the taped start; Huber weights in the solve | 2.4: bad matches look almost as good as good ones. PCM is the idea of asking matches to agree with each other; with tens of matches the simple pairwise check is enough |
| A wall that fixes only one direction | Refuse the match; use it in the direction it fixes | Use it across the wall and for heading, not along | A hallway is mostly this (2.7). Along the hallway the wheels and the IMU carry the pose until something crosses it: a door frame, a corner, the end |
| The map in a large space | One big array; tiles made as needed | Tiles of about 2 m, made when first seen; a correction redoes only the tiles its submaps touch | 2.7: memory and the hard 8 m limit |
| Planning in a large space | Costs to everywhere at 2 cm, as now; full detail near the robot and a coarser grid beyond; a compiled shortest-path routine | scipy's shortest paths and distance transform on the 2 cm grid, worked out again only when the map or the robot's place has changed enough to matter | 2.7: 13 s at 30 m with the numpy loop. You chose scipy (2026-11-11): one grid and one call, in place of a second, coarser planner to keep in step with the first. `explore/` then needs scipy as well as numpy |
| Start poses | Unknown; typed and exact; typed and uncertain | Taped, believed to 3 cm and 5° | Your answer, and 2.4 |

Reported accuracy elsewhere, for scale: NanoSLAM reports 4.5 cm mapping accuracy with four of
these sensors on one drone; the swarm work reports 12 cm with up to four drones. This robot's
odometry alone is at 3 mm against itself over one small arena, so the bar is not accuracy in the
arena but holding it over a long path, agreement between robots, and never making a good pose worse.

### Stage 0. Fix what this run showed, and add going home (built 2026-11-11)

| Change | As built | Checked |
| --- | --- | --- |
| Slant | Each return's slant is worked out from the zones either side of it. Beyond 50° it is marked on the cloud (`Cloud.slant`). **It is not made doubtful, which the plan had said.** Tried as doubt, every far wall became something to go and look at: the harness maze took 155 to 185 s where it takes 100, and the map of the real run hardly changed (the second traces come mostly from the spin, 2.2). A slanted return is still a thing in the way, drawn a little near; a nearer view corrects it. The mark is for Stage 2, which must not fit to these | On this run's walls the mark catches 71% of returns beyond 55° (52% of those taken while driving), 23% between 40 and 55°, 2% below 40°. 10% of all returns are marked. Maps of the three recorded runs are unchanged, cell for cell |
| Looks | A look once begun is finished: the robot carries on to the thing it was sent to look at while that thing is still in the map, though the gate may have hopped to a neighbour. (The plan's wording, "while any gate lies within 10 cm", would not have caught hops of 15 cm, which is what the run had.) | On the recording, at 4 of the 7 moments the robot was turned away from a look the thing was still there, among them the two that cost most: at 58.6 s it was 4 cm from its spot when sent across the arena |
| Holes in far walls | Frontier no robot could stand near, at least two robot widths of it, gets one look from nearby like a gate, and one look serves the holes within 25 cm | Harness: the 26 cm opening now ends `complete` where it ended with 14 to 28 cells "no way to them". Shorter stretches are left and reported, as before |
| Going home | When nothing is left the robots drive back to their start poses (within 2 cm) and turn to their start headings (within 3°), over ground that is clear or that they have driven before. The last record carries, per robot, the pose it believes it ended at and how far that is from its start | Harness, slipping wheels, 14 runs: home every time, by its own pose 11 to 19 mm and 0.8 to 1.9° from the start, truly 9 to 31 mm, no contact. Without "ground it has driven before" two of six maze runs could not get home: the slipped pose had drawn the way back too narrow |
| What made a map | The saved map carries the capture, the mission, the code that recorded it, the code that replayed it, each robot's calibration version and the map's settings; the report prints both codes | Fields present |

Harness times with all of it: the maze 98 to 105 s with going home (76 to 96 s before, without);
openings and odd shapes 58 to 75 s. No contact in any run. A real thin thing in an opening is
still left alone and reported.

Not done from this stage: nothing. Found and left for Stage 2: the spin's wandering centre (2.2).

### Stage 0b. Wheels that turn while the robot does not (built 2026-11-12, after the first home-and-heading attempt)

The attempt (`data/explore_20261112T025916Z.jsonl.gz`, code `d8a9862`) explored normally for
174 s and then stood nearly still for 130 s with its wheels turning, before giving up. Nothing
was wrong with the robot: driven from the test page straight afterwards it moved without trouble.
My first reading, that it had hung on something low, was a guess from the lean and is withdrawn:
the recording cannot show why the robot stopped moving at 174 s, and it does show what the
software then did.

| When | What the recording shows |
| --- | --- |
| 0 to 40 s | The spin: the wheels turned 773° and the robot 380°, with stretches of 2 s in which the wheels turned and the robot did not. Turns on the spot at the 12.5 mm/s per wheel the mission asks for were weak from the first second |
| 40 to 166 s | Explored as on the run before: six looks, each finished; 30 s of it spent waiting after a look that no view reached |
| 174.2 s | Driving an arc with both wheels turning as asked (61 and 30 mm/s), the robot stopped advancing: the range to the wall ahead stopped at 26.0 cm. Why is not in the data. The pose went on |
| 175.4 to 219 s | Because the pose went on and the heading did not, the path was now more than 45° off, so the follower asked for a turn on the spot; a moment later it was under 45° and asked for an arc; then over again. 18 times in 47 s. Each change reversed the right wheel. That wheel, started or reversed, stands still for 0.5 to 1 s: the speed loop starts it at 10% power and it needs about 20%. So it stood still most of the time, the left wheel alone ran 1.14 m, and one wheel alone did not turn the robot |
| 219 to 304 s | Three tries at turning to face a target at 12.5 mm/s per wheel. Both wheels turned; the robot turned 20° and no more. Then "could not turn to face the target, 3 times in a row" |
| After | From the test page, 2 s each way at about 25 mm/s per wheel: the robot turned 80° and 87° |

Three faults in the software, then, whatever stopped the robot at 174 s:

1. The follower flips between turning on the spot and driving an arc when the heading hovers at
   its one threshold, and each flip costs the right wheel a second.
2. Turns on the spot are asked for as wheel speeds and never checked against the turn the IMU
   sees. At 12.5 mm/s per wheel the robot barely turned that day; at 25 it turned.
3. Nothing noticed that the wheels were turning and the robot was not, for 130 s, and the pose
   went 14 cm on meanwhile and bent the map.

| Built | How | Checked |
| --- | --- | --- |
| A turn on the spot is carried through | It starts when the path is more than 45° off and goes on until it is within 25° | Harness below |
| Turns on the spot driven by the IMU | The rate is asked for as before (0.5 rad/s). While the robot turns at under 0.7 of it, the wheels are driven faster, up to 2.5 times (31 mm/s per wheel); when it turns faster than asked, slower again | Harness below. On a floor that grips nothing changes |
| Stuck, seen in a turn | Over 3 s the wheels claim at least 30° of turn and the IMU saw under a fifth of it | On this run it holds from 176 s. On the slippery run of 2026-11-11 it shows for half a second once outside the spin; on the two good runs never |
| Stuck, seen driving on | Over 2 s with under 10° of turn the wheels claim at least 4 cm forward, and the range to something within 40 cm straight ahead holds still | On this run it shows at 175.9 s, 1.7 s after the robot stopped. Never on the good runs or the wall drives. With nothing within 40 cm ahead it cannot tell |
| The pose while stuck | It stands still (taking back what it had advanced was tried and removed, Stage 0c) | Harness |
| What the robot does | In `follow` and `look` it stops, backs out as from a contact, and plans again; three times running and it stops and says "the wheels turn and the robot does not". In the spin it carries on | Harness |

Harness, each on the maze with three or more seeds:

| Model | Before these changes | With them |
| --- | --- | --- |
| Wheels as traced on this run: the right wheel stands still for a second when started slowly or reversed; a slow turn on the spot turns the robot at a third of what the wheels do, a faster one at 0.7; one wheel alone does not move it | 173 to 235 s, "could not turn to face the target" once or twice a run, never home | 138 to 164 s, home every time, the pose within 3 mm of the truth |
| Wheels that only slip now and then, as before | 98 to 105 s | 106 to 132 s: turns on the spot now run on to 25° |
| A spot where forward and turning wheels spin and backing frees the robot | The run of 2026-11-12: 130 s | Stuck is seen within 2 to 3 s each time; the robot backs out and tries again; the mission ends by itself |

No contact and no false "stuck" in any of the ordinary scenarios (14 runs).

Not done: the 30 s wait after a look that no view reached; a robot that stops advancing in the
open while driving straight, with nothing within 40 cm ahead; and the right wheel's slow start,
which is the firmware's speed loop (one minimum power for both wheels, 10%, where the right wheel
needs about 20%): a per-wheel minimum, or a short kick when a wheel starts, would shorten every
start and every turn. That cannot be tested from here.

### Stage 0c. A pose that follows what the robot sees (built 2026-11-16)

The requirement, as you put it: the code has to be robust to physical oddities. When the wheels
slip the place has to come from how the points change and from the IMU, and a small rock under a
wheel must not throw the robot. This brings the core of Stage 2 forward in a small form.

| Built | How |
| --- | --- |
| The pose checked against the points | Twice a second, while driving on, the clean returns of the last 2 s (within 0.8 m, not slanted) are slid over the places where older clean returns fell (a 1 cm grid, a likelihood field). If they fit clearly better up to 4 cm off, and no farther than the wheels turned, the pose is moved 0.4 of the way. Heading is the IMU's. Where the fit is the same along a direction (a wall alongside), nothing moves along it. No check while turning |
| A bump is not a contact | A tilt over 4° that passes within 0.6 s is a wheel going over something. The robot drives on. A tilt that lasts is a contact, as before |
| Finding its place after a tilt | While tilted the pose stands still and frames are set aside, as before. Once level, the pose is looked for up to 15 cm ahead of where it stood (as far as the wheels turned meanwhile), and when found, the room the planner had been told to add for a lost pose is given back. Before, every tilt cost that room for the rest of the run |
| Taken out | The "pose put back" step of Stage 0b's forward check: one false verdict in the harness moved the pose 10 cm. The check still says stuck; the pose is no longer moved by it |

| Checked | Without | With |
| --- | --- | --- |
| Seven recordings: how sharp the map is, how far apart things seen again lie | | The same within 1.5 cells per 1000 points and 1 mm on every one; 2 to 26 small moves a run. No harm, and no clear gain on runs where little slipped |
| The failed run of 2026-11-12: 90% of things seen again within | 53 mm | 42 mm |
| Harness: both wheels slipping alike by 40% across the middle of the maze (3 seeds): the pose at its worst | 149 to 167 mm off | 118 to 129 mm off |
| Harness: three small rocks on the way, driven over without backing out (3 seeds) | 4 cm of lost-pose room left for good, and less of the maze explored in one run | The room given back; home in all three; the pose ends 35 to 58 mm off |
| Harness: ordinary runs (maze 3 seeds, openings, rod, odd shapes) | | As before: no contact, no false stuck, the pose within 4 to 20 mm at the end |

What it does not do, measured:

- **It is gentle on purpose.** Moving the pose all the way on a strong fit, or checking against
  older returns, each made the recorded maps or the harness worse. At 0.4 of 4 cm twice a second
  it follows slip of up to about 2 cm a second; a robot standing still with its wheels driving
  straight runs on faster than that.
- **A robot that stops advancing in the open, driving straight, is still not caught** until it is
  asked to turn (harness: the pose ends 15 to 44 cm off after 16 to 26 s of that). Nothing it sees
  changes, and in a corridor nothing would change if it were moving either. Only something that
  measures travel without the wheels could tell the two apart.
- **Turns.** The centre wanders in a turn on the spot (2.2) and the check is off then.
- A rock still costs a centimetre or two each time.

### Stage 0d. What the first runs on Stage 0c showed (built 2026-11-17)

Two runs on 2026-11-16, one robot each (`robots.md`). `68b6` explored the whole arena and came
home in 143 s. `ccac` went home after 82 s with the east half unseen: "113 frontier cells behind
something doubtful, looked at 2 times". A third attempt ended 16 s in on "encoder data stale".

| Found | Fixed |
| --- | --- |
| The doubt was the floor. A return is drawn at the middle of its zone, and a zone is a tenth of its range high. The row that looks nearly level returned from a low rise in the floor 20 to 35 cm away; drawn 20 to 27 mm up, over the 20 mm that makes a return a thing, though the zone reaches down to 1 cm there. From that distance nothing sees through those cells, so the line stayed | A return is a thing only when the whole of its zone at that range is above 2 cm; otherwise it is the floor or something too low to tell from it (`analysis/cloud.py` `kinds`) |
| A look that had opened up ground was counted as failed later, when new doubt took the ground away again: every look was judged afresh at every tick | Once a look has opened up ground it is never counted against the gate again |
| The second look was taken from the spot of the first, 12° apart: the first had opened ground, so it set no side to keep away from | The next look keeps 25° from every look the gate has had, whatever they showed; with no other side to stand on, the robot stands at most 0.7 of the distance |
| Looks were taken from as far as allowed, 25 cm: the cheapest spot is the farthest. `68b6` met the same line of doubt and got through only because its next spot happened to be 8 cm nearer | A spot 10 to 15 cm from the gate is taken where there is one |
| A link that stalls for a second ended the mission | The robot stands still and waits up to 5 s for data, then carries on where it was |
| `68b6`'s track was the CAD's 48.4 mm; its turns say 50.3 to 51.1 mm where nothing slipped | 50 mm in its profile |

| Checked | Before | After |
| --- | --- | --- |
| `ccac`'s recording, replayed: what the planner had at 80 s, when it gave up | 479 cells in reach, no frontier in reach, 113 frontier cells behind the doubt | 839 cells in reach, 81 frontier cells in reach, no doubt in the way |
| Nine recordings replayed: the maps | | Walls as before: 0 to 3% fewer occupied cells, 8 to 16% fewer returns (the low ones). Things seen again: the median as before on seven (3 to 6 mm) and 7 to 8 mm farther on the two poorest early ones; the 90% mark within 2 mm on five, 3 to 8 mm farther on four |
| Harness, a 1.5 cm rise across the only opening (6 seeds) | The opening closed in all 6: 6600 cm2 known | Through in all 6: 6950 cm2 |
| Harness, the same rise across an opening of the maze (6 seeds) | 3 of 6 left a third of the maze unseen | All 6 explored it all |
| Harness, the link silent for 1 s three times (2 seeds) | Stopped at the first, 8 s in | Finished both; silent for 8 s, it stops after 5 as meant |
| Harness, the plain maze (6 seeds) | 116 s, 6265 cm2 | 126 s, 6245 cm2: the nearer look spots cost about 10 s (115 s without them) |
| Harness, a narrow opening and a rod in an opening (6 seeds each): frontier cells left behind a doubt | 87 and 56 | 40 and 38 |
| Harness, the other cases (odd shapes, wide opening, slip, rocks, sticky wheel) | | As before; no contact in any of 51 runs |

What this costs, and what is still open:

- **Low things are seen later.** A thing between 2 cm and the sensors' height (3.4 cm) is now a
  thing only from within about 14 cm; from farther it reads as floor. The guard still stops for
  it, since it looks 4 cm ahead. A thing under 2 cm was never seen, and the robot has to get over
  it or notice it is stuck.
- `68b6` on the lifted floor swung round twice with one wheel spinning, 7 s, and no check fired:
  the wheels' turn and the IMU's disagreed in sign for under a second each time.
- The check on the range ahead still says "stuck" falsely now and then in the harness (twice in
  one of 51 runs): the robot backs out and tries again.
- In the harness's patch where both wheels slip by 40%, the robot does not get home, before or
  after (the pose is off by up to 10 cm there): Stage 2's matching is what that needs.
- Not run on a robot.

### Stage 1. The next set of physical tests (your time; no code beyond Stage 0)

Section 5. These recordings are what Stages 2 to 4 are built and checked on.

### Stage 2. Submaps and matching, on recordings only (4 days)

- **Submaps.** A robot's log is cut into stretches: closed after 0.3 m of travel or 15 s,
  whichever comes first (to be tuned on the recordings). Each has one pose correction, nothing to
  begin with.
- **Matching.** A submap's clean, unslanted returns against those of the same robot's older
  submaps nearby (it has come back to somewhere), or against another run's. The search covers
  what the poses' uncertainty allows. It returns the best move, how sharp the score is along and
  across, how much the two have in common, and the lead over the next best place.
- **Believing a match.** Half in common, a clear lead, and used only in the directions it is
  sharp in. Otherwise it is recorded and not used.

| Check, all offline | Pass |
| --- | --- |
| Good runs (2026-11-10 maze, 2026-11-11 second) | Accepted matches move nothing by more than 5 mm or 0.5°; things seen again stay 3 to 5 mm apart |
| Bad run (2026-11-11 first) | The 2 cm over-read is found; things seen again improve on 7 mm |
| Cut-and-move test of 2.4, on every recording | No wrong move accepted at any amount in common; right moves accepted from half in common upward |
| Two runs from two taped marks (Stage 1) | The two maps brought within 1 cm and 1° where they share half; left at the taped poses where they do not |
| The hallway recording (Stage 1) | Out and back along the same wall: the two passes drawn as one wall, and the end pose within what the ruler says |

### Stage 3. The pose graph (3 days)

- Nodes: each submap's pose.
- Links: odometry between neighbouring submaps, looser the more the robot turned on the spot and
  the more slip was left out; the first submap to its taped start, to 3 cm and 5°; accepted
  matches, each as tight as its score was sharp in each direction.
- When the solve moves any submap by more than half a cell or half a degree, the map is redone
  from its log where those submaps touch it, in the background.
- When the robot's own pose is corrected under it, its path is planned again from the new pose,
  and the correction is recorded.

Checks: the solve reproduces a made-up graph exactly; with no matches the map is the same as
today, cell for cell; the Stage 2 checks hold with the graph in the loop; a wrong match fed in
on purpose is outvoted.

### Stage 4. A larger space (4 days)

- The map in tiles, made as the robot goes (no edge to fall off).
- Planning costs from scipy's shortest paths, and the room at each cell from its distance
  transform; worked out again only when the map or the robot's place has changed enough to matter.
- The page draws what is near the robot at full detail and the rest small.
- Whatever the hallway recording shows the sensing needs: most likely a longer range for walls
  than for floor, and looks spaced by what the robot can see, not by a fixed distance.

| Check | Pass |
| --- | --- |
| Harness: a 30 m corridor with side rooms | Explored to the end and back; planning under 0.2 s a round; memory under 100 MB |
| This arena, replayed | The same map and the same plans as before the change |
| The hallway recording replayed through the live path | Keeps up with the recording's own pace |

### Stage 5. Finding the pose again (2 days)

After a tilt (pushed, or stuck against something) the pose is unsure by what the wheels turned
meanwhile. Once free the robot turns on the spot, the view is matched against the map with a
search as wide as that uncertainty, and the result goes into the graph like any other match. No
match: it says so, and keeps what it sees apart from the map until one comes.

### Stage 6. Several robots (3 days, then a second robot)

Built and checked first on two runs of one robot, then run live when a second robot is settled
and calibrated.

- Each robot's first submap is tied to its taped start. A match between two robots moves the
  graph only once a second match, or the taped starts, agree with it.
- Until a robot is tied to another by an accepted match, **its own map decides where it may
  drive**, and the others' maps only say what is already explored. After that the shared map
  decides both. This keeps a badly placed robot from closing an opening or opening a wall.
- The margin a robot keeps from another grows with how unsure their relative pose is; cells
  under where another robot stands are cleared as its own are.
- The page shows, per robot: aligned or not, the last correction, and how sure.

### Stage 7. Robot tests

| Test | Pass |
| --- | --- |
| The arena, one robot, going home | Ends within 2 cm and 3° of its tape, by the ruler; the pose it reports agrees with the ruler within 1 cm |
| A hallway, one robot | 10 m out and back, no contact; walls drawn once; home within 5 cm |
| The same on a floor where the wheels slip | Home within 5 cm, where today's code would be off by the slip |
| A robot pushed 10 cm mid-run | Finds its pose again or says it is lost; the map is not damaged |
| Two robots, taped starts | Whole arena, no contact with walls or each other, shared walls drawn once (within 10 mm), faster than one robot alone |
| One robot started 10 cm and 15° off its tape | Corrected before the others rely on its map, or kept apart with the page saying why. Never a wall drawn twice in the shared map |

### Not in this phase

Choosing where robots go by each other's views (Phase 4); robots ranging on each other as a
measurement; Type B; going slowly into tight openings and the cliff rule, unless section 5's
tests show they are needed.

### Order and days

| Order | Stage | Days | Needs from the robot |
| --- | --- | --- | --- |
| 1 | 0 Fixes and going home | done | Nothing new |
| 2 | 1 Physical tests | yours | Section 5 |
| 3 | 2 Submaps and matching | 4 | Stage 1's recordings |
| 4 | 3 Pose graph | 3 | |
| 5 | 4 Larger space | 4 | The hallway recording |
| 6 | 5 Finding the pose again | 2 | A pushed run |
| 7 | 6 Several robots | 3 | Two runs from two marks; later a second robot |
| 8 | 7 Tests | | |

Stage 4 can swap with Stages 2 and 3 if the hallway demo is wanted before the map needs
correcting: the hallway recording will say whether an uncorrected pose survives 20 m.

## 5. The next set of physical tests

In this order, each recorded (`--record`), on the code with Stage 0 in it.

| # | Test | How | What it settles |
| --- | --- | --- | --- |
| 1 | Home and heading | Tape the robot's outline at the start. Let it explore. It drives home by itself when it is done. Measure with a ruler how far and how many degrees it is from the tape; the capture's last record says what the robot believes | 2.3: whether heading drifts, and by how much |
| 2 | A thing in an opening | Stand something thin and taller than the robot (a pencil in a lump of clay) in the middle of an opening the robot must pass. Then the same opening without it | The review's deciding test: the opening with the thing in it is left alone and reported, the empty one is driven |
| 3 | A second start | The same arena, started from a second taped mark at least two cells from the first and turned a different way. Measure the second mark from the first with a tape | Stands in for a second robot in Stages 2 and 6 |
| 4 | A hallway, by hand | Drive the robot with the teleop window: 10 m along one wall about 30 cm from it, turn round, back to a taped start. Then once down the middle | 2.7: what the sensors see there, how the floor grips, whether the pose survives the distance |
| 5 | A push | In the arena, mid-run, slide the robot about 10 cm sideways by hand | Stage 5 |

## 6. Risks

- **A correction that makes things worse.** The lesson of Phase 1. Every match is checked on the
  good runs first, and the map can always be rebuilt without corrections.
- **Places that look alike.** 2.4, and a hallway is the worst case: every stretch of it looks
  like every other. Taped starts, matches used only in the directions they fix, and a second
  opinion.
- **The hallway is outside what has been measured.** Range, floor, glass, doors, light. Test 4
  comes before any code for it.
- **Two robots' sensors disagree.** Each robot's range offset and mounts differ by millimetres to
  a centimetre. The first two-robot recording measures it; if it is large, each robot gets a
  range offset in its profile.
- **Redoing the map while robots drive.** Two seconds for this run; it grows with the run, which
  is why Stage 4 redoes only the tiles that moved.

## Sources

- Niculescu, Polonelli, Magno, Benini, *NanoSLAM: Enabling Fully Onboard SLAM for Tiny Robots*: <https://arxiv.org/abs/2309.12008>
- Friess, Niculescu, Polonelli, Magno, Benini, *Fully Onboard SLAM for Distributed Mapping with a Swarm of Nano-Drones*: <https://arxiv.org/abs/2309.03678>
- Mangelson, Dominic, Eustice, Vasudevan, *Pairwise Consistent Measurement Set Maximization for Robust Multi-robot Map Merging* (2018): <https://robots.engin.umich.edu/publications/jmangelson-2018a.pdf>
- Hess, Kohler, Rapp, Andor, *Real-Time Loop Closure in 2D LIDAR SLAM* (ICRA 2016): <https://research.google/pubs/real-time-loop-closure-in-2d-lidar-slam/>
- Olson, *Real-Time Correlative Scan Matching* (ICRA 2009), cited from memory, not looked up for this plan.
