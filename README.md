# RRV2

Small wheeled robots with three ToF sensors and an IMU that map a space together. Each robot dials
the PC over Wi-Fi; the PC decides what they do.

| Folder or file | What it is |
| --- | --- |
| `firmware/` | Robot firmware (PlatformIO): sensors, motors with a speed loop, the link to the PC |
| `host/` | PC side, used by everything below: the robot link (`fleet.py`), each robot's profile and calibration (`profiles.py`), point clouds (`pointcloud.py`, `cloud.py`), odometry, the evidence map (`mapping.py`) and the pose and map fed one packet at a time (`mapper.py`) |
| `explore/` | How the robots explore: planning grid, frontiers, who goes where, path following, the guard, the mission |
| `web/` | The website: one server, a Test tab and an Explore tab |
| `analysis/` | Post-processing of recorded runs, and every figure in `analysis/figures/` |
| `arduino/` | One-file hardware tests: chip ID and I2C scan, IMU, encoders, motors, ToF, camera |
| `data/` | Recorded runs and ToF recordings, with `data/notes.md` saying what each one is |
| `robots.md` | The robots and their calibration |
| `router_notes.md` | Network setup |
| `structure.html` | How it all fits together, with diagrams (`structure_diagrams.py` draws them) |

## The website

1. Connect the PC to the router by cable, set up as in `router_notes.md`.
2. `python web/server.py` (add `--record` to save the run to `data/runs/`). Needs numpy and scipy.
3. Open http://127.0.0.1:8000 and power on the robots.

**Test** shows which robots are connected and what each sensor reads: the ToF zone grids, the IMU,
the encoders, a 3-D point cloud and, on robots with one, the camera. Hold the arrow keys to drive
through the firmware's speed loop; let go and the robot stops. **Start ToF recording** writes every
ToF frame of the robot shown to `data/tof/`.

**Explore** maps the space with the connected robots: Start, and each spins in place, then goes to
frontiers chosen so they spread out until nothing reachable is left, then drives home. Robots must
be marked `calibrated` in `host/profiles.py` to drive; others can only dry run (plan without
driving, push them by hand). Driving a robot from the Test tab takes it out of the mission.
**STOP ALL** at the top always works, and the firmware's 300 ms lease stops a robot if the PC or the
link dies.

## Analysis

```
python analysis/replay.py data/runs/11_16_2140.jsonl.gz    # rebuild a run's map, report on it, draw it
python analysis/calibrate.py data/runs/*.jsonl.gz          # check ToF mounts and odometry against runs
python analysis/tof.py data/tof/11_16_1744.csv             # draw a ToF recording
```

Figures are named after the run and what they show: `analysis/figures/<run>_map.png` is the map a
run built; `analysis/figures/raw_runs/` holds what each run collected (`_points`, `_motion`,
`_zones`). Runs are named by the local date and time they started, month_day_HHMM.

## Firmware

From `firmware/`: `pio run -e plus -t upload` over USB, or `pio run -e plus_ota -t upload --upload-port
rrv2-<chip id>.local` over Wi-Fi with `RRV2_OTA_PASSWORD` set. Copy `include/robot_local.example.h`
to `include/robot_local.h` and fill in the Wi-Fi network, fleet token and OTA password first.
