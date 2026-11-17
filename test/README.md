# Robot test page

Shows which robots are connected and what each sensor reads, and drives them with the
arrow keys. It needs only Python 3.10+; nothing to install.

1. Connect the PC to the router by cable, set up as in `router/README.md`.
2. Run `python test/run.py`.
3. Open http://127.0.0.1:8000 and power on the robots. Each gets a tab on the left.

Click a sensor to see it. A green dot means it reported in the last second.

| Sensor | Display |
| --- | --- |
| ToF | Grey grid of the zones, white near to black at 2 m, with the distance in mm |
| IMU | Arrows for the robot's axes, a heading dial, and the numbers |
| Encoders | Counts and motor PWM for each side |
| Point cloud | The latest frame of every ToF sensor as 3-D points in the robot's frame (`analysis/pointcloud.py`), coloured by height or by sensor, with the robot's footprint, where each sensor sits and looks, and faint lines for zones that saw nothing in range. Drag to turn, scroll to zoom, hover a point for its position. A level floor shows grey at z = 0; floor on one side of a sensor means its `roll_deg` in `analysis/profiles.py` is wrong |

Hold an arrow key, or a button on the page, to drive. Driving goes through the firmware's
speed loop: 0.05 m/s straight and 0.03 m/s per wheel turning (`FORWARD_MPS` and `TURN_MPS` in
`main/host/api.py`). The previous robots needed about 80% raw PWM just to start a wheel, so
the loop is how anything drives gently. A robot marked `speed_control=False` gets raw 80%
instead, which is not gentle. Let go, switch tab or close the page and the robot stops within about 0.4 s.
If the PC or link dies, the firmware's 300 ms lease stops the motors anyway. A wheel with a
wrong sign in `analysis/profiles.py` is stopped after 300 ms and the page shows why.
Nothing stops a robot driving off a table here; `explore/` does that when it drives.

`--record` also writes a capture to `data/` for `analysis/replay.py`.

**Start ToF recording** writes every ToF frame of the robot shown to `data/tof_<robot>_<UTC>.csv` until
**Stop**: one row per zone (and target), with the PC time, the robot's `esp_millis`, ambient (kcps/SPAD),
SPADs enabled, targets detected, distance, status, signal (kcps/SPAD), sigma and reflectance.

## Files

- `run.py`: serves the page; the API is `main/host/api.py` (`/api/cloud` for the point cloud)
- `index.html`: the page

The robot link itself is `main/host/fleet.py`.
