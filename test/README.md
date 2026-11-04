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

Hold an arrow key, or a button on the page, to drive. Driving goes through the firmware's
speed loop: 0.05 m/s straight and 0.03 m/s per wheel turning (`FORWARD_MPS` and `TURN_MPS` in
`main/host/api.py`). The previous robots needed about 80% raw PWM just to start a wheel, so
the loop is how anything drives gently. A robot marked `speed_control=False` gets raw 80%
instead, which is not gentle. Let go, switch tab or close the page and the robot stops within about 0.4 s.
If the PC or link dies, the firmware's 300 ms lease stops the motors anyway. A wheel with a
wrong sign in `analysis/profiles.py` is stopped after 300 ms and the page shows why.
Nothing stops a robot driving off a table here; `main/autonomy` does that when it drives.

`--record` also writes a capture to `data/` for `analysis/replay.py`.

## Without hardware

`python test/run.py --sim 3` runs the same page against pretend robots in a box, using
the real protocol. `python test/selftest.py` checks the whole path automatically.

## Files

- `run.py`: serves the page; the API is `main/host/api.py`
- `index.html`: the page
- `fake_robot.py`: the pretend robot
- `selftest.py`: the automatic check

The robot link itself is `main/host/fleet.py`.
