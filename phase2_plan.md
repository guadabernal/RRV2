# Phase 2 plan, after the maze run and wall drives of 2026-11-10

Written 2026-11-10 from `data/explore_20261110T234807Z.jsonl.gz` (maze run, code `0f9f519`),
`data/fleet_20261111T005505Z.jsonl.gz` and `data/fleet_20261111T010241Z.jsonl.gz` (straight drives at
a wall), the notes in `robots.md`, the three earlier captures, and your description of the maze.
Nothing in the code has been changed for this plan. The analysis scripts and three figures are in
`data/phase2/` (ignored by git).

Directions: the robot starts at the origin facing north. In the map, x is north and y is west.

## 1. What the test showed

### 1.1 The layout, and what the mission made of it

Your description and the odometry-only map agree cell for cell (cells come out about 0.31 m):

| | West column | Start column | East column |
| --- | --- | --- | --- |
| Two and three cells north | unexplored; the sensors saw something about 1 m north of the start | | corridor, a dead end three cells long |
| One cell north | north-west cell: open to the south and to the north | north cell: walls to its north and west, open to the east | north-east cell: start of the corridor |
| Start row | west cell: open to the east and north | start cell: open to the north and west | |

- **The corridor was explored correctly.** The robot drove into it and the map shows it three cells
  long and closed, which you confirmed. The only thing the mission got wrong is the north-west branch.
- **The north-west branch was never entered or seen into.** From the start cell the robot could see
  the north-west cell only along one diagonal sight line past the wall end where the four cells meet.
  Everything behind that line stayed unknown.
- **The mission's reaction was the right one.** It called that frontier unreachable and sent the
  robot to the west cell to look north into it. The robot hit the wall end on the way (1.3).
- **Had it not hit, it would probably still have finished wrongly**, as "explored, frontier behind
  openings too narrow", for a 30 cm opening and a 142 mm robot. Sections 1.4 and 1.5 say why.

### 1.2 The map drift came from the scan matcher, not from the encoders or the IMU

`robots.md` leaves open whether the encoders or the IMU drifted. Neither did.

| Maze run, mission only (103 s, about 1.7 m driven and 900° turned) | Raw odometry | Scan-matched pose (as flown) |
| --- | --- | --- |
| Wall thickness (1 standard deviation, six walls) | 3 to 7 mm | walls doubled, 5 to 10 cm apart |
| Same wall seen in spin, outbound, return, stuck phases | agrees within 7 mm | disagrees by up to 10 cm |
| Obstacle cloud, 1 cm cells per 1000 points (lower is sharper) | 35.8 | 54.0 |

Figure: `data/phase2/maze_points_by_phase.png`.

- **The matcher pushes the pose forward.** Its 61 accepted corrections averaged +13.2 mm forward
  (± 1.4 standard error) and +1.3 mm sideways (± 1.8). During the spin, with the wheels going nowhere,
  it carried the pose round a circle of about 5 cm and ended 4.5° rotated.
- **It does this in every mission.** In the four recorded missions the corrections average +7.6, +16.1,
  +15.0 and +13.2 mm forward, and the matched cloud is 34 to 62% blurrier than the raw-odometry one.
- **Why.** The score is the map's occupancy probability under the scan's points. Cells behind a wall
  are unknown and score 0.5; cells in front are free and score near 0. A scan therefore scores better
  pushed into the wall than pulled out of it. Scoring unknown as free cuts the forward bias to +3.7 mm
  and brings the maze cloud back to 35.8, the raw-odometry value. Even then it is no better than odometry.
- **The IMU is sound.** The cloud is sharpest at a yaw scale of exactly 1.000 (0.995 and 1.005 are both
  worse), no encoder report in the mission lacked a fresh IMU sample, and it did not move standing still.
- **The encoders alone cannot give heading.** Using encoder heading instead of the IMU blurs the cloud
  to 54.0. Fitting IMU turn = a × encoder turn + k × distance gives k = +17.6 and +13.9°/m on the hallway
  floor (matching the table in `robots.md`), +9.8°/m on the first day's floor and +0.4°/m in the maze.
  The left curve is slip that depends on the floor, not a fixed difference in wheel size, so no single
  calibration number removes it. The hallway floor is not a surface the robots must work on, so its
  14 to 18°/m is not something to design for; the lesson that stands on every floor is that heading
  comes from the IMU.
- **A small timing error.** Treating every ToF frame as 40 ms later than the code does sharpens the
  cloud from 35.8 to 34.6.

### 1.3 The collision

Reconstructed from the capture (mission seconds). The wall end is the south end of the wall between
the north and north-west cells, at the corner where the four cells meet.

| Time | What happened |
| --- | --- |
| 66 to 67 s | Driving back from the corridor toward the west cell. Sensor C sees the wall end on the right, 206 then 152 mm from the robot's centre. |
| 68.5 s | Turns in place toward the look spot in the west cell. The map pose is about 6 cm south and 8 cm east of the odometry pose, and the planner's walls are up to 10 cm from the real ones. |
| 69.5 s | C reads the wall end 100 mm from the centre at 38° right: 55 mm in the right third of its view. Not stopped: the stop rule reads only the middle third of each sensor. |
| 69.5 to 71 s | The right front corner rides onto the wall end. Pitch rises from 2° to 17°, roll shifts 9°. The edge is 5 cm from the centre at 40° right, outside every sensor's view; the nearest thing any sensor sees is 317 mm away. |
| 70.8 s | The cliff detector fires because the tilted floor rows read far. That, not the obstacle rule, stops the robot. It backs 6 cm. |
| 73 to 74.5 s | Turns to face the wall end, now 55 mm in front of sensor B: blocked. There is no way out of that state. |
| 72.5, 75, 103 s | Three failed looks in a row; the runner stops the robot; the mission ends `stopped`. |

- In 6 of the 273 guard steps taken while driving forward, some third of a sensor's view read under
  70 mm and the guard did not call it blocked.
- The opening the robot was turning through is about 300 mm wide, and the robot is 142 mm. It was not
  a tight opening; the robot cut the corner on a wrong map.

### 1.4 A line of false cells sealed the unexplored branch

Figure: `data/phase2/maze_reach_before_collision.png` (odometry-only map, 47 s and 68 s).

- **Occupied cells lie along the sight line past the wall end**, across the mouth of the north-west
  cell: 48 obstacle returns in 15 cells, where there is only floor. That line is exactly the border
  between seen and unseen space, so it sits on the frontier and closes it.
- **They come from zones that straddle a depth step.** All 48 are from a zone whose neighbour reads at
  least 25% nearer or farther, or nothing: half the zone on the wall end, half on what is behind it.
- **Their quality fields give them away; their status does not.** Signal median 92 against 2306 for
  all returns; range sigma 8 mm against 1 mm; yet 98% carry status 5, "good". Phase 1 keeps these
  fields with every point but the map does not read them.
