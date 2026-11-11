# RRV2

| Folder | What it is |
| --- | --- |
| `test/` | Build and debug page: which robots are connected, every sensor's reading, arrow-key driving. `python test/run.py` |
| `explore/` | The robots map a space together: spin, coordinated frontier exploration, live maps. `python explore/run.py` |
| `main/` | Robot firmware (PlatformIO), and `main/host/`: the robot link (`fleet.py`) both pages use |
| `analysis/` | Robot profiles (`profiles.py`, including where each ToF sensor sits), point clouds (`pointcloud.py`, `cloud.py`), odometry, the evidence map (`mapping.py`), replay of captures in `data/` through the same code the mission runs, with a report on each run (`replay.py`), and a check of a robot's ToF mounts and odometry against captures (`calibrate.py`) |
| `arduino/` | Single-purpose bring-up sketches |
| `router/` | Network setup |

`robots.md` lists the robots and their calibration. The two pages share the robot port, so run one at a time.
