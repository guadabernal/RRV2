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
  sensing/         readings -> point clouds, pose (odometry, then matching against the walls), the evidence map and what has appeared
                   or gone in it (pointcloud, cloud, odometry, matching, mapping, mapper),
                   the team's maps and where each lies in the team's frame, over the run (team, slam; align scores the matches);
                   the ambient IR of each zone against its background (ir); which LED of a vine a light is, with no clock
                   shared with the emitter (beacons); where each LED is, and what lies behind the vine (leds), and that as
                   a run goes on, from what has been seen by then (locate)
  explore/         deciding where to go: exploring on their own (planning, frontiers, who goes where), or a
                   set route (route.py); path following, safety, the mission; what a robot does about an IR
                   emitter it sees (irhold.py: turn to centre it, read it, carry on); two processes beside the server's, so that
                   nothing slow holds up the robots: the pose graph (graphwork.py) and the vine's LEDs (vinewatch.py)
  emitters/        the vine's IR LEDs: the flashing schemes (schemes.py) and the link to the Arduino Mega that
                   switches them and says when (link.py)
  figures.py       the style every figure of both projects is drawn in
web/               the website: Test, Explore and Shape tabs
dust/              Project 1: analysis/replay.py and experiments.py, data/runs/, data/notes.md, figures/, archive/ (earlier runs)
shape/             Project 2: beacons.md (what the vine's LEDs flash and how a robot reads them), experiments.md (the next runs),
                   analysis/ (vine, overhead, live, targets, schemes_trial, synthetic, video; tof and led for the bench), transmitter/mega_emitter (the vine's LED driver),
                   routes/, data/runs/, data/truth/ (the robot's path and the LEDs' places, from the overhead videos), data/emitter/ (the LED driver's own logs),
                   data/tof/, data/vine.json (the vine's layout), data/notes.md, figures/, archive/ (the 2026-11-16 bench tests,
                   the Uno sketches of 2026-11-23)
tests/             python -m pytest tests: the flashing schemes and the emitter link against a pretend Mega, turning to an
                   LED and reading it, placing the LEDs from a pretend run, the pose and what moves in the map, keeping on the move; pretend_robot.py, a robot
                   that is not there, for rehearsing a run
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
say what it is doing (looking around, exploring, turning to or watching IR, waiting, going home), and the legend beside
the shared map is the figures' own.

Nothing is said of where the robots were put down. Each starts on a map of its own, and the maps are joined
where what the robots see overlaps clearly enough. Until then the shared map shows only the map of the robot
with the lowest chip ID, and the robots spin and wait: nothing yet drives a robot to find overlap, so starts
that see nothing in common, or only repeated maze cells, leave the team waiting, saying so. With two robots in
the maze this did not hold on 2026-11-23 and 24: the maps were joined in the wrong place or the join was
dropped (`dust/data/notes.md`, `docs/session_2026-11-23.md`). Leave each robot room to turn all the way round.

As the robots go, a pose graph (`rrv2/sensing/slam.py`, `docs/slam.md`) works out where each map
lies among the others' and how each robot's pose drifted, as a correction for every moment of the
run, and the maps are made again with it, in a process of its own; the robots stop for the moment the maps change over. Each robot card shows
how sure its pose is, and the map draws it as a dashed ellipse; both come from noise assumed, not
measured. Robots keep further apart the less sure they are of each other.

A robot sent to look at something doubtful carries on while it is still doubtful and the robot can
get there, whatever the frontier does meanwhile. The run is called
complete only with no frontier and no doubt left, and the maps joined; it is checked again once
the robots are home, as they see more on the way.

The robots map as they go, and every Start is recorded, from Start to the mission's end: in a capture
of its own in the project picked under **record to** (`dust/` or `shape/` `data/runs/`), or with `--record` in the
server's capture for the whole session. **on IR** (only when **record to** is shape; dust runs have no emitters) says what a
robot does when it sees an IR emitter (a rise of at least **rise** kcps/SPAD along one bearing in two frames running):
carry on; or **turn to centre it**, turn on the spot until the emitter is straight ahead, watch it (for **watch** seconds
at most, creeping up to it first if **approach to** is set) and carry on (`rrv2/explore/irhold.py`, `rrv2/explore/runner.py`).
With **read the LEDs' words** each light is read against the code book of the scheme set on the Shape tab: which LED it
is, with no clock shared with the emitter (`rrv2/sensing/beacons.py`, `shape/beacons.md`); a robot then goes on as soon as
its LED has a name, and every 2 s the LEDs are placed on the shared map from what has been seen by then, with the vine between
them (`rrv2/sensing/locate.py`). Robots must
be marked `calibrated` in `rrv2/robots/profiles.py` to drive on their own. **STOP ALL** at the top always works: it
stops every robot and clears the maps, so the next Start begins afresh (the run stays in its capture). The
firmware's 300 ms lease stops a robot if the PC or the link dies.

**drive: a set route** drives each robot along a course from a project's `routes/` folder, the same every run
(`rrv2/explore/route.py`): put each robot on its start, facing as the route says. **drive: by hand** starts a run in
which nothing plans: pick a robot under **arrow keys drive** and hold the arrow
keys. The run is mapped and recorded as any other until STOP ALL. Picking a robot there, or driving it from the
Test tab, in the middle of exploring takes it out of the mission; when the last robot has been taken over, the
run carries on by hand with its map and its capture. Nothing guards a robot driven by hand.

The rest of that bar is for the shape project's vine experiments (`shape/README.md`): **vine experiment** sets what
a run of each needs, **label** and **note** go into the capture, and **flash the LEDs** starts the
scheme set on the Shape tab a set time after Start and ends it with the run. With **keep moving when the map is done**
a robot with nothing left to explore does not go home: it drives to the place farthest from where it has been lately,
and on to the next, until it is stopped, so it is still on the move when the LEDs come on. The top bar shows which
LEDs are lit.

**Shape** has the vine's IR emitter at the top: the Arduino Mega on this PC that switches the LEDs (`--emitter`:
its port, `auto` to find it, `sim` for a pretend one, `none`). Connect it, say how the LEDs are wired, click an LED
to switch it by hand, play a flashing scheme, and keep the vine's layout (which LED is where along it). Every
change of the LEDs goes into the run's capture at the time it happened, and into the driver's own log in
`shape/data/emitter/`: for checking afterwards, since a robot is told only the LEDs' code book.

## Analysis

```
python dust/analysis/replay.py dust/data/runs/<run>.jsonl.gz        # rebuild a run's map, report on it, draw it
python dust/analysis/replay.py --slam dust/data/runs/<run>.jsonl.gz  # ...solving the pose graph afresh (2 min for 11_19_1924)
python dust/analysis/replay.py --slam --unknown-starts dust/data/runs/<run>.jsonl.gz  # ...with no start poses
python dust/analysis/replay.py --align dust/data/runs/<run>.jsonl.gz # ...with the earlier rigid fit instead, to compare
python dust/analysis/experiments.py dust/data/runs/<run>.jsonl.gz   # replay it every way above and compare: maps, metrics.csv
python dust/analysis/video.py dust/data/runs/<run>.jsonl.gz --phone <phone video> --phone-from <s> [--slam]  # maps beside the phone video, 3x
python shape/analysis/tof.py shape/data/tof/<run>.csv                # draw a ToF recording
python shape/analysis/led.py shape/archive/2026-11-16/tof/<run>.csv  # the LED bench tests of 2026-11-16 as paper figures
python shape/analysis/vine.py shape/data/runs/<run>.jsonl.gz         # a vine run: which LED is which and where, the vine in the map
python shape/analysis/live.py shape/data/runs/<run>.jsonl.gz         # play a run through the live code: does this computer keep up?
python shape/analysis/targets.py <captures>                          # one ToF target a zone against two
python shape/analysis/overhead.py track <run> --video <phone video> --start <s>  # the robot's true path, from the overhead video (needs OpenCV)
python shape/analysis/overhead.py score                              # the robot's pose against it, every run tracked
python shape/analysis/wheels.py <run> ... [--old <run> ...]          # how well the wheels carried it: slip, stalls, shaking; one wheel set against another
python shape/analysis/growth.py <run>                                # a vine that grows: what the map held to have appeared, against the vine's true outline from the video
python shape/analysis/body.py <run> [--pose video]                   # the vine told from the walls by what returns: its cells, its centreline and tip over the run, the LEDs by their bearings
python shape/analysis/bodyfilm.py <run> --phone <phone video>        # ...beside the phone video, as the run went
python shape/analysis/schemes_trial.py                               # flashing schemes held against each other, with no robot
python shape/analysis/video.py shape/data/runs/<run>.jsonl.gz --phone <phone video>  # a run beside its video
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
to `include/robot_local.h` and fill in the Wi-Fi network, fleet token and OTA password first. `plus_two` and
`plus_two_ota` are the same firmware with two targets asked of every ToF zone instead of one (`shape/experiments.md`).
