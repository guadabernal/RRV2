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
| Narrow openings | Frontier behind an opening too narrow for the padded robot (red on the page) is not explored: a robot with nothing reachable goes to the reachable spot nearest it, faces it and holds still 1 s to look closer. Done only when every such frontier has been looked at; the reason says how much stayed unreachable | `mission.py`, `runner.py` |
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

Shared code is only imported: `main/host/fleet.py` and `api.py`, `analysis/` (pointcloud,
mapping, replay's Mapper, profiles, odometry), and `main/autonomy/` (Safety, CliffDetector).
Robot facts come from `analysis/profiles.py`: `footprint_radius_m`, `height_m` and the ToF
mounts (`tof_mounts`) are from the CAD for Type A and placeholders for Type B.

## Point clouds

`analysis/pointcloud.py` `frame_cloud(profile, frame)` turns one decoded ToF frame
(`main/host/fleet.py` `unpack_tof`) into points in the robot's body frame, from the sensor
positions in the profile. `cloud.py` is the only file here that calls it. The test page's
**Point cloud** view shows the same points for one robot, so check a robot's clouds there.

**Frame and units**: metres; x forward, y left, z up; origin midway between the wheel contact
points, on the floor, so **z = 0 is the floor** under a level robot. Heading is
counter-clockwise, as in `analysis/odometry.py`.

`frame_cloud` returns `None` for a frame with nothing usable, else:

| Key | Shape | Meaning |
| --- | --- | --- |
| `origin` | `(x, y, z)` | The sensor's position, where its rays start |
| `points` | `[(x, y, z)]` | The nearest usable return in each zone, floor included |
| `weights` | `[w]` in (0, 1] | 1.0 for a good range (status 5), 0.5 for weaker ones (6, 9) |
| `open_dirs` | `[(x, y, z)]` unit | Zones with no target looking between level and one zone up: nothing in range there |
| `t_ms` | float | Robot uptime at the middle of the measurement: `esp_millis` less half the ranging period and the read |

`cloud.py` sorts the points by height. 20 mm < z < chassis height + 30 mm within the map's
range (`max_range_m`, 1.2 m) is an obstacle; below −30 mm the ground ends (a table edge),
which becomes a wall. Every other return, and every open direction, shows its beam crossed the
robot's height band unobstructed, so the floor is free up to the return, the range, or where
the beam rises out of the band. The thresholds are the constants at the top of `cloud.py`.

If clouds ever come from the firmware (a new packet kind), `fleet.py` must decode it and
`cloud.clouds_from_packet` gets one more branch. The rest stays the same.

## Not done yet

- Untested on hardware. No robot is calibrated, so only dry runs are possible.
- Type A's ToF roll (how each sensor is turned about its axis) is assumed to match the previous
  robots. Check it in the test page's Point cloud view: the floor should lie flat at z = 0.
- A robot that has not seen behind itself (a dry run skips the spin) gets the frontier at its
  own back, at cost 0, arrives at once and is sent there again on every plan.
- Robots scan-match against their own maps only. If start-pose errors show as doubled walls,
  match against the shared map next.
- When this works on the robots, delete `main/host/website/`, `main/autonomy/` (after moving
  Safety and CliffDetector here) and `main/host/merged_maps/`.
