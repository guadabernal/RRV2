# Explore: robots map a space together

Press Start and the connected robots (1 to 4) each spin once in place to map their
surroundings. Each is then sent to a frontier (the edge of what is known) chosen so they
spread out, and they drive there, mapping on the way, until nothing reachable is left
unexplored. The page shows every robot's map, the shared map, the frontiers, and each robot's
target and planned path as they change.

`test/` is the separate build-and-debug page. Both use the robot port, so run one at a time.

## Run

1. Network as in `router/README.md`. The robots must be marked `calibrated` in
   `analysis/profiles.py` to drive; uncalibrated robots can only dry run.
2. `python explore/run.py` (numpy and scipy needed), then open http://127.0.0.1:8080. `--record`
   writes a capture to `data/` with the mission's decisions in it.
3. Place the robots at their start poses: by default a row along −y, 0.30 m apart, all facing
   +x, in chip-ID order. Edit the poses on the cards if they stand elsewhere. Robots must
   start close enough that their first scans overlap.
4. Press **Start**. **STOP ALL** always works; the firmware's 300 ms lease stops a robot
   if the PC or link dies.

**Dry run**: plans without driving. Push the robots by hand and watch targets and paths
update; arrivals still count.

**Click to go**: sends one robot to a clicked point with the same planner.

Driving a robot with the teleop window (`main/host/teleop/window.py --url
http://127.0.0.1:8080`) takes it out of the mission.

## How it decides

Nothing below knows what the place looks like: no cell size, opening width, wall height or
straight walls. Every number comes from the robot (its outline and height), from the sensor as
measured (how wide a zone is, how noisy a range is, what a doubtful return looks like), or
from what has been seen so far. `phase2_plan.md` has the measurements behind them.