- **The pattern is general.** Before the collision 0.6% of obstacle returns landed more than 4 cm from
  solid structure, and 86% of those came from step zones (97% at a 15% step). A step zone is 40 times
  more likely to be off structure than another zone (4.2% against 0.1%).
- **Even a better clearance rule does not get past them.** With a distance rule at the robot's radius
  plus 10 mm instead of today's blocks, the reachable area still stops short of the north-west cell
  and no reachable frontier remains. The false cells have to be doubted and checked, not planned around.

This is the central case of the original plan, in the data: a doubtful return became a wall, the wall
hid the only way on, and nothing in the map said it was doubtful.

### 1.5 What else sensing and planning get wrong (same frames, corrections refused)

Figure: `data/phase2/maze_map_and_planner_view.png`.

- **Away from depth steps the map is clean.** 544 occupied 2 cm cells at the end; 418 stand on three
  hits or more.
- **Every "floor drop" in the mission was something else.** Of 659 returns below the floor:
  - the ones from zones looking 8° down sit at the same depth as what the level zones in the same
    direction see (median ratio 0.96; in the hallway 93 to 98% are within 10%). In this arena that is
    a wall, picked up by a zone that looks at the floor;
  - all 214 from the steeper zones fall in seconds 70 and 71, while the body was tilted by the collision.
- **Those false drops became walls.** 145 drop cells stayed occupied at the fixed value 4.0, 75 of them
  more than 6 cm from real structure, mostly a speckle across the north-west cell.
- **"No target" is not free space.** Every sampled no-target ray drawn as free passed through a wall,
  by about 1 m. There are only about 50, so the damage here is cosmetic, but the rule is wrong.
- **The planner needs far more room than the robot.** With perfect, clean walls it passes a 220 mm
  corridor always, 200 mm for half the placements on the grid, 180 mm never; the robot is 142 mm. The
  north-west cell, 294 mm between wall centres, came out mostly unreachable once speckled.
- **Range noise grows with range.** Wall-point scatter under raw odometry: 4.5 mm under 0.2 m, 8.7 mm at
  0.2 to 0.4 m, 12.6 mm at 0.4 to 0.6 m, about 25 mm beyond 0.6 m: roughly 3 mm + 2.5% of range.

### 1.6 Corrections to `robots.md`

- "Sensor A read a floor drop in 41% of frames": that is the 786 s before Start, while the robot was
  being handled. In the mission, A's steep zones read a drop in 0 to 0.4% of readings.
- "Whether the encoders or the IMU drifted is not known yet": neither; see 1.2.
- `calibrate.py` on the three new captures together reports "same direction 69%" and a 47.1 mm track.
  Both are the floor-dependent curve leaking into a check that assumes it away.

## 2. Rules the code must follow

From your reply: the application is unstructured space, the maze is only today's test, and nothing
about it may be built in.

1. **No knowledge of the place.** No cell size, opening width, wall height, wall straightness or
   right angles anywhere in the code, its thresholds, or its checks.
2. **Every threshold comes from one of three sources:** the robot (outline, height, how well it tracks
   a path), the sensor as measured (zone size, noise against range, what a doubtful return looks
   like), or the evidence collected so far.
3. **Doubt is a state, not a guess.** A reading or a passage the evidence does not settle is recorded
   as doubtful. It is neither treated as a wall for good nor driven through.
4. **Doubt creates work.** Each doubtful thing that stands between the robot and somewhere it could go
   becomes a task: look from closer or from another side, then update.
5. **Nothing is decided once.** Every cell's state can change with later evidence, in both directions.

What in the first version of this plan broke these rules, and is changed below:

| Was | Problem | Now |
| --- | --- | --- |
| Consistency report by fitting straight lines to walls | Assumes straight walls | Agreement between the points of different visits, by nearest neighbour: any shape (Stage 0) |
| "Shallow below-floor returns are the wall" as a rule | True of this arena, not in general | Such a return says nothing certain about the floor; the floor there is doubtful until a steep zone sees it (Stage 3) |
| "Narrow gaps (under 220 mm) need a close look" | A width class | A passage is doubtful when its clearance is smaller than the uncertainty of the cells that bound it, whatever its width (Stage 4) |
| "Straight, centred transit" | Assumes a straight opening | Follow the line of greatest clearance through the passage (Stage 4) |
| Targets "200 mm first, then 180 mm" | Read as design goals | Widths appear only as inputs to tests (section 5) |
| Tests on the maze and a two-board gap only | Only straight, square shapes | Add angled, curved and round obstacles (section 5) |

## 3. What this changes about Phase 2

The original Phase 2 was: calibrated occupancy evidence, vertical information, suspect-barrier
viewpoints, and a comparison with a confidence-rich model. The test confirms that programme (1.4 is
its central case) and adds two things that have to come before it, because each one corrupts the
evidence it wants to calibrate:

1. the pose the map is built with (the matcher adds 5 to 10 cm of error to odometry good to 1 cm);
2. the robot's ability to drive near things without touching them, and to get out when it does.

It also sets expectations for the next robot test. After Stages 0 to 2 the robot should finish the
maze run without contact and with single walls, but it will probably still not enter the north-west
branch: that needs doubtful cells (Stage 3), honest clearance (Stage 4) and inspection (Stage 5).

## 4. Stages

### Stage 0. Make every run explain itself (about 1 day)

| Change | Why |
| --- | --- |
| Record runner state changes with their reason, guard verdicts, and each published path in the capture | The collision took an offline re-run of the guard to explain: the capture did not say why the robot stopped or which rule fired. |
| `replay.py --no-match` keeps the keyframe gate and looks, only refusing corrections | Today it integrates every frame, so it is not comparable with the mission's map. |
| `replay.py` hit plot shows obstacle points only | It currently mixes in free-ray end points, which draw rings round the robot that look like structure. |
| `replay.py` prints a consistency report: cloud sharpness, and how far the obstacle points of each visit to a place lie from those of earlier visits, matched against raw | These decided 1.2 and should be one command on every run. Nearest-neighbour agreement needs no straight walls. |
| `calibrate.py` uses only data from when the robot is on the floor and driving, fits turn with the curve term, and uses IMU heading in the distance check | Its three misleading numbers in 1.6. |

Done when: one replay command on the maze capture prints the numbers of 1.2 and 1.3.

### Stage 1. Build the map on odometry (about 1 day)

- **Decision: refuse scan-match corrections for all of Phase 2.** The matcher still runs and logs what
  it would have done, so Phase 3 has data, but the pose is encoder distance along IMU heading.
  - Justification: odometry closed the maze loop within 7 mm; the matcher made it 5 to 10 cm.
  - Alternative considered: fix the score (unknown as free). It removes most of the bias but leaves
    +3.7 mm per correction and is no sharper than odometry, so it adds risk and no benefit at this scale.
  - Alternative considered: a proper registration (distance field or point-to-surface against submaps).
    That is Phase 3's registration. Building it now would put Phase 2's evidence work on top of an
    unvalidated estimator a second time.
  - Risk: odometry does drift on longer runs (0.5% of turn is 5° per 1000°; distance is good to 1 to 2%).
    Mitigation: the Stage 0 report states the drift of every run; if visits disagree by more than 15 mm
    in the spaces being used, Phase 3's loop correction moves ahead of Stage 5.
