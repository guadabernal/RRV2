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
                   when an IR emitter pulses, in which zones, and which LED it is (ir)
  explore/         deciding where to go: exploring on their own (planning, frontiers, who goes where), or a
                   set route (route.py); path following, safety, the mission
web/               the website: Test, Explore and Shape tabs
dust/              Project 1: analysis/replay.py and experiments.py, data/runs/, data/notes.md, figures/, archive/ (earlier runs)
shape/             Project 2: analysis/ (tof, led, freezes, stand, bearings), transmitter/ (the emitters' Uno sketches), data/tof/,
                   data/runs/, data/notes.md, figures/, archive/ (the 2026-11-16 bench tests)
docs/              robots.md (robots and calibration), router_notes.md (network), structure.html (how it fits together),
                   slam.md (the pose graph)
.private/          this machine only, ignored by git: flash backups (they hold the Wi-Fi credentials), CAD, phone videos cut to runs
```

## The website

1. Connect the PC to the router by cable, set up as in `docs/router_notes.md`.
2. `python web/server.py` (add `--record dust` or `--record shape` to save the run to that project's `data/runs/`).
   Needs numpy and scipy (`pip install -r requirements.txt`, which adds matplotlib for the analysis).
3. Open http://127.0.0.1:8000 and power on the robots.

**Test** shows which robots are connected and what each sensor reads: the ToF zone grids, the IMU,
the encoders, a 3-D point cloud and, on robots with one, the camera. Hold the arrow keys to drive
through the firmware's speed loop; let go and the robot stops. **Start ToF recording** writes every
ToF frame of the robot shown to `shape/data/tof/` (`shape/analysis/tof.py` draws one).

**Explore**: tick the robots and press Start. Each spins in place, then goes to frontiers chosen so the
robots spread out until nothing reachable is left, then drives home. The status line and each robot's card
say what it is doing (looking around, exploring, receiving IR, waiting, going home), and the legend beside
the shared map is the figures' own.

**Two or more robots are placed on marks** (ticked by default): in a row, 30 cm apart, facing the same way,
in chip ID order, each to the right of the one before; the page says which goes where. Their maps lie where the
marks say and nothing moves them, as in the first two-robot run (`11_19_1924`). A robot a few degrees off its
mark draws its walls beside the other's (9 cm at the far end of a corridor, for 4.5 degrees, in that run).

Unticked, or with one robot, nothing is said of where the robots were put down, and a pose graph lays the maps.
Each robot starts on a map of its own, and the maps are joined where what the robots see overlaps clearly
enough. Until then the shared map shows only the map of the robot with the lowest chip ID, and each robot
explores its own map (its own panel shows its frontiers, target and path). A robot on another map is known only
as what the sensors see of it: it is kept off like anything else in the way, and drawn into the map as that.
With two robots in the maze this did not hold on 2026-11-23 and 24: the maps were joined, dropped and joined
again, once a maze cell out, and the robots held each other up or drove into each other's space
(`11_24_0009`). Leave each robot room to turn all the way round.

Where the pose graph lays the maps (`rrv2/sensing/slam.py`, `docs/slam.md`), it works out where each map
lies among the others' and how each robot's pose drifted, as a correction for every moment of the
run, and the maps are made again with it. The robots stop while that happens. Each robot card shows
how sure its pose is, and the map draws it as a dashed ellipse; both come from noise assumed, not
measured. Robots keep further apart the less sure they are of each other.

A robot sent to look at something doubtful carries on while it is still doubtful and the robot can
get there, whatever the frontier does meanwhile. The run is called
complete only with no frontier and no doubt left, and the maps joined; it is checked again once
the robots are home, as they see more on the way.

The robots map as they go, and every Start is recorded, from Start to the mission's end: in a capture
of its own in the project picked under **record to** (`dust/` or `shape/` `data/runs/`), or with `--record` in the
server's capture for the whole session. With **freeze for IR** ticked (only when **record to** is shape, where it ticks itself; dust runs have no emitters),
a robot that sees an IR emitter pulse (a sharp rise of at least **rise** kcps/SPAD in a few zones) stands still
until none has pulsed for 10 s, then carries on (`rrv2/explore/irhold.py`). Robots must
be marked `calibrated` in `rrv2/robots/profiles.py` to drive. Driving a robot from the Test tab takes it out
of the mission. **STOP ALL** at the top always works: it stops every robot and clears the maps, so the next
Start begins afresh (the run stays in its capture). The firmware's 300 ms lease stops a robot if the PC or
the link dies.

**Shape** holds the experiments the shape project still needs on a stand. For now that is one, the angle test:
the bearing to an IR emitter at 5 cm and 10 cm. Say where the stand holds the emitter, Start trial, let it pulse,
End trial; each trial is a capture of its own in `shape/data/runs/`, and the page shows how brightly each sensor
sees the emitter and how many placements each has so far. How to run it is in `shape/README.md`.

## Analysis

```
python dust/analysis/replay.py dust/data/runs/<run>.jsonl.gz        # rebuild a run's map, report on it, draw it
python dust/analysis/replay.py --slam dust/data/runs/<run>.jsonl.gz  # ...solving the pose graph afresh (2 min for 11_19_1924)
python dust/analysis/replay.py --slam --unknown-starts dust/data/runs/<run>.jsonl.gz  # ...with no start poses
python dust/analysis/replay.py --align dust/data/runs/<run>.jsonl.gz # ...with the earlier rigid fit instead, to compare
python dust/analysis/experiments.py dust/data/runs/<run>.jsonl.gz   # replay it every way above and compare: maps, metrics.csv
python shape/analysis/tof.py shape/data/tof/<run>.csv                # draw a ToF recording
python shape/analysis/led.py shape/data/tof/<run>.csv                # the LED bench tests of 2026-11-16 as paper figures
python shape/analysis/freezes.py shape/data/runs/<run>.jsonl        # a moving run's freezes for IR: footprint, bearing, which LED
python shape/analysis/stand.py shape/data/runs/<captures>           # the angle test: bearings against the stand, at each distance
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
