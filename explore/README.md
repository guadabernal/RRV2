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
2. `python explore/run.py` (numpy needed), then open http://127.0.0.1:8080. `--record`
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

| Step | Method | Code |
| --- | --- | --- |
| Map | Each robot's LiveMap (odometry, scan matching, log-odds) from `analysis/`, started at its start pose so all maps share one frame; the shared map is their sum | `world.py` |
| Spin | A full turn plus 20° in place, in 30° steps with a pause after each so frames are sharp | `runner.py` |
| Travel cost | Burgard et al. 2005 deterministic value iteration on a 4 cm grid; a step costs length × smoothed occupancy probability; obstacles and other robots are inflated by the robot's radius | `grid.py` |
| Frontiers | Free cells next to unknown ones (Yamauchi 1997) that a robot can reach, the same set as Keidar & Kaminka's Wavefront Frontier Detector; small clusters dropped and failed targets blacklisted, as in ROS explore_lite | `frontiers.py` |
| Who goes where | Burgard, Moors, Stachniss, Schneider, *Coordinated Multi-Robot Exploration*, IEEE T-RO 2005: Algorithm 1 by default (best utility − cost pair, then nearby frontiers are discounted by P(d) = 1 − d/1.2 m unless a wall is between); Algorithm 2 on the page for comparison | `allocate.py` |
| When to reassign | On arrival, failure, blocking, a robot joining or leaving, a target becoming explored; otherwise every 3 s or 0.3 m driven (the paper's rule) | `mission.py` |
| Driving | Steepest descent of the cost gives the path, cut to corners by line of sight; pure pursuit follows it, turning in place when more than 45° off | `grid.py`, `follow.py` |
| Safety | Stale data, stalled wheels and table edges (`main/autonomy`'s rules); stop within 70 mm ahead; back up only as far as just driven; a robot gives way to a lower chip ID within 0.35 m | `safety.py`, `runner.py` |

## Structure

```
explore/
  run.py        web server and routes; wires Fleet -> World -> Mission
  index.html    the page: cards, shared map, one map per robot, overlays drawn from /mission
  cloud.py      the point-cloud boundary: packets -> Cloud (body-frame points); see below
  world.py      CloudMap (LiveMap fed with Clouds), World (all maps, shared frame, PNGs, snapshots)
  grid.py       4 cm planning grid, cost map, value iteration, path extraction
  frontiers.py  frontier cells, clusters, blacklist
  allocate.py   Burgard Algorithms 1 and 2
  follow.py     pure pursuit
  mission.py    team phases and the coordinator that publishes each Plan
  runner.py     one robot's state machine: learn, spin, wait, follow, hold, recover
  safety.py     per-step checks built on main/autonomy
```

Data flow and threads:

```
robot --TCP--> main/host/fleet.py --on_packet--> World.feed            (each robot's link thread)
                                                   cloud.py -> CloudMap.add_cloud
Mission thread, 2 Hz:  World.snapshot -> plan_grid -> value_iteration per robot -> frontiers
                       -> Burgard allocation -> paths -> new Plan (replaced whole, never edited)
Runner thread per robot, 10 Hz:  Plan + pose -> state machine -> pure pursuit -> Guard -> fleet.drive_speed
HTTP:  /mission (JSON, polled at 5 Hz), /map/<shared|chip id>.png?extent=x0,x1,y0,y1 (1 Hz)
```

Shared code is only imported: `main/host/fleet.py` and `api.py`, `analysis/` (mapping,
replay's Mapper, profiles, odometry), and `main/autonomy/` (Safety, CliffDetector). Robot
facts come from `analysis/profiles.py`: `footprint_radius_m` and `height_m` are measured for
Type A and placeholders for Type B.

## Point cloud requirements

`explore/` was written assuming correct point clouds from every ToF sensor. Until they
exist, `cloud.py` falls back to today's zone geometry (obstacles only, no floor or edges).
To plug in, provide this, and nothing else in `explore/` changes:

**`analysis/pointcloud.py`** with

```python
def frame_cloud(profile, frame) -> dict | None
```

- `profile`: the robot's `analysis.profiles.Profile`. Add any mounting fields you need
  (position, height, pitch, roll per sensor) to `Profile` with defaults, and record them in
  `robots.md`.
- `frame`: one decoded ToF frame exactly as `main/host/fleet.py` `unpack_tof` returns it:
  `sensor`, `seq`, `esp_millis`, `resolution`, and per-zone `[zone][target]` lists `dist`
  (mm), `status`, `sigma`, `sig`, `refl`.
- Return `None` for a frame with nothing usable, else a dict:

| Key | Shape | Meaning |
| --- | --- | --- |
| `origin` | `(x, y, z)` | The sensor's position, where its rays start |
| `points` | `(N, 3)` float | One point per usable return |
| `weights` | `(N,)` float in (0, 1] | Confidence; 1.0 for a solid return (status 5), lower for weaker ones |
| `open_dirs` | `(M, 3)` float, optional | Unit directions of zones that saw nothing in range; they let the map mark open space as free |

**Frame and units**: the robot body frame, in metres.

- x points forward, y left and z up (right-handed). Heading is counter-clockwise, as in
  `analysis/odometry.py`.
- The origin is the point odometry tracks: midway between the two wheel contact points, on
  the floor. So **z = 0 is the floor** under a level robot.

**What to include**:

- Every reliable return, **including the floor**. Don't drop floor or low points: `cloud.py`
  sorts by height. Floor (|z| < 15 mm) marks the ground as free. Obstacles are
  20 mm < z < chassis height + 30 mm. Anything below −30 mm is a drop (a table edge), which
  becomes a wall. If your height noise is larger than about ±10 mm, say so: the thresholds
  are the constants at the top of `cloud.py`.
- Drop unreliable zones (bad status, or a range below the sensor's minimum) rather than
  guessing.
- With several targets per zone, give the nearest valid one.

**Timing**: the frame's `esp_millis` is used as the capture time against the odometry, so
correct any known capture-to-timestamp offset inside the points. `frame_cloud` runs in each
robot's link thread, for about 3 sensors × 15 Hz × up to 4 robots. Keep it under about 1 ms
per frame: numpy, with per-sensor zone-direction tables computed once and cached. It must be
stateless apart from caches.

**If clouds come from the firmware instead** (a new packet kind), `fleet.py` must decode it
and `cloud.clouds_from_packet` gets one more branch. The rest stays the same.

## Not done yet

- Untested on hardware. No robot is calibrated, so only dry runs are possible.
- Robots scan-match against their own maps only. If start-pose errors show as doubled walls,
  match against the shared map next.
- When this works on the robots, delete `main/host/website/`, `main/autonomy/` (after moving
  Safety and CliffDetector here) and `main/host/merged_maps/`.