- **Heading from the IMU only.** When the IMU is stale, hold the pose and flag it instead of falling
  back to encoder heading, which is wrong by up to 18°/m. (It was never stale in this run.)
- **Shift the frame time by the measured 40 ms**, re-measured by the same sharpness sweep on each new capture.
- **Detect pushing, and say the pose is now doubtful.** Odometry counts wheel turns, so a robot shoving
  something drives its pose forward with it. Flag contact when pitch or roll leaves the standing value
  by more than 4° (it reached 17°); stop integrating frames and distance until level; and widen the
  clearance margin by the distance the wheels turned meanwhile. Phase 2 cannot re-localise; it can only
  know that it should be more careful.

Done when: in the Stage 0 report every recorded mission's map is as sharp as its raw-odometry cloud
(for the maze run: visits within 10 mm of each other); then three runs on the robot that return to
the start with the same result.

### Stage 2. Do not touch things; get out when blocked (2 days)

- **Guard from the point cloud, all zones.** Stop when any obstacle-height point lies inside the
  outline swept by the commanded motion plus a margin, for forward motion and for turning in place.
  - Justification: the 55 mm reading at 69.5 s was in a side third and ignored. The guard also still
    uses the previous robots' zone layout rather than the profile's mounts.
- **Remember what has left the view.** Keep a body-centred hazard layer of recent obstacle points
  (about 0.6 m square, 1 cm cells, 30 s memory) and check motion against it.
  - Justification: the wall end was seen at 152 mm and 100 mm, then left the 95° field of view before
    contact. Three forward sensors cannot see the robot's own corners; memory has to.
  - Every obstacle-height return goes in, doubtful or not: a doubtful return is reason enough to stop.
    This is the "responsive recent-hazard layer" of the original plan, built where the test needed it.
- **Use the real outline.** The guard and the turn check need the chassis outline from the CAD, not
  only the 71 mm circle; the corner that hit is in front of the wheels.
- **Tilt is contact, not a cliff.** Gate the cliff detector on the IMU being level, and treat tilt as
  contact: stop, back out.
- **A way out.** When blocked, back out along the path just driven (known free) by up to about 15 cm and
  re-plan, instead of failing the target. Today the back-up is capped at the forward distance since the
  last wait, which is zero after a failed look, so a robot with something 55 mm ahead can do nothing.
- **Paths that do not cut corners.** Check the pursuit's chord to its aim point against the hazard
  layer, and keep the planned path a margin beyond the outline from occupied cells.

Done when: the maze capture replayed through the new guard stops before the contact at 69.5 to 71 s;
then, on the robot, ten passes of an obstacle's end at three lateral offsets with no contact, and
three deliberate nose-to-obstacle starts that the robot leaves on its own.

### Stage 3. Observations with extent, quality, tilt and memory (3.5 days, plus section 5's measurements)

- **Keep the keyframes.** Store each integrated frame's 3-D body-frame returns, quality and pose, and
  rebuild the map from them.
  - Justification: every question in section 1 was answered by re-placing recorded frames. The same
    store lets two evidence models be compared on identical data, lets a frame's contribution be
    removed, and is what Phase 3 needs to move observations when poses change.
  - Cost: about 1000 frames of 64 zones per mission; negligible.
- **Vertical evidence in a thin slab, not an octree.** Per 2 cm column, 2 cm height bins from just
  below the floor to just above the robot, each with hit and pass counts.
  - Justification: the robot is 62 mm tall; only the floor, the body band and "just above" matter for
    where it can go, whatever stands in the space. A dense slab of 400 × 400 × 8 cells is small, simple
    and exact, and can be swapped for a sparse container later without changing what is stored.
  - The slab's height comes from the robot's height, not from any wall height.
- **Level every cloud with IMU roll and pitch** before any height test. All 214 steep-zone "drops"
  came from two seconds of tilt.
- **Treat a return as a zone, not a point.** A zone is 5.6° wide and tall: 49 mm at 0.5 m, 98 mm at 1 m.
  - Width: spread a hit's occupancy across the zone's width with a total weight of one. A hit from
    0.15 m marks one cell; a hit from 0.6 m marks a 6 cm smear lightly. Near views then sharpen edges
    that far views can only suggest.
  - Height: classify by the interval the zone covers at its range, not by its centre.
- **Mark doubtful returns from what the sensor itself reports.** A return is doubtful when a
  neighbouring zone reads much nearer or farther (or nothing), when its signal is far below what its
  range and neighbours predict, or when its range sigma is high. The thresholds are fitted to recorded
  data, starting from 1.4: a 15% step, signal 92 against 2306, sigma 8 mm against 1 mm.
  - Justification: this test caught 86 to 97% of the returns that landed off structure, including every
    one of the false cells across the unexplored branch, and it asks nothing about the place.
  - A doubtful return is not thrown away. A thin real object (a leg, a cable, an edge) produces the
    same kind of return. It makes the cell *suspect* (below), which stops the robot and asks for a look.
- **The floor can be doubtful too.** A below-floor return counts as a drop only from a zone steep
  enough to have seen the floor there (within about 0.35 m). From a shallow zone it only marks the
  floor at that spot as unconfirmed, to be settled when the robot is near enough for its steep zones.
  - Justification: every drop in the run was false (1.5), and each became a wall for good. The steep
    zones are the ones the cliff detector already trusts.
- **No-target adds nothing.** Remove the free ray for zones with no return.
  - Trade-off: open space with nothing within range is then cleared only by floor returns, out to about
    0.7 m, so a large empty area is explored in shorter steps. Slower, and safe.
- **Count support, not a sum.** Per cell keep hits from distinct viewpoints, doubtful hits, passes,
  and the nearest range it was seen from. Four states for the planner:
  - occupied: two or more independent clean hits, or one clean hit from close range;
  - suspect: only doubtful hits, only far hits, or hits contradicted by passes;
  - free: passes and no hits;
  - unknown: nothing.
  - Justification: one hit at +0.9 against a 0.85 threshold makes a wall today, a cell hit again and
    again by the same doubtful zone only grows more certain (one of the false cells took 22 returns),
    and a drop is a wall for good at 4.0. Counting who saw what, from where and how well is what lets
    a later look overturn it.
- **Compare with the confidence-rich model last, on the stored keyframes.** Adopt it only if it
  changes decisions on the tests of section 6. This is the original plan's rule; the keyframe store is
  what makes the comparison cheap.

Done when: the maze capture rebuilt with this model shows the cells across the north-west branch as
suspect rather than occupied, no drop cells off real structure, no free rays through walls, and the
same solid walls as today's odometry-only map.