| Step | Method | Code |
| --- | --- | --- |
| Pose | Encoder distance along IMU heading, from the start pose on. No scan matching: odometry closes a loop within a centimetre on the recorded runs and the matcher made it 5 to 10 cm. The encoders are never used for heading (the wheels creep up to 18° per metre, depending on the floor). A robot tilted more than 4° is against something: its frames are set aside and its pose holds still, and how far the wheels turned meanwhile is added to the room it must keep. The wheels slip at times (they turned 1.5 to 1.9 times what the robot did on 2026-11-11). With the turn known from the IMU, each wheel alone says how far the centre moved; when the two differ by more than a quarter, one slipped, and the smaller account is used, since slipping only adds travel. The replay report says how much was left out. Both wheels slipping alike cannot be seen this way, so twice a second, while the robot drives on, the pose is checked against what the robot sees: its clean returns of the last 2 s are slid over the places where older clean returns fell, and where they fit clearly better up to 4 cm off (never farther than the wheels turned), the pose is moved 0.4 of the way. Heading stays the IMU's. Along a wall the fit does not change, so nothing moves that way. No check while turning: what one sensor drew is then seen by another, and they differ by millimetres | `analysis/odometry.py`, `analysis/replay.py` |
| Map | Per 2 cm cell and 2 cm of height up to the robot's top: returns that would stop the robot (spread across the zone's width, so a near return counts for more than a far one), doubtful returns, the sides they were seen from, and zones that saw through. A cell is **occupied** when clean returns outweigh a sixth of the passes, or when doubtful ones do and they came from two views more than 22.5° apart; **suspect** when it has some return that has not been seen through since; **free** when seen through below 8 cm, where a robot's body would be (a view that passed above says nothing of what stands below it); else **unknown**. The floor is taken to carry on under free space: a thing lower than the lowest view through a far cell is found when the robot is near. Every state follows from the counts and can change back. Every frame that went in is kept with its pose, and the map can be rebuilt from them | `analysis/mapping.py` |
| Doubtful returns | A return is doubtful when its zone is at an edge (a neighbouring zone reads 15% nearer or farther, or nothing, and the surface is not simply seen at a slant) or its range sigma is 5 mm or more. On the maze run of 2026-11-10 that caught 92% of the returns that landed where nothing was. Doubtful returns are kept, since a thin real thing looks the same. From one side they make a cell suspect however many there are; an edge that fools one view lies along that view's line of sight, so the same doubt from a second side makes the cell occupied. A doubtful return at a depth step clears space only as far as the nearer side of the step: the zone saw two things, and nothing is known beyond the nearer one | `analysis/cloud.py`, `analysis/mapping.py` |
| Slanted returns | A surface seen more than 50° from square on, judged from the zones either side, reads short: the sensor reports the near edge of its zone, 6% short at 60° and 15% at 70° (run of 2026-11-11). Such returns are marked on the cloud. They still count as things in the way, drawn a little nearer than they are, and a nearer view corrects them; they are kept out of anything that fits one view to another | `analysis/cloud.py` |
| The floor | The floor is missing only where a zone looking down 13° or more reads below it. Shallower zones that read below the floor say nothing; no return says nothing | `analysis/cloud.py` |
| Low things | A return is drawn at the middle of its zone, but it can come from anywhere in the zone, which is a tenth of its range high. So a return counts as a thing only when the whole zone at that range is above 2 cm; otherwise it is the floor, or something too low to tell from it from there. On 2026-11-16 the row that looks nearly level drew a low rise in the floor 25 cm away as a line of doubt 2 cm up, across an opening. A thing lower than the sensors (3.4 cm) is therefore seen as a thing only from within about 14 cm | `analysis/cloud.py` |
| Spin | A full turn plus 20° in place, in 60° steps; after each the robot stands still and the map takes three sharp frames per sensor. It ends early if the tail would sweep into something | `runner.py` |
| Where a robot may be | The room at a cell is the distance to the nearest occupied or suspect cell, less twice the range noise at the nearest range that thing was seen from (3 mm + 2.5% of range). The robot needs half its width (the plan does not know which way it will face, and driving on takes no more), 15 mm of path error, half a cell and whatever a push has cost the pose: 67 mm for Type A, so nothing narrower than about 16 cm between things seen from close by (in the harness a 26 cm opening is driven and an 18 cm one stays doubtful). Whether it can turn where it stands, where its tail sweeps a 71 mm circle, the guard says at the time. No part of that half-width may lie over ground the map has not seen: a line of free cells through the unknown is somewhere to look along, not to drive. A free cell is **clear** when the room covers all that; **blocked** when it would not even if the occupied cells were exactly where they seem and nothing suspect were real; **doubtful** otherwise. Only clear cells are driven | `grid.py` |
| Travel cost | Burgard et al. 2005 deterministic value iteration on the 2 cm grid; a step costs its length, up to three times as much where there is under 5 cm of room to spare, so the path through a tight place keeps to the middle | `grid.py` |
| Frontiers | Free or suspect cells next to unknown ones (Yamauchi 1997), anywhere a robot might get to. A robot cannot stand on one, since half of it would be over unseen ground: frontier within 6 cm of where it may be is in its reach, and it stands back from it, where it has room to turn if there is such a place. Groups smaller than the robot are left; a failed target is left alone for 30 s and then tried again, three times at most | `frontiers.py`, `mission.py` |
| Who goes where | Burgard, Moors, Stachniss, Schneider, *Coordinated Multi-Robot Exploration*, IEEE T-RO 2005: Algorithm 1 by default (best utility − cost pair, then nearby frontiers are discounted by P(d) = 1 − d/1.2 m unless a wall is between); Algorithm 2 on the page for comparison | `allocate.py` |
| When to reassign | On arrival, failure, blocking, a robot joining or leaving, a target becoming explored, a doubt moving on; otherwise every 3 s or 0.3 m driven (the paper's rule) | `mission.py` |
| Arriving | A target is a place and a way to face. At the spot the robot turns to face the unknown side of its frontier (within 10°), stands still, and the map takes three fresh frames per sensor from that view; only then has it arrived. If it cannot face the target or the frames do not come, the target failed. A frontier still there after two such looks from the same spot is given up | `runner.py`, `mission.py` |
| Doubts | Frontier a robot could reach only if something doubtful turned out in its favour (red on the page) is neither explored nor given up. On the way to it there is a first place a robot may not be, and one thing that leaves that place too little room: a suspect cell, or an occupied one seen only from far. That thing is the doubt's gate. A robot with nothing surer to do drives to a spot 10 to 15 cm from it if there is one (up to 25 cm if not), where a zone is narrower than the margin at stake and, if there is such a spot, the robot has room to turn; it faces the gate and looks. A look counts only if one of its views passed over the gate or ended on it. A look once begun is finished: the robot carries on to the thing it was sent to look at for as long as that thing is still in the map, though the gate may have hopped to a neighbour meanwhile. If the look opens up more ground the robot carries on from there, and that look is never counted against the gate, whatever the map comes to doubt later. A gate still there is looked at again only from a side at least 25° from every look it has had, whatever they showed, or, with no other side to stand on, from at most 0.7 of the distance: the same view again says the same again. Each look goes into the capture with what it showed: opened, confirmed (something is there), cleared, still doubtful, or not seen. A gate two looks have not opened is reported as unresolved, and so is one with nowhere else to stand. Free cells beside a hole in a wall seen only from far are frontier no robot can stand near; each such place gets one look from nearby in the same way | `mission.py`, `frontiers.py`, `grid.py` |
| Finishing | When nothing is left to try and nothing is waiting to be tried again, 2 s after the plan settles, the robots go home: each drives back to its start pose (within 2 cm) and turns to its start heading (within 3°). Measured against a taped mark, that is how far the pose drifted over the run. Then the mission ends, and says how exploring went: `complete: no frontier left`, or `explored, with frontier cells unresolved:` and how many are behind something still doubtful after two looks, past something two looks found to be there with too little room beside it to be sure of, behind something with only one side to look at it from, behind something it could not get a look at, given up after repeated tries, beyond anything a robot could fit through, or in groups smaller than the robot. The capture's last mission record carries the same as `complete` and `unresolved`, and under `home` where each robot believes it ended and how far that is from its start | `mission.py` |
| Driving | Steepest descent of the cost gives the path, cut to corners by line of sight except where room is short; pure pursuit steers for the farthest point on it the robot can drive straight to with nothing in the way, turning in place when more than 45° off and until it is within 25° (one threshold for both made it flip between turning and driving 18 times in 47 s on 2026-11-12), and goes at 45 mm/s instead of 60 through tight places | `grid.py`, `follow.py` |
| Wheel speeds | Twenty times a second. A wheel's speed changes by at most 0.10 m/s² speeding up and 0.25 m/s² slowing down, so cruising speed takes 0.6 s to reach: jumps in the command are what made the wheels slip most. Only a stop the guard asks for is immediate. Turns on the spot are asked for at 0.5 rad/s and driven by what the IMU sees: when the robot turns at under 0.7 of that, the wheels are driven faster, up to 2.5 times, and eased back when it turns faster than asked | `runner.py` |
| Safety | Every step: stalled wheels (`main/autonomy`); data gone stale (encoders 0.4 s, a sensor or the IMU 0.5 s), for which the robot stands still and waits up to 5 s for the link before stopping for good; anything the robot's outline (from the CAD) is closing on and would come within 10 mm of in the next 4 cm of travel or 20° of turning, whichever way it is about to move (ahead, back, on an arc, or on the spot, where the tail sweeps round), from every zone of every sensor and from what it saw in the last 30 s, so a thing that has left the sensors' view still stops it; tilt that lasts 0.6 s or more, which means contact (a shorter one is a bump under a wheel: the robot drives on, its pose stands still for the moment, and once level it finds its place again from what it sees, up to 15 cm ahead); wheels that turn while the robot does not (the wheels claim 30° of turn in 3 s and the IMU sees under a fifth of it, or they claim 4 cm forward in 2 s and the range to something within 40 cm straight ahead holds still), which means it is stuck, whatever the reason: the pose stands still and the robot backs out and tries again; a floor edge ahead, on a level robot. Stopped that way, the robot backs straight out over ground the map knows to be free across its width, 15 cm at most by the pose or by what the wheels turned, whichever is more (a tilted robot's pose stands still), and asks for a new plan; twice on the way to one target and the target has failed. A robot gives way to a lower chip ID within 0.35 m | `safety.py`, `runner.py` |

On the maps, black is occupied, orange suspect, white free and grey unknown.

## Structure

```
explore/
  run.py        web server and routes; wires Fleet -> World -> Mission
  index.html    the page: cards, shared map, one map per robot, overlays drawn from /mission
  world.py      World: every robot's Mapper in the shared frame, PNGs, snapshots for the planner, what the guard remembers
  grid.py       planning grid: room, clear / doubtful / blocked, costs, value iteration, paths
  frontiers.py  frontier cells, clusters, which way to face, where to look from, places already tried
  allocate.py   Burgard Algorithms 1 and 2
  follow.py     pure pursuit
  mission.py    team phases and the coordinator that publishes each Plan
  runner.py     one robot's state machine: learn, spin, wait, follow, look, hold, recover
  safety.py     per-step checks: things in the way, tilt, floor edges, stale data
```

Data flow and threads:

```
robot --TCP--> main/host/fleet.py --on_packet--> World.feed            (each robot's link thread)
                                                   analysis/replay.py Mapper.feed:
                                                   analysis/cloud.py -> LiveMap.add_cloud
Mission thread, 2 Hz:  World.snapshot -> plan_grid -> clear cells and costs per robot -> frontiers and doubts
                       -> Burgard allocation, looks -> paths -> new Plan (replaced whole, never edited)
Runner thread per robot, 10 Hz:  Plan + pose + World.hazards -> Guard -> state machine -> pure pursuit -> fleet.drive_speed
HTTP:  /mission (JSON, polled at 5 Hz), /map/<shared|chip id>.png?extent=x0,x1,y0,y1 (1 Hz)
```

Shared code is only imported: `main/host/fleet.py` and `api.py`, `analysis/` (pointcloud,
cloud, mapping, replay's Mapper, profiles, odometry), and `main/autonomy/` (Safety, CliffDetector).
`analysis/replay.py` needs scipy as well as numpy.
Robot facts come from `analysis/profiles.py`: `footprint_radius_m`, `outline_m`, `height_m`, the ToF mounts
(`tof_mounts`) and which way the IMU board faces (`imu_forward`) are from the CAD for Type A and
placeholders for Type B.

## Replaying a capture

`python analysis/replay.py data/explore_....jsonl.gz` rebuilds the map of a recorded mission
through the same `Mapper` the mission used, packet by packet in the recorded order, including
the moments a robot stopped to look, up to where the mission ended. The result is the map the
mission planned on, provided the code and `analysis/profiles.py` have not changed since: the
capture records the code version when recording starts and each robot's calibration version and
whole profile when it connects, and the replay says when the calibration differs.

It prints a report per robot: what went into the map and what the map holds; pose trouble (time
without the IMU, tilts, and how far the wheels turned meanwhile); how far things seen again 10 s
or more later lie from where they were first seen, which is the drift, whatever shape they have;
and whether the frames would sit better a little earlier or later. From a capture recorded by
this version it also lists what each robot did and why: every change of state with its reason
and every change in what its guard said. It writes the shared map, the obstacle points, and an
`.npz` holding, per robot, every frame that went into the map (sensor, `seq`, time, and the
pose it was placed at), and what made the map: the capture, the code that recorded it, the code
that replayed it, each robot's calibration version and the map's settings.

`python analysis/calibrate.py data/explore_*.jsonl.gz` checks a robot's ToF mounts and
odometry against captures; see `robots.md`.

## Point clouds

`analysis/pointcloud.py` `frame_cloud(profile, frame)` turns one decoded ToF frame
(`main/host/fleet.py` `unpack_tof`) into points in the robot's body frame, from the sensor
positions in the profile. `analysis/cloud.py` is the only file that calls it for a map. The test
page's **Point cloud** view shows the same points for one robot, so check a robot's clouds there.

**Frame and units**: metres; x forward, y left, z up; origin midway between the wheel contact
points, on the floor, so **z = 0 is the floor** under a level robot. Heading is
counter-clockwise, as in `analysis/odometry.py`.

`frame_cloud` returns `None` for a frame with nothing usable, else:

| Key | Shape | Meaning |
| --- | --- | --- |
| `origin` | `(x, y, z)` | The sensor's position, where its rays start |
| `points` | `[(x, y, z)]` | The nearest usable return in each zone, floor included |
| `weights` | `[w]` in (0, 1] | 1.0 for a good range (status 5), 0.5 for weaker ones (6, 9) |
| `zones` | `[zone]` | The zone each point came from; `open_zones` likewise for `open_dirs` |
| `open_dirs` | `[(x, y, z)]` unit | Zones with no target looking between level and one zone up. Shown on the test page; the map takes them to mean nothing |
| `t_ms` | float | Robot uptime of the pose the frame belongs to: `esp_millis` less half the ranging period and the read, plus the 40 ms the pose runs late |

`analysis/cloud.py` turns the points into a `Cloud` and says what each return is evidence of,
by its height once the cloud is levelled with the IMU's roll and pitch:

| Kind | Height | Evidence |
| --- | --- | --- |
| `HIT` | Below chassis height + 30 mm, within 1.2 m, and the whole zone at that range above 20 mm | Something the robot would touch; free space up to it. May be marked `doubt` |
| `FLOOR` | −30 to 20 mm, or higher with the zone reaching down to 20 mm | The floor is there, or something too low to tell from it; free space up to it |
| `OVER` | Above the robot, or beyond range | The beam crossed the robot's height unobstructed |
| `DROP` | Below −30 mm, from a zone looking down 13° or more | The floor is missing where that zone should have met it |
| `BELOW` | Below −30 mm, from a shallower zone | Nothing: on every recorded run these were something else caught by a zone that looks at the floor |

A `Cloud` keeps where it came from: the robot, sensor and frame `seq`, the zone behind every
point, the calibration version its points were made with, and the decoded frame itself, so any
point leads back to its raw return and that return's quality (`status`, `sigma`, `sig`, `refl`,
`spads`, `amb`). The range sigma and the neighbouring zones decide whether a `HIT` is doubtful.

The map takes a frame only when the robot has moved 2 cm or turned 2° since that sensor's last
one, or has stopped to look (three frames per sensor); a frame the map has already seen is
dropped, and frames from a tilted robot are set aside.

If clouds ever come from the firmware (a new packet kind), `fleet.py` must decode it and
`cloud.clouds_from_packet` gets one more branch. The rest stays the same.

## Not done yet

- The first robot run of this version (2026-11-11) drove 0.27 m and gave up: the wheels slipped,
  and the plan asked a circle's room for a robot that is narrower than it is long
  (`phase2_plan.md`, section 10). What was changed since (eased wheel speeds, slip left out of
  the pose, the chassis outline in the plan and the guard) has run only on the recordings and in
  a harness that feeds synthetic sensor frames, edge artefacts and slipping wheels included,
  through the real odometry, map, planner, guard, mission and runner.
- Slip of both wheels at once is not seen, and a turn on the spot is still where the wheels slip
  most: the tail drags sideways. Wider turns would spare it; they are not tried yet. Checking the
  distance travelled against what the robot sees was tried on the recordings and is not in: over
  4 cm of travel its answer scatters by as much as the slip it is meant to find
  (`phase2_plan.md`, section 11).
- Which way is level is learned before the robot first drives, so it must start on the floor it
  will drive on, standing still.
- An opening whose sides are known to be there but which leaves under about 16 cm is reported,
  not tried. Going in slowly under the guard is the next thing to try there.
- The plan lets the robot go where it can drive but perhaps not turn round. There the guard
  refuses the turn, the robot backs out, and the target fails for a while.
- The numbers that still need the robot: each sensor's range offset against a tape, how far the
  robot strays from a path (15 mm is a guess), how far it rolls on after a stop, a real floor
  edge, low obstacles, and thin things (`phase2_plan.md`, section 5).
- A passage whose walls have only been seen from far is doubtful until the robot is nearer, so
  the robot stops to look about every 30 cm along a tight corridor. That is the rule working,
  and slow.
- The planner works on the whole known area at 2 cm twice a second. That is fine for a few
  square metres; a large space will need a faster distance transform and search.
- Poses are never corrected from the map. Odometry drifts on long runs (about 5° per 1000° turned
  and 1 to 2% of distance); the replay report says how much on each run. Correcting it, and
  finding the pose again after a push, is the next phase's pose graph.
- Robots do not yet look at doubts while others explore: a robot looks only when it has no
  frontier of its own.
- Check every robot's ToF mounts with `analysis/calibrate.py` before trusting its map: `ccac`'s
  middle sensor turned out to look 5° up.
- When this works on the robots, delete `main/host/website/`, `main/autonomy/` (after moving
  Safety and CliffDetector here) and `main/host/merged_maps/`.
