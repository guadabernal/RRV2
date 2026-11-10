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
| Map | Each robot's Mapper (odometry, scan matching, log-odds) from `analysis/replay.py`, started at its start pose so all maps share one frame; the shared map is their sum. A replay of the capture runs the same code | `world.py` |
| Spin | A full turn plus 20° in place, in 30° steps; after each the robot stands still and the map takes three sharp frames per sensor | `runner.py` |
| Travel cost | Burgard et al. 2005 deterministic value iteration on a 4 cm grid; a step costs length × smoothed occupancy probability; obstacles and other robots are inflated by the robot's radius | `grid.py` |
| Frontiers | Free cells next to unknown ones (Yamauchi 1997) that a robot can reach, the same set as Keidar & Kaminka's Wavefront Frontier Detector; small clusters dropped, and a failed target left alone for 30 s and then tried again, three times at most | `frontiers.py` |
| Who goes where | Burgard, Moors, Stachniss, Schneider, *Coordinated Multi-Robot Exploration*, IEEE T-RO 2005: Algorithm 1 by default (best utility − cost pair, then nearby frontiers are discounted by P(d) = 1 − d/1.2 m unless a wall is between); Algorithm 2 on the page for comparison | `allocate.py` |
| When to reassign | On arrival, failure, blocking, a robot joining or leaving, a target becoming explored; otherwise every 3 s or 0.3 m driven (the paper's rule) | `mission.py` |
| Arriving | A target is a place and a way to face. At the spot the robot turns to face the unknown side of its frontier (within 10°), stands still, and the map takes three fresh frames per sensor from that view; only then has it arrived. If it cannot face the target or the frames do not come, the target failed. A frontier still there after two such looks from the same spot is given up | `runner.py`, `mission.py` |
| Narrow openings | Frontier behind an opening too narrow for the padded robot (red on the page) is not explored: a robot with nothing reachable goes to the reachable spot nearest it and looks at it the same way. A look that failed does not count: it is tried again after 30 s, three times at most | `mission.py`, `runner.py` |
| Finishing | The mission ends when nothing is left to try and nothing is waiting to be tried again, 2 s after the plan settles. It says which: `complete: no frontier left`, or `explored, with frontier cells unresolved:` and how many are behind narrow openings (looked at, or not), given up after repeated tries, or in groups smaller than the robot. While a failed target waits, the status line says so and the mission stays open | `mission.py` |
| Driving | Steepest descent of the cost gives the path, cut to corners by line of sight; pure pursuit follows it, turning in place when more than 45° off | `grid.py`, `follow.py` |
| Safety | Stale data, stalled wheels and table edges (`main/autonomy`'s rules); stop within 70 mm ahead; back up only as far as just driven; a robot gives way to a lower chip ID within 0.35 m | `safety.py`, `runner.py` |

## Structure

```
explore/
  run.py        web server and routes; wires Fleet -> World -> Mission
  index.html    the page: cards, shared map, one map per robot, overlays drawn from /mission
  world.py      World: every robot's Mapper in the shared frame, PNGs, snapshots for the planner
  grid.py       4 cm planning grid, cost map, value iteration, path extraction
  frontiers.py  frontier cells, clusters, which way to face, places already tried
  allocate.py   Burgard Algorithms 1 and 2
  follow.py     pure pursuit
  mission.py    team phases and the coordinator that publishes each Plan
  runner.py     one robot's state machine: learn, spin, wait, follow, look, hold, recover
  safety.py     per-step checks built on main/autonomy
```

Data flow and threads:

```
robot --TCP--> main/host/fleet.py --on_packet--> World.feed            (each robot's link thread)
                                                   analysis/replay.py Mapper.feed:
                                                   analysis/cloud.py -> LiveMap.add_cloud
Mission thread, 2 Hz:  World.snapshot -> plan_grid -> value_iteration per robot -> frontiers
                       -> Burgard allocation -> paths -> new Plan (replaced whole, never edited)
Runner thread per robot, 10 Hz:  Plan + pose -> state machine -> pure pursuit -> Guard -> fleet.drive_speed
HTTP:  /mission (JSON, polled at 5 Hz), /map/<shared|chip id>.png?extent=x0,x1,y0,y1 (1 Hz)
```

Shared code is only imported: `main/host/fleet.py` and `api.py`, `analysis/` (pointcloud,
cloud, mapping, replay's Mapper, profiles, odometry), and `main/autonomy/` (Safety, CliffDetector).
Robot facts come from `analysis/profiles.py`: `footprint_radius_m`, `height_m` and the ToF
mounts (`tof_mounts`) are from the CAD for Type A and placeholders for Type B.

## Replaying a capture

`python analysis/replay.py data/explore_....jsonl.gz` rebuilds the map of a recorded mission
through the same `Mapper` the mission used, packet by packet in the recorded order, including
the moments a robot stopped to look. The result is the map the mission planned on, provided
`analysis/profiles.py` has not changed since: the capture records each robot's calibration
version and whole profile when it connects, and the code version when recording starts, and the
replay says when the calibration differs. It writes the shared map, the raw hit points, and an
`.npz` holding, per robot, every frame that went into the map (sensor, `seq`, time, and the
pose it was placed at).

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
| `open_dirs` | `[(x, y, z)]` unit | Zones with no target looking between level and one zone up: nothing in range there |
| `t_ms` | float | Robot uptime at the middle of the measurement: `esp_millis` less half the ranging period and the read |

`analysis/cloud.py` sorts the points by height into a `Cloud`. 20 mm < z < chassis height + 30 mm
within the map's range (`max_range_m`, 1.2 m) is an obstacle; below −30 mm the ground ends (a
table edge), which becomes a wall. Every other return, and every open direction, shows its beam
crossed the robot's height band unobstructed, so the floor is free up to the return, the range,
or where the beam rises out of the band. The thresholds are the constants at the top of `cloud.py`.

A `Cloud` keeps where it came from: the robot, sensor and frame `seq`, the zone behind every
row, the calibration version its points were made with, and the decoded frame itself, so any
point leads back to its raw return and that return's quality (`status`, `sigma`, `sig`, `refl`,
`spads`, `amb`). The map does not use the quality yet beyond the status weight.

The map takes a frame only when the robot has moved 2 cm or turned 2° since that sensor's last
one, or has stopped to look (three frames per sensor). Floor drops go in with their frame, under
the same rule, and a frame the map has already seen is dropped.

If clouds ever come from the firmware (a new packet kind), `fleet.py` must decode it and
`cloud.clouds_from_packet` gets one more branch. The rest stays the same.

## Not done yet

- Only `ccac` is calibrated and has driven a mission. The arriving, look and finishing rules
  above have run on recorded data and in a dry harness, not yet on a robot.
- Check every robot's ToF mounts with `analysis/calibrate.py` before trusting its map: `ccac`'s
  middle sensor turned out to look 5° up, which made the floor 0.3 m ahead read as a drop.
- A far, weak floor return can still read as a drop: the zones looking 8° down sometimes range
  0.7 to 1.1 m, to something seen in the floor's reflection, which lands 6 to 12 cm below the
  floor and becomes a wall there. No mount angle fixes that; it needs the sensor model.
- One return makes a cell occupied (+0.9 against a 0.85 threshold) and unknown cells cannot be
  driven through, so a doubtful return can still close an opening.
- The safety stop (`safety.py`) reads the raw zones with the previous robots' layout, not the
  profile's mounts.
- Robots scan-match against their own maps only. If start-pose errors show as doubled walls,
  match against the shared map next.
- When this works on the robots, delete `main/host/website/`, `main/autonomy/` (after moving
  Safety and CliffDetector here) and `main/host/merged_maps/`.