### Stage 4. Clearance from distance and certainty (2 days)

- **Plan on the 2 cm grid with a distance-to-nearest-obstacle field.** Geometry-free: it does not care
  whether what bounds a passage is straight, curved or a single post.
  - Justification: today's chain (any occupied 2 cm cell fills a 4 cm block, then two blocks of
    dilation for a 71 mm radius) needs 200 to 220 mm with perfect walls; the robot needs 142 mm.
- **The margin is computed, per place, from stated parts:** the position uncertainty of the cells that
  bound the passage (from the range they were seen at: 4.5 mm from under 0.2 m, 12.6 mm from 0.5 m),
  cell quantisation, the robot's path-tracking error (measured from Stage 0's recorded paths), and
  any extra from a flagged push (Stage 1).
- **Three answers, not two.** At each place along a candidate path:
  - clear: the room left beside the outline exceeds the margin;
  - blocked: the outline does not fit between cells that are occupied and were seen well;
  - doubtful: everything else. The outline would fit but the margin is not met, or what is in the way
    is suspect, or the cells in the way were only seen from far.
  - There is no "narrow" width in the code. A wide opening bounded by cells seen from 0.8 m can be
    doubtful, and a tight one seen from 0.15 m can be clear.
- **Doubtful is not driven and not written off.** It raises an inspection task (Stage 5); the answer
  is recomputed whenever the cells involved change.
- **Through tight places, follow the line of greatest clearance**, slowly, rather than the pursuit's
  usual chord.
- **Suspect and unknown cells are never entered.** The Stage 2 guard is what makes it safe to drive up to them.

Done when: in replay, the north-west cell is judged doubtful (not blocked) before any look, and clear
in a rebuild where the false cells are removed; and corridors of any width from the robot's own up
are judged correctly in a synthetic test with clean and with noisy bounds.

### Stage 5. Inspect what is doubtful (2 days)

- **Find the doubts that matter.** Compute reachability twice: with suspect cells and doubtful passages
  closed, and with them open. Whatever is reachable only in the second lies behind a doubt and gets a
  task, even when no ordinary frontier exists. In the maze run this is the whole north-west branch.
- **Choose where to look from.** A viewpoint is a pose (x, y, heading) in reachable space with a clear
  line of sight and guard clearance. Its range is chosen so that a zone at the doubtful cells is
  smaller than the margin in question, and so that steep zones reach a doubtful floor. Prefer a
  direction that does not graze the edge that caused the doubt: a second view from another side
  separates an edge artefact from a thing.
- **Decide, and keep deciding.** After a look: clean passes and no hits make the cells free; clean hits
  from close range make them occupied; still mixed after two different viewpoints is kept as an
  unresolved doubt and reported by the mission, which already has that outcome.
- **Order.** Doubts that open the most unexplored space for the least travel first, alongside ordinary
  frontiers in the same allocation.
- Uses Phase 1's arrival and look mechanics unchanged.

Done when: in the maze, the robot looks into the north-west cell, clears the false cells, drives
through and explores what is beyond; and on the rig of section 6, a passable opening first seen from
far is inspected and then driven, and a blocked one is inspected and left.

## 5. Measurements only the robot can supply

| Measurement | Why it is needed | How |
| --- | --- | --- |
| Range offset of each sensor against a tape, at 100, 200, 400 and 800 mm | The margin is millimetres and nothing recorded fixes the absolute range. Sharpness sweeps hint the points may sit 1 to 3 cm too far out, but that test is confounded. | Robot square to a flat surface at measured distances, 10 s each, on the maze floor |
| Chassis outline and where the front corners are | Stage 2's guard and turn check | From the CAD |
| A real floor edge | To keep true drops detected after Stage 3 narrows the rule, and to fit which zones may report one | A raised board's edge approached head-on and at 45°, by hand |
| Low obstacles of 10, 20, 30 and 40 mm | The 20 mm obstacle floor is a guess | Strips on the floor at 0.15, 0.3 and 0.5 m |
| Thin and edge-on objects: a 5 mm rod, a 10 mm board edge-on, a cable | To fit the doubtful-return thresholds against things that are really there | Each at 0.15, 0.3 and 0.5 m, seen with and without a surface behind |

## 6. Tests that decide Phase 2

The widths and shapes below are inputs to tests. None of them appears in the code.

- **Replay set (every stage):** the four recorded missions and two wall drives, with the Stage 0 report.
- **Maze, three times after Stage 2:** pass is no contact, single walls on returning to the start, and
  an outcome that is true. Entering the north-west branch is not expected yet.
- **Maze, three times after Stage 5:** pass is the above plus the north-west branch entered and
  explored, and the run ending only when what you know to be reachable has been reached.
- **Changed maze:** move walls between runs without telling the code anything, including at least one
  layout with openings narrower than today's and one with a wall set at an angle.
- **Opening rig:** two boards forming an opening of several widths from below the robot's to twice it,
  approached from far, head-on and at an angle, five times each. Record accepted, refused or
  inspected, and contact or not.
- **Irregular set:** a round post, a box set at an angle, a curved barrier, and a thin rod, alone and
  near a wall. The same records.
- **Measures, against the measured layout:**
  - false blockage: passable ways refused or left unexplored;
  - unsafe acceptance: impassable ways accepted, or any contact (target: none);
  - benefit of inspection: decisions changed, and changed correctly, by a look;
  - false completion: missions that end while reachable space remains;
  - doubts left: how many, and whether each was real.

## 7. Order, and what is left for later

| Order | Stage | Days | Robot test after |
| --- | --- | --- | --- |
| 1 | 0 Observability | 1 | |
| 2 | 1 Odometry pose | 1 | |
| 3 | 2 Guard and escape | 2 | Maze: safe and truthful |
| 4 | Section 5 measurements | 1 | |
| 5 | 3 Observation model | 3.5 | |
| 6 | 4 Clearance | 2 | |
| 7 | 5 Inspection | 2 | Maze: complete; changed maze; opening rig; irregular set |
| 8 | Confidence-rich comparison | 1 to 2, only if the tests leave errors | |

Why Stages 3 to 5 are not reordered: clearance alone does not open the north-west branch (1.4), and
doubting the false cells without a way to check them only moves the false completion from "too
narrow" to "doubtful". The three work as one piece; the split is for building and testing them.

Left for Phase 3 as planned: submap registration, the pose graph and loop correction, re-localising
after a push, and anything with two robots. Left out on purpose: interpolating maps (BKI), learned
policies, uneven terrain.

## 8. Settled since the first version

- The corridor is a dead end three cells long, as mapped.
- The hallway floor is not a required surface. The measurements of section 5 and the tests of section 6
  are done on the maze floor.
- The maze's cell size, opening width and wall height are known to you and deliberately unknown to the code.

## 9. What was built, how it was checked, and where it differs from the plan

Written 2026-11-11, after implementing Stages 0 to 5. Nothing here has run on a robot.

