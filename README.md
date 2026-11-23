# RRV2

Small wheeled robots with three ToF sensors and an IMU. Each robot dials the PC over Wi-Fi; the PC
decides what they do. Two projects share the robots and all the code that runs them:

- **`dust/`**: one robot or a team exploring an unstructured space (dust, ground, walls) on its own.
- **`shape/`**: robots finding IR emitters from the ambient IR the ToF sensors read.

Each project keeps its own trials (`data/`), analysis and figures, and its own README.

```
firmware/          runs ON the robot (PlatformIO): sensors, motors with a speed loop, the link to the PC
  bench_tests/     one-file Arduino hardware tests: chip ID and I2C scan, IMU, encoders, motors, ToF, camera
rrv2/              runs on the PC, shared by both projects
  link/            talking to the robots (fleet.py) and recording runs (capture.py)
  robots/          what each robot is (profiles.py) and checking its calibration (calibrate.py)
  sensing/         readings -> point clouds, pose, the evidence map (pointcloud, cloud, odometry, mapping, mapper),
                   the team's maps and where each lies in the team's frame, over the run (team, slam; align scores the matches);
                   which pulsing IR emitters each zone sees (ir)
  explore/         deciding where to go: exploring on their own (planning, frontiers, who goes where), or a
                   set route (route.py); path following, safety, the mission
web/               the website: Test, Explore and Shape tabs, ToF LED viewer (tof_led.html)
dust/              Project 1: analysis/replay.py and experiments.py, routes/, data/runs/, data/notes.md, figures/, archive/ (earlier runs)
shape/             Project 2: analysis/ (tof, led, stand, bearings), transmitter/ (the emitter's Uno), routes/, data/tof/,
                   data/runs/, data/notes.md, figures/
docs/              robots.md (robots and calibration), router_notes.md (network), structure.html (how it fits together),
                   slam.md (the pose graph)
.private/          this machine only, ignored by git: flash backups (they hold the Wi-Fi credentials), CAD
```

## The website

1. Connect the PC to the router by cable, set up as in `docs/router_notes.md`.
2. `python web/server.py` (add `--record dust` or `--record shape` to save the run to that project's `data/runs/`).
   Needs numpy and scipy (`pip install -r requirements.txt`, which adds matplotlib for the analysis and
   pyserial for the shape project's emitter).
3. Open http://127.0.0.1:8000 and power on the robots.

**Test** shows which robots are connected and what each sensor reads: the ToF zone grids, the IMU,
the encoders, a 3-D point cloud and, on robots with one, the camera. Hold the arrow keys to drive
through the firmware's speed loop; let go and the robot stops. **Start ToF recording** writes every
ToF frame of the robot shown to `shape/data/tof/`, which the **ToF LED viewer** loads.

**Explore** runs the connected robots one of two ways, picked under **run**:
- **explore on their own**: Start, and each spins in place, then goes to frontiers chosen so they
  spread out until nothing reachable is left, then drives home.
- **a route** from a project's `routes/` folder: each robot drives its set course in straight legs,
  the same every run, and stops where anything gets in its way, saying why. The map shows the route,
  and where to place and face each robot, before Start. The format is in `rrv2/explore/route.py`.

**starting poses** says what the page knows of where the robots were put down:
- **unknown** (the default): nothing. Each robot starts on a map of its own, and the maps are joined
  where what the robots see overlaps clearly enough. Until then the shared map shows only the map of
  the robot with the lowest chip ID, and the robots spin and wait: nothing yet drives a robot to find overlap, so starts that
  see nothing in common, or only repeated maze cells, leave the team waiting, saying so. Leave each
  robot room to turn all the way round.
- **rough estimates**: the poses entered on each robot's card. The search for overlap starts there
  (and looks everywhere if nothing fits near), and a sure match outweighs them. A route always uses
  its own start poses this way.

As the robots go, a pose graph (`rrv2/sensing/slam.py`, `docs/slam.md`) works out where each map
lies among the others' and how each robot's pose drifted, as a correction for every moment of the
run, and the maps are made again with it. The robots stop while that happens. Each robot card shows
how sure its pose is, and the map draws it as a dashed ellipse; both come from noise assumed, not
measured. Robots keep further apart the less sure they are of each other.

A robot sent to look at something doubtful carries on while it is still doubtful and the robot can
get there, whatever the frontier does meanwhile. The run is called
complete only with no frontier and no doubt left, and the maps joined; it is checked again once
the robots are home, as they see more on the way.

Either way the robots map as they go, and `--record` keeps the run. Robots must
be marked `calibrated` in `rrv2/robots/profiles.py` to drive; others can only dry run (plan without
driving, push them by hand). Driving a robot from the Test tab takes it out of the mission.
**STOP ALL** at the top always works, and the firmware's 300 ms lease stops a robot if the PC or the
link dies.

**Shape** runs stand trials of the IR emitters (server started with `--record shape`): say where the stand
holds the emitter, Start trial, let it pulse, End trial. Each trial is marked in the capture, and while one is
open the page shows the emitter IDs each sensor decodes. How to run them is in `shape/README.md`.

## Analysis

```
python dust/analysis/replay.py dust/data/runs/<run>.jsonl.gz        # rebuild a run's map, report on it, draw it
python dust/analysis/replay.py --slam dust/data/runs/<run>.jsonl.gz  # ...solving the pose graph afresh (2 min for 11_19_1924)
python dust/analysis/replay.py --slam --unknown-starts dust/data/runs/<run>.jsonl.gz  # ...with no start poses
python dust/analysis/replay.py --align dust/data/runs/<run>.jsonl.gz # ...with the earlier rigid fit instead, to compare
python dust/analysis/experiments.py dust/data/runs/<run>.jsonl.gz   # replay it every way above and compare: maps, metrics.csv
python shape/analysis/tof.py shape/data/tof/11_16_1744.csv          # draw a ToF recording
python shape/analysis/led.py shape/data/tof/11_16_1749.csv          # the ToF LED viewer's analysis as paper figures
python shape/analysis/stand.py shape/data/runs/<run>.jsonl          # stand trials: emitter IDs, bearings, edge timing
python rrv2/robots/calibrate.py dust/data/runs/*.jsonl.gz           # check ToF mounts and odometry against runs
```

Figures go in the project's `figures/`, named after the run and what they show: `<run>_map.png` is the
map a run built; `raw_runs/` holds what each run collected (`_points`, `_motion`, `_zones`);
`experiments/<run>/` the map of each experiment, all of them side by side (`all.png`) and their numbers
(`metrics.csv`). Runs are named by the local date and time they started, month_day_HHMM.

A replay lays the maps as the capture says the mission did, with the code as it is now. It follows
what the robots did: it cannot show where different code would have sent them.

## Firmware

From `firmware/`: `pio run -e plus -t upload` over USB, or `pio run -e plus_ota -t upload --upload-port
rrv2-<chip id>.local` over Wi-Fi with `RRV2_OTA_PASSWORD` set. Copy `include/robot_local.example.h`
to `include/robot_local.h` and fill in the Wi-Fi network, fleet token and OTA password first.
