# Robots

There are two types of robot. A robot is identified by its chip ID, not its IP address.
Type B production is paused, so a robot with no recorded type defaults to Type A.
The code reads these facts from `analysis/profiles.py`, so keep the two in step.

| | Type A | Type B |
| --- | --- | --- |
| Shape | wide | compressed |
| Chip IDs | `68b639d9b4dc`, `ccac39d9b4dc`, `f0b239d9b4dc` | not recorded |
| Board and build | not recorded | not recorded |
| ToF sensors and mounting | not recorded | not recorded |
| IMU | not recorded | not recorded |
| Motors + encoders | mirrored: one motor runs inverted, and which one varies by robot | not recorded |
| Camera | not recorded | not recorded |

## Calibration

| | Wheel | Track | Counts per turn L / R | Motor signs L / R | Encoder signs L / R | Sides swapped |
| --- | --- | --- | --- | --- | --- | --- |
| Type A | not measured | not measured | not measured | per robot | per robot | not measured |
| `ccac39d9b4dc` | | | | +1 / -1 | -1 / +1 | |
| Type B | not measured | not measured | not measured | not measured | not measured | not measured |

Until a value is set, `analysis/profiles.py` uses a placeholder from the previous robots,
so a wheel may run backwards and maps will be wrong. Try each robot with its wheels off the
ground first; the speed loop stops a wrong-signed wheel after 300 ms. No robot may run
`main/autonomy` or `explore/` (except as a dry run) until its type is marked `calibrated`.
`explore/` also needs each type's `footprint_radius_m` (circle around the axle centre containing the
chassis) and `height_m` (top of the chassis). Type A: 71 mm (the back of the case) and 62 mm (the
wheel tops). Type B: placeholders.

## Adding a robot

1. Flash `arduino/connection_test`; it prints the chip ID as `efuse_mac`.
2. Add the chip ID to `ROBOTS` in `analysis/profiles.py`, as `TYPE_A` or `TYPE_B`.
3. Add it to the table above.

The firmware builds are `plus` (XIAO ESP32S3 Plus, three ToF, WT901) and `cam` (XIAO ESP32S3
Sense, two ToF, no IMU). Their pin maps in `main/include/boards/` are from the previous
robots, so confirm them before flashing a new type.

There is no battery telemetry: a low battery can look like a connection or motor fault.
The previous robots are recorded in git history at `788e862`.