### Built

| Stage | In the code |
| --- | --- |
| 0 | The capture records every runner state change with its reason, every change in the guard's verdict, and each plan's paths. `replay.py` stops where the mission ended, prints the report (map contents, pose trouble, agreement between visits, frame timing) and the robots' story, and plots obstacle points only. `calibrate.py` uses only frames taken while driving, fits the curve separately, and allows for heading in the distance check |
| 1 | No scan matching. Heading from the IMU only; without a fresh sample the pose holds. Frames are placed 40 ms later. A robot tilted more than 4° from how it stood still is in contact: its frames are set aside, its pose holds, and the distance its wheels turn is added to the room it must keep |
| 2 | The guard stops for anything the robot is closing on, from every zone and from 30 s of memory. Tilt is contact, not a cliff. Blocked, the robot backs out over known free ground, up to 15 cm, and replans; twice for one target fails the target. Pursuit steers only for points it can drive straight to |
| 3 | Evidence per 2 cm cell and height bin (hits, doubtful hits, passes); four states; hits and passes spread across the zone's width; doubtful returns from depth steps and range sigma; clouds levelled by IMU roll and pitch; no-target and shallow below-floor returns ignored; every frame kept, map rebuildable |
| 4 | Planning on the 2 cm grid with room from distance and viewing range; clear, doubtful, blocked; costs that keep paths in the middle of tight places; slow driving there |
| 5 | Frontier behind a doubt, the thing that causes it, a viewpoint 10 to 25 cm from that thing, a second look from another side, and "unresolved" after two looks that opened no ground |

### Checked

| Check | Result |
| --- | --- |
| Maze capture replayed through the new map | The false cells across the north-west branch are suspect, not occupied (11 suspect, 0 occupied inside that cell); no missing-floor cells; things seen again 10 s or more later lie 6 mm apart (median) |
| Rebuilding the map from its log | Identical to the live map, in 0.9 s for 1193 entries |
| Doubt test on recorded returns | Flags 13.9% of returns on the maze run and 92% of those that landed off solid structure, including all 46 inside the north-west cell |
| New guard run over the maze capture | Says blocked at 68.7 s, 0.8 s before the contact; says contact at 70.3 s |
| Planner on the maze capture at 68 s | One doubt left, its gate at (0.13, 0.31): the mouth of the north-west cell |
| Parked robot, then a look | 0 frames added while parked; exactly 3 per sensor after `look()`; repeats dropped |
| Harness: synthetic copy of the maze, 8 noise seeds | All 8 explore both branches to the end (6308 to 6532 cm2 of floor) with no contact |
| Harness: 26 cm opening, 3 seeds | Driven through, no contact |
| Harness: 16 cm opening, 3 seeds | Not driven; reported as frontier with no way a robot could fit through |
| Harness: slanted wall, round post, 1 cm rod, 3 seeds | Explored with no contact; the post is occupied, the rod stays suspect and is kept clear of |
| `calibrate.py` on the new captures | Sensor A reads a drop in 1% of maze frames (was 41% with the handling included); distance 0.96 and 0.99 on the wall drives (was 0.94) |

