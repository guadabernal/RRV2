# RRV2

Small wheeled robots with three ToF sensors and an IMU. Each robot dials the PC over Wi-Fi; the PC
decides what they do. Two projects share the robots and all the code that runs them:

- **`dust/`**: one robot or a team exploring an unstructured space (dust, ground, walls) on its own.
- **`shape/`**: robots finding IR emitters from the ambient IR the ToF sensors read: the IR LEDs along a vine
  robot, switched from this PC, and which LED is where (`shape/README.md`, "The vine experiments").

Each project keeps its own trials (`data/`), analysis and figures, and its own README.

```
firmware/          runs ON the robot (PlatformIO): sensors, motors with a speed loop, the link to the PC
  bench_tests/     one-file Arduino hardware tests: chip ID and I2C scan, IMU, encoders, motors, ToF, camera
rrv2/              runs on the PC, shared by both projects
  link/            talking to the robots (fleet.py) and recording runs (capture.py)
  robots/          what each robot is (profiles.py) and checking its calibration (calibrate.py)
  sensing/         readings -> point clouds, pose, the evidence map (pointcloud, cloud, odometry, mapping, mapper),
                   the team's maps and where each lies in the team's frame, over the run (team, slam; align scores the matches);
                   when an IR emitter pulses, in which zones, and which LED it is (ir); where each LED of a vine is,
                   from a run and the emitter's schedule (leds)
  explore/         deciding where to go: exploring on their own (planning, frontiers, who goes where), or a
                   set route (route.py); path following, safety, the mission; what a robot does about an IR
                   emitter it sees (irhold.py: freeze, or turn to centre it)
  emitters/        the vine's IR LEDs: the flashing schemes (schemes.py) and the link to the Arduino Mega that
                   switches them and says when (link.py)
  figures.py       the style every figure of both projects is drawn in
web/               the website: Test, Explore and Shape tabs
dust/              Project 1: analysis/replay.py and experiments.py, data/runs/, data/notes.md, figures/, archive/ (earlier runs)
shape/             Project 2: analysis/ (tof, led, freezes, stand, bearings; vine, material, synthetic for the vine experiments),
                   transmitter/ (the emitters' Uno sketches, and mega_emitter: the vine's LED driver), data/tof/,
                   data/runs/, data/emitter/ (the LED driver's own logs), data/vine.json (the vine's layout), data/notes.md,
                   figures/, archive/ (the 2026-11-16 bench tests)
tests/             python -m pytest tests: the emitter link against a pretend Mega, turning to an emitter; pretend_robot.py,
                   a robot that is not there, for rehearsing a run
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

Nothing is said of where the robots were put down. Each starts on a map of its own, and the maps are joined
where what the robots see overlaps clearly enough. Until then the shared map shows only the map of the robot
with the lowest chip ID, and the robots spin and wait: nothing yet drives a robot to find overlap, so starts
that see nothing in common, or only repeated maze cells, leave the team waiting, saying so. With two robots in
the maze this did not hold on 2026-11-23 and 24: the maps were joined in the wrong place or the join was
dropped (`dust/data/notes.md`, `docs/session_2026-11-23.md`). Leave each robot room to turn all the way round.

As the robots go, a pose graph (`rrv2/sensing/slam.py`, `docs/slam.md`) works out where each map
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
server's capture for the whole session. **on IR** (only when **record to** is shape; dust runs have no emitters) says what a
robot does when it sees an IR emitter pulse (a sharp rise of at least **rise** kcps/SPAD in a few zones): carry on;
**freeze**, stand still until none has pulsed for 10 s; or **turn to centre it**, turn on the spot until the emitter is
straight ahead, watch it for **watch** seconds (creeping up to it first if **approach to** is set) and carry on
(`rrv2/explore/irhold.py`, `rrv2/explore/runner.py`). With **only in step with the emitter**, a pulse counts only if the
emitter driver switched an LED on just before, so a robot's own ToF light off metal starts nothing. Robots must
be marked `calibrated` in `rrv2/robots/profiles.py` to drive on their own. **STOP ALL** at the top always works: it
stops every robot and clears the maps, so the next Start begins afresh (the run stays in its capture). The
firmware's 300 ms lease stops a robot if the PC or the link dies.

**drive: by hand** starts a run in which nothing plans: pick a robot under **arrow keys drive** and hold the arrow
keys. The run is mapped and recorded as any other until STOP ALL. Picking a robot there, or driving it from the
Test tab, in the middle of exploring takes it out of the mission; when the last robot has been taken over, the
run carries on by hand with its map and its capture. Nothing guards a robot driven by hand.

The rest of that bar is for the shape project's vine experiments (`shape/README.md`): **vine experiment** sets what
a run of each planned experiment needs, **label** and **note** go into the capture, and **flash the LEDs** starts the
scheme set on the Shape tab a set time after Start and ends it with the run. With **keep moving when the map is done**
a robot with nothing left to explore does not go home: it drives to the place farthest from where it has been lately,
and on to the next, until it is stopped, so it is still on the move when the LEDs come on. The top bar shows which
LEDs are lit.

**Shape** has the vine's IR emitter at the top: the Arduino Mega on this PC that switches the LEDs (`--emitter`:
its port, `auto` to find it, `sim` for a pretend one, `none`). Connect it, say how the LEDs are wired, click an LED
to switch it by hand, play a flashing scheme, and keep the vine's layout (which LED is where along it). Every
change of the LEDs goes into the run's capture at the time it happened, and into the driver's own log in
`shape/data/emitter/`.

Below it are the experiments the shape project still needs on a stand. For now that is one, the angle test:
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
python dust/analysis/video.py dust/data/runs/<run>.jsonl.gz --phone <phone video> --phone-from <s> [--slam]  # maps beside the phone video, 3x
python shape/analysis/tof.py shape/data/tof/<run>.csv                # draw a ToF recording
python shape/analysis/led.py shape/data/tof/<run>.csv                # the LED bench tests of 2026-11-16 as paper figures
python shape/analysis/freezes.py shape/data/runs/<run>.jsonl        # a moving run's freezes for IR: footprint, bearing, which LED
python shape/analysis/stand.py shape/data/runs/<captures>           # the angle test: bearings against the stand, at each distance
python shape/analysis/vine.py shape/data/runs/<run>.jsonl            # a vine run: which LED is where, the map, own reflections
python shape/analysis/material.py <recordings>                       # does a ToF sensor range to a material, or through it
python rrv2/robots/calibrate.py dust/data/runs/*.jsonl.gz           # check ToF mounts and odometry against runs
```

Figures go in the project's `figures/`, named after the run and what they show: `<run>_map.png` is the
map a run built; `raw_runs/` holds what each run collected (`_points`, `_motion`, `_zones`);
`experiments/<run>/` the map of each experiment, all of them side by side (`all.png`) and their numbers
(`metrics.csv`). Runs are named by the local date and time they started, month_day_HHMM. Every figure is
drawn in one style, `rrv2/figures.py`: at the size it is printed in a two-column IEEE paper, with no title,
and with the robots as Robot 1, Robot 2 in the order the team holds them (the order `replay.py` reports them in).

A replay lays the maps as the capture says the mission did, with the code as it is now. It follows
what the robots did: it cannot show where different code would have sent them.

## Firmware

From `firmware/`: `pio run -e plus -t upload` over USB, or `pio run -e plus_ota -t upload --upload-port
rrv2-<chip id>.local` over Wi-Fi with `RRV2_OTA_PASSWORD` set. Copy `include/robot_local.example.h`
to `include/robot_local.h` and fill in the Wi-Fi network, fleet token and OTA password first.