The harness (`data/phase2/sim2.py`, not part of the repository's code) builds real `Cloud`s from a
1 cm synthetic world, including a zone's behaviour at an edge at the rate measured on the maze run,
and feeds them to the real map, planner, guard, mission and runner. It has no floor, no tilt and no
wheel slip, and its noise is the model's own, so it shows that the logic holds together, not that
the robot will behave.

### Differs from the plan

| Plan | Built | Why |
| --- | --- | --- |
| The matcher keeps running and logs what it would have done | Removed | Any capture replayed with commit `0f9f519` shows what it would have done; keeping it meant keeping a second map for it to match against |
| A drop is doubtful floor when seen by a shallow zone | Shallow below-floor returns are ignored | Marking floor doubtful 0.2 to 0.7 m ahead of every such return would stop the robot in front of every wall. The steep zones look at the floor 9 to 13 cm ahead as the robot drives, and the cliff guard uses them |
| Height bins from below the floor to above the robot | From the floor to 12 cm; the floor seen or missing is kept per cell | Nothing below the floor or above the robot changes where it can go |
| Hits spread across the zone's height too | Spread across its width only; the bin is the zone centre's | Spreading both ways left far walls too faint to ever become occupied |
| The doubt test: a 15% step, or weak signal, or high sigma | A 15% step that is not a slope, or sigma of 5 mm or more | A step alone flagged every wall seen at a slant, which is every corridor wall; signal strength added little once the step was in |
| Guard checks turning in place against the chassis outline | Not checked | The outline is not in the profile; a 71 mm circle turns freely |
| Path-tracking error measured from recorded paths | 15 mm, a guess | No run has recorded paths yet; the next one will |
| Doubts allocated alongside frontiers | A robot looks only when it has no frontier | Simpler, and the same thing with one robot |
| A doubt's gate is where a robot may first not be | The gate is the thing that leaves that place too little room | Facing along the way missed the cause when it lay to the side; in the harness that ended runs early |
| Section 5 measurements, robot tests of section 6, confidence-rich comparison | Not done | They need the robot |

## 10. The run of 2026-11-11: what happened, what went wrong, and possible fixes

Written 2026-11-11 from `data/explore_20261111T042902Z.jsonl.gz` (code `8f9a4ec`) and the notes in
`robots.md`. No code has been changed for this section. The scripts and figures behind it are in
`data/phase3/` (ignored by git).

### 10.1 What happened

| Time | What the robot did |
| --- | --- |
| 1 to 39.6 s | Spin, in 30° steps with a look after each: 38.6 s (31 s on the first run) |
| 39.6 s | First plan: no frontier it may drive to. It is sent to look at the wall end beside the way into the corridor, from 24 cm |
| 41.6 to 43.1 s | Starts the look. The next plan moves the spot to look from by 2.8 cm, so the look is dropped and started again |
| 44.1 to 50.2 s | Turns to face the wall end (5.7 s), takes its frames. Nothing opens |
| 50.3 to 58.9 s | Drives 10 cm to a second spot, 19 cm from the same wall end; turns (5 s); looks. Nothing opens |
| 61.1 s | Two looks at one doubt with no new ground: unresolved. Nothing else to try: done, with 55 frontier cells unresolved |

It drove 0.27 m and never left the start cell. The walls in the map are single, and the mission
said truthfully that it had not finished. But the openings it gave up on are 27 to 29 cm wide.

### 10.2 What went wrong

**1. The wheels slipped, and nothing noticed.**

| | First run (2026-11-10) | This run |
| --- | --- | --- |
| Spin: turn by the IMU / by the encoders | 381° / 380° | 381° / 570° |
| Exploring: turn by the encoders per degree by the IMU | 0.95 | 1.90 |
| Share of the odometry's distance that was real (sharpest map) | 1.0 | 0.6 to 0.7 |
| Turn rate reached in place, of 28.6°/s commanded | 15.9°/s | 11.4°/s |

- As the robot's odometry advanced 14 cm north, the north wall of the cell ahead moved 4.5 cm north
  in the map, in step with it (0.436, 0.459, 0.477, 0.483 m at robot x of 0, 5, 10, 14 cm). The
  robot really moved about 9.5 cm.
- So after 14 cm the pose was 4.5 cm wrong and that wall was drawn twice as thick (2 cells, then 4).
- The replay report said "pose: no trouble". Phase 2 took distance from the encoders on the strength
  of one run in which they were right.
- The IMU was fine: it read 381° for the spin both times.
- I do not know why the wheels slipped this time. The commands in the spin were the same as on the
  first run. The right wheel needed more PWM (16 against 13 while turning, peaks of 30 against 24).

**2. The room the planner asks for is a circle's, and the robot is not round.** It asks for 96 mm
on each side of the centre line (the 71 mm radius, 15 mm of path error, half a cell), plus what is
not known about each side: about 24 cm of opening as mapped. The opening into the corridor is 27.5 cm
between the returns and 24 cm in the map. By the CAD the robot is 84 mm across the wheels.

| At the end of the spin | Room needed | Ground it may drive to | Frontier cells it may drive to |
| --- | --- | --- | --- |
| As flown: 71 mm circle | 96 mm | 0.07 m² | 0 |
| 45 mm half-width | 70 mm | 0.18 m² | 37 |

With the narrower figure the robot would have had ordinary frontier to drive to straight after
the spin, and no reason to start by looking at a wall end.

**3. A wall end can never become occupied.** Every return from the end of a wall comes from a zone
at an edge, so every one is doubtful, and doubtful returns never make a cell occupied. The wall end
stays suspect for good and its returns scatter past the tip: 4 cm of suspect cells beyond the wall
end at the corridor at the end of the spin, 6 cm by the end of the run. A look cannot clear them,
because they are real. So "look, then unresolved" is where every wall end leads, and every opening
has one.

**4. Spreading hits sideways thickens walls as views pile up.** Rebuilding this run's map with each
hit in its own cell (weighing one over the zone's width) gives 251 occupied cells instead of 308
and 0.108 m² of drivable ground at the end instead of 0.064.

**5. The mission had nothing left once its one doubt was unresolved.** That is the rule as written,
and here it ended the run after 21 s of exploring.

**6. It moved badly for three reasons of its own.**
- Any path with little room to spare is driven at 30 mm/s, and in this maze that is every path.
  The speed loop holds 30 mm/s poorly: 22 and 27 mm/s on the two wheels, varying by half.
- Turning in place is commanded at 12.5 mm/s per wheel and delivers a third to a half of the turn
  rate asked for, so facing a target took 5 to 6 s each time.
- The spot to look from moved 2.8 cm between two plans, which dropped a look half done.

**7. A false floor edge.** At 57.7 s, turning in place 8 cm from the wall end, sensor C's floor row
returned nothing for a few frames and the guard read a cliff. Driving forward, that would have
backed the robot out.

### 10.3 Possible fixes

In the order I would do them. Each says what it changes, what the recordings say it would have
done, and what it risks.

| # | Fix | Evidence it helps | Risk or cost |
| --- | --- | --- | --- |
| 1 | **See slip.** Compare encoder turn with IMU turn all the time; report the ratio, and count the excess against the pose (`lost_m`) | 1.5 to 1.9 on this run against 1.0 on the first: visible within the first 30° of the spin | None. It only tells; alone it would have made this run stop sooner, with a true reason |
| 2 | **Stop spreading hits sideways.** One cell per hit, weighing one over the zone's width | Fewer occupied cells (251 against 308), more drivable ground (0.108 against 0.064 m²) | Far walls take more views to become occupied. Check on all recordings |
| 3 | **Drive at speeds the wheels hold.** No 30 mm/s crawl: keep to 45 mm/s or more and shorten the lookahead instead in tight places. Turn in place faster (20 to 25 mm/s per wheel). Keep a spot to look from unless the new one is 5 cm away or the old one is no longer clear | On the first run the wheels averaged within 7% of the 55 mm/s asked for; on this one they averaged 10 to 27% under the 30 mm/s asked for and varied by half of it | Faster near walls: the guard's 4 cm look-ahead must cover the stopping distance; measure it |
| 4 | **Use the robot's outline.** Plan the centre line with the half-width for driving (about 45 mm), then sweep the real outline along the path, turning included, and allow turning in place only where the 71 mm circle fits. Guard with the same outline | 0.18 m² and 37 frontier cells after the spin instead of 0.07 m² and none | Needs the outline from the CAD (width at the wheels and case, front and rear reach). A path may be refused late, when swept; then replan with that place closed |
| 5 | **Let doubt settle the other way too.** A suspect cell that has returns from two sides well apart becomes occupied: an edge artefact lies along one line of sight, a thing is there from anywhere. And a doubtful return that lands on or beside occupied cells counts for them | It is what would make a wall end a wall end; this run's two looks at one would have ended in "occupied", not "unresolved" | An artefact seen from two sides by chance becomes a false obstacle: it should still clear if seen through afterwards |
| 6 | **Measure distance against what the robot sees.** Between keyframes, find the step along the heading that best fits clean returns to cells already occupied, within what slip allows, and use it when it is well conditioned; otherwise keep the encoders and count the difference as lost | The map of this run is sharpest with 60 to 70% of the odometry's distance; the first run's with 100% | This is a matcher again. It must be one-dimensional, score distance to occupied cells only (no credit for unknown), and be shown on every recording to leave the first run alone before it runs live |
| 7 | **Do not end on a doubt while there is a way to probe it.** Where the robot would fit taking the map at face value, creep in at a speed the wheels hold with the guard on, re-judging the room from each new frame, and back out if it closes | Not shown by the recordings; it is the "check" for a passage as a look is for a cell | Contact, if the guard or the outline is wrong. After 4 and 5 it may not be needed: try without it first |
| 8 | **No cliff verdict beside an edge.** Ignore a floor row that goes blank while anything is within about 25 cm in that sensor's view, or ask two sensors to agree | The one false cliff here had the wall end at 8 to 20 cm in the same sensor | A real edge right beside a wall would be seen later. The steep zones of the other sensors still look |
| 9 | **Record more.** Each plan's gates with the room there and what limits it; the slip ratio in the replay report | This section needed five scratch scripts to find what a few more recorded numbers would have said | None |

Fixes 1, 2, 3, 8 and 9 are small. Fix 4 is the one that most changes what the robot can do, and
fix 6 is the one that most needs care.

### 10.4 How to tell they worked

- **On the recordings, before any robot run:** this run rebuilt with fixes 2, 4 and 5 must show
  frontier the robot may drive to at the end of the spin, and the wall end at the corridor occupied
  rather than suspect by the end. The first run must come out no worse than it does now (things
  seen again 6 mm apart). With fix 6, the north wall of this run must stay one wall.
- **In the harness:** all scenarios as before, plus one with wheels that slip by a third, which the
  harness cannot do today.
- **On the robot:** the maze three times. Pass is no contact, both branches entered, and a report
  whose slip ratio and distance agree with what was seen.

### 10.5 What I need from you

1. Did anything change physically between the two runs: the floor, the wheels, the battery,
   something dragging at the back? The slip is in the data; its cause is not.
2. The chassis outline from the CAD: the width across the wheels and across the case, and how far
   the body reaches in front of and behind the axle. Fix 4 uses 45 mm as the half-width until then.

### 10.6 Answers, and what was changed about how the robot is driven

Written 2026-11-11, later the same day. The answers to 10.5: nothing changed physically, the wheels
slip on occasion; and the chassis measurements are in `structure.html`. So slip is something the
robot has to live with, not a fault to find. The changes below follow the usual advice for a
two-wheeled robot: find out when it slips, ease the commands before restricting motion, and do
not trust the wheels where something better is at hand. None of them has run on a robot.

**When it slips.** From the encoders and the IMU in the two maze recordings:

| | Run of 2026-11-10 | Run of 2026-11-11 |
| --- | --- | --- |
| Turning on the spot: wheel turn over IMU turn, first 0.3 s after a change of command | 1.12 | 2.00 |
| ...and after that | 1.03 | 1.62 |
| Driving on, the same, first 0.3 s | | 2.53 |
| ...and after that | | 1.60 |
| Turn rate on the spot, IMU (28.6 deg/s asked) | 32.3 deg/s | 23.8 deg/s |
| Wheel speeds driving on | 61 and 57 mm/s (60 asked) | 17.5 and 33.7 mm/s (30 asked) |

Slip is worst just after a jump in the command on both days, which points at the jump. On the bad
day it also went on at a steady 1.6, which easing cannot cure: that is the floor, or the tail
dragging. And the speed loop held 12.5 mm/s per wheel well on the good day, so slow turns are not
the loop's problem (section 10.2 blamed it; that was the slip).

**What was changed.**

| Advice | Change | Where |
| --- | --- | --- |
| Find out when it slips | With the turn known from the IMU, each wheel alone says how far the centre moved. When the two differ by more than a quarter (and by more than 0.3 mm), one slipped: the smaller account is used, none if they point opposite ways, and the rest is added up as slip. The replay report prints it (fixes 1 and 9) | `analysis/odometry.py`, `analysis/replay.py` |
| Ease the commands | A wheel's speed changes by at most 0.10 m/s² speeding up and 0.25 m/s² slowing down, twenty times a second; a wheel is brought to a stop before it is turned the other way. Only a stop the guard asks for is immediate | `explore/runner.py` |
| Slow turns, not banned ones | Turns on the spot stay at 0.5 rad/s and are eased like everything else. The spin stops every 60° instead of every 30°: seven stops and starts instead of thirteen | `explore/runner.py`, `explore/follow.py` |
| Speeds the wheels hold | 45 mm/s through tight places, not 30; no slowing near a target, since easing to a stop does that (fix 3). A spot to look from is kept while its gate is still there and the spot can be reached, so it no longer shifts under the robot | `explore/follow.py`, `explore/mission.py` |
| Do not trust the wheels for heading | Already so since section 9: heading is the IMU's alone. Now distance is not taken on trust either, as above | |
| The robot's measurements | The outline from the top view in `structure.html`: 41.5 mm to the front, 42.4 mm to each side at the wheels, 70.6 mm to the back, kept as the reach in 16 directions. The plan asks half the width to each side (67 mm with margins, not 96). The guard sweeps the outline along whatever move is about to be made, turning on the spot and backing out included, and refuses a move that would touch. The map clears only what the chassis covers however it is turned, and backing out is judged across the robot's width (fix 4) | `analysis/profiles.py`, `explore/grid.py`, `explore/safety.py`, `explore/world.py` |

**Checked.**

| Check | Result |
| --- | --- |
| Run of 2026-11-11 replayed with the new odometry | 113 mm of wheel travel left out as slip, 42% of the total. Things seen again 10 s later lie 7 mm apart (13 before); 80.0 cells per 1000 obstacle points (87.2 before) |
| Run of 2026-11-10, the good one | 38 mm left out, 2%. 5 mm apart (6 before); 81.5 cells per 1000 points (81.6): not harmed |
| Planner on the run of 2026-11-11 at 40 s, where it had nowhere to go | 0.17 m² of ground to drive on and 34 frontier cells in reach; with the circle, 0.06 m² and none |
| New guard over the run of 2026-11-10 | Says blocked at 69.4 s, 4 cm of travel and 0.9 s before the robot tilted against the wall end. Of 281 steps of turning on the spot, none refused |
| Harness, wheels that grip (maze, 3 seeds) | Both branches explored in 74 to 81 s, no contact (the outline is now the harness's robot too) |
| Harness, wheels that slip: the ground follows a wheel no faster than 0.15 m/s², and now and then one wheel loses half its grip for half a second (maze, 3 seeds; openings and odd shapes, 2 seeds each) | All explored as without slip, no contact. The pose ends 2 to 21 mm from the truth |
| The same with the commands sent as jumps, as before (maze, 3 seeds) | Explored, no contact, but the pose ends 16 to 39 mm from the truth |
| Guard cost | 0.6 ms a check, 1.2 ms to test a point to steer for (33 ms at worst, against a wall) |

The harness's slip is a model, and a kind one: it has no tail to drag and no day like 2026-11-11.
It shows the code holds together with wheels that slip, not how much the robot will slip.

**Not changed, and why.**

- Slip of both wheels alike is invisible to this check, and it was about half of what the bad run
  lost. Fix 6 (distance checked against what the robot sees) is still the answer to that.
- Jerk is not limited, only acceleration. The firmware's speed loop smooths a 5 mm/s step.
- Turns are not widened. On the spot the tail slides sideways, which is where the grip goes; an
  arc drags it mostly along its length. Worth trying if the next run still slips in turns.
- The firmware is untouched, since it cannot be tested from here. Two things would help there:
  ease the target inside the 100 Hz loop, and measure speed over a longer window when slow (at
  30 mm/s a wheel gives five counts a tick).
- Traction itself is hardware: clean treads, weight over the wheels, a tail that slides freely.
- Fixes 2, 5, 7 and 8 are as they were.
- The plan no longer knows whether the robot can turn round where it lets it drive. The guard
  refuses the turn if not, and the robot backs out. A plan that knows the heading would do better.

## 11. The review of 2026-11-11 and what was changed for it

An outside review of the first milestone found the approach sound and the milestone only partly
met: the robot finds doubts and looks at them, but nothing yet shows it opening a false blockage
and driving through, or keeping a real one. It listed defects, each with a small case that shows
it. All of those I tried reproduce on the code as it stood (commit `3cce15e`). This section says
what was changed, in the order the review and I agreed on, what was tried and left out, and what
is still open. None of it has run on a robot.

### 11.1 Changed

| Review | Was | Now | Where |
| --- | --- | --- | --- |
| Backing out can pass its limit (5.3) | How far the robot had backed was read from the pose, which stands still while the robot is tilted: with 0.14 m of room it backed for the full 6 s, 0.235 m of wheel command | The larger of what the pose says and what the wheels turned, and no longer than the distance takes at backing speed plus 1.5 s: 0.141 m in the same case | `explore/runner.py`, `analysis/odometry.py` (`wheels_m`) |
| A leaning robot is learned as level (5.4) | Tilted and still for 5 s, the idea of level was learned again, so a robot resting against a thing stopped being in contact | Level is learned again only until the wheels first turn. After that a tilt is contact until it goes | `analysis/replay.py` |
| Driving on a pose that is not following | A stale IMU froze the pose and nothing stopped the robot | The guard stops the robot after 0.5 s without an IMU sample | `explore/safety.py` |
| One high view frees a whole column (4.3) | Any pass at any height up to 12 cm made a cell free | Only passes below 8 cm, where a robot's body would be. Costs 1 to 6% of the free cells on the two maze recordings | `analysis/mapping.py` |
| Doubtful returns clear at full strength (4.2) | A zone astride a depth step cleared everything up to its own return, at weight 1 | It clears only up to the nearer side of the step, and every return clears with its own weight | `analysis/cloud.py` (`Cloud.clear`), `analysis/mapping.py` |
| Doubt can never confirm (4.1, fix 5) | Any number of doubtful returns left a cell suspect | The map keeps the sides each cell's returns came from, in sixteenths of a turn. Doubtful returns from two views more than 22.5° apart count like hits. Any number from one side still only make it suspect. A cell seen through since starts afresh | `analysis/mapping.py` (`views`) |
| The range a thing was seen from outlives the thing | `near` kept the least range ever | It goes when the returns it described go: under the robot, or when the cell has been seen through before its next return | `analysis/mapping.py` |
| A line of free cells in the unknown is driven (4.4) | Only the centre cell had to be free | No unknown cell within half the robot's width. A robot therefore cannot stand on a frontier: frontier within 6 cm of where it may be is in its reach, and it stands back, where the circle round its whole body fits if there is such a place | `explore/grid.py`, `explore/mission.py` |
| A look can repeat the same view and still count (4.5) | The second look fell back to the first side when no other was free; three frames arriving was a look | A second look needs a side 25° from the first; with none, the gate is reported as having one side only. A look counts only if one of its views passed over the gate or ended on it; otherwise it is tried again later | `explore/frontiers.py`, `explore/mission.py`, `analysis/mapping.py` (`look_reached`) |
| A look has no recorded result | Only the map changed | Each look is recorded with its gate, side and outcome: opened, confirmed, cleared, still doubtful, not seen. The final record carries `complete` and the unresolved counts as fields | `explore/mission.py` |
| Where the robot turns to look | Anywhere it could drive to | Where the 71 mm circle fits, when there is such a place within reach; otherwise as before, and the guard refuses the turn if there is no room | `explore/mission.py` |

### 11.2 Checked

| Check | Result |
| --- | --- |
| The review's cases, run again (`data/phase3/review_checks.py`) | Doubt from one side: suspect; two doubtful returns from sides 45° apart: occupied; the same then seen through: free. One pass at 80 to 100 mm: unknown. A doubtful return of half weight, at a step whose nearer side is at half its range, clears a quarter of what a clean one does. A 2 cm free strip in the unknown: none of it drivable. `near` resets. A robot leaning after it has driven stays in contact for 30 s. Backing stops at 0.141 m |
| Run of 2026-11-10 replayed | 439 occupied, 256 suspect, 1603 free (427, 258, 1746 before). Things seen again lie 5 mm apart, as before |
| Run of 2026-11-11 replayed | 300 occupied, 257 suspect, 982 free (285, 249, 1071 before). 7 mm apart, as before |
| Planner on the run of 2026-11-11 at 40 s | 0.14 m² to drive on and 26 frontier cells in reach (0.17 m² and 34 before the stricter rules; 0.06 m² and none with the circle) |
| Guard over the run of 2026-11-10 | Unchanged: blocked at 69.4 s, before the tilt at 70.3 s |
| Harness, slipping wheels: maze, 4 seeds | All explore both branches (6312 to 6408 cm²), no contact |
| Harness: 26 cm opening, 2 seeds | Driven through, no contact |
| Harness: 26 cm opening with a 1 cm rod standing in it, 2 seeds | Not driven; the rod stays in the map as suspect; reported as doubtful after two looks |
| Harness: 18 cm opening, 2 seeds | Not driven. The looks confirm the wall ends as things that are there, and the report says there is too little room beside them to be sure of |
| Harness: slanted wall, post and rod, 2 seeds | Explored, no contact |

The harness has one level row of zones and no floor, so it cannot show the height rule at work;
that rests on the case above and on the recordings.

### 11.3 Tried and left out

- **Yaw at the encoders' own time (5.2).** Carrying the yaw forward to each encoder reading changed
  the slip found by 3 mm at most and made the good run slightly worse (things seen again 6 mm
  apart, not 5). The case that fools the slip check needs the yaw 50 ms late; on the recordings
  it is never more than 12 ms late, and with that jitter the check discards nothing it should
  keep. Not adopted.
- **Distance checked against what the robot sees (fix 6).** Tried offline on four recordings
  (`data/phase3/distance_check.py`): every 4 cm of travel, the newest clean returns are slid along
  the heading against older ones. On the good run, where the right answer is no slide, the best
  slide scatters by 5 to 10 mm with outliers at the edge of the search, which is the size of the
  slip it would have to find (8 mm in 4 cm on the bad run). On the bad run there are three
  checks, and they disagree. It needs a longer baseline, the sensors' range offsets measured, and
  a taped distance to judge it against. Not adopted. So slip of both wheels alike is still not
  seen.

### 11.4 Still open from the review

- Clean returns repeated from one pose still make a cell occupied (two at 0.4 m). That errs on
  the safe side and is kept.
- A place tried three times is closed for good, even if the map changes later.
- The cliff rule of fix 8 is not built, and should not be in its blanket form: a floor reading
  lost beside a wall should count as floor not yet seen, not as no cliff.
- Guarded creep into a tight opening (fix 7) is not built. The 18 cm case above is where it
  would be used.
- Saved maps do not carry the code revision and profile they were made with.
- "Seen again 10 s or more later" in the replay report is really 5 s or more.

### 11.5 The test that decides the milestone

Needs the robot and a measured opening, in two forms: passable but hidden by edge returns, and
the same with a real thin thing standing in it. Pass is the first driven through without
contact and the second left alone, each with the capture showing the look, what it showed, and
why the plan changed. Then the same with the opening moved and turned.
