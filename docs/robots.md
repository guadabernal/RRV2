# Robots

There are two types of robot. A robot is identified by its chip ID, not its IP address.
Type B production is paused, so a robot with no recorded type defaults to Type A.
The code reads these facts from `rrv2/robots/profiles.py`, so keep the two in step.

| | Type A | Type B |
| --- | --- | --- |
| Shape | wide | compressed |
| Chip IDs | `68b639d9b4dc`, `ccac39d9b4dc`, `f0b239d9b4dc`, `b0f21aad4f7c` | not recorded |
| Board and build | not recorded | not recorded |
| ToF sensors and mounting | three VL53L5CX, positions from the CAD (`docs/structure.html`); roll not checked | not recorded |
| IMU | not recorded | not recorded |
| Motors + encoders | mirrored: one motor runs inverted, and which one varies by robot | not recorded |
| Camera | not recorded | not recorded |

## Calibration

| | Wheel | Track | Counts per turn L / R | Motor signs L / R | Encoder signs L / R | Sides swapped |
| --- | --- | --- | --- | --- | --- | --- |
| Type A | 62 mm (CAD) | 48.4 mm (CAD) | not measured | per robot | per robot | not measured |
| `ccac39d9b4dc` | | 50 mm in turns | 3120 / 3120 | -1 / +1 | +1 / -1 | yes |
| `ccac39d9b4dc` ToF | A and C as the CAD; B looks 5° up (`pitch_deg=-5`) | | | | | |
| `68b639d9b4dc` | | 50 mm in turns | 3100 / 3100 (within 1% on 1 m) | -1 / +1 | +1 / -1 | no |
| `68b639d9b4dc` ToF | as the CAD (floor within 4 mm) | | | | | |
| `b0f21aad4f7c` | | | | -1 / +1 | +1 / -1 | yes (by the encoders, wheels off; not yet checked by eye) |
| Type B | not measured | not measured | not measured | not measured | not measured | not measured |

Left and right are the chassis sides, after any swap.

Until a value is set, `rrv2/robots/profiles.py` uses a placeholder from the previous robots, so a
wheel may run backwards and maps will be wrong. Try each robot with its wheels off the ground
first; the speed loop stops a wrong-signed wheel after 300 ms. No robot may drive itself from
the Explore tab (except as a dry run) until its type is marked `calibrated`.

Exploring also needs each type's `footprint_radius_m` (circle around the axle centre containing the
chassis: the room it takes to turn on the spot), `outline_m` (how far the chassis reaches from the
axle centre every 22.5 degrees, counter-clockwise from straight ahead: what the guard checks and,
to the sides, the room it takes to drive on) and `height_m` (top of the chassis). Type A, from
the top view in `docs/structure.html`: 71 mm (the back of the case); 41.5 mm to the front, 42.4 mm to
each side at the wheels, 70.6 mm to the back; 62 mm (the wheel tops). Type B: placeholders, and no
outline, so the circle is used for everything.

`tof_mounts` in `rrv2/robots/profiles.py` says where each ToF sensor sits (position, the way it looks,
tilt, and roll about its own axis); `rrv2/sensing/pointcloud.py` builds point clouds from it. Type A's
positions are from the CAD. Its roll is assumed to be the previous robots' (0): open the Test
tab's Point cloud view with the robot on a clear floor, and the floor should lie flat and grey at
z = 0. If one sensor's floor shows on a side instead, set that sensor's `roll_deg` (the profile
explains the values). Type B uses the previous robots' layout as a placeholder.

`python rrv2/robots/calibrate.py dust/data/runs/<run>.jsonl.gz` checks a robot against its captures without
a tape measure: where each sensor puts the floor (it must be z = 0) and the pitch and roll that
would put it there, whether the encoders and the IMU agree in turns, and whether the range ahead
shrinks by the distance driven. It only reports.

### What the checks found

`ccac`:
- Sensor B put the floor 11 mm low, 30 mm at worst, and read a floor drop 0.3 m ahead in 91% of
  its frames. It looks about 5° up (fits between -4.2° and -5.8°), now in its profile; the floor
  then lies within 3 mm. Sensors A and C put the floor within 6 mm with the CAD mounts. The fits
  suggest a few degrees of roll (A about -3.5°, C about +3.7°) but disagree between captures, so
  the profile keeps 0.
- Turning: the IMU and the encoders agree within 1.5% (track 50.7 mm against 50.0 in the profile).
- The IMU board's +z axis points forward (`imu_forward` in the profile): it reads +0.12 m/s² as
  the robot sets off and -0.13 as it stops.
- Asked to drive straight, it curves left 14 to 22° per metre on the hallway floor and 0.4° per metre
  on the maze floor. The IMU sees the curve; the encoders do not (they even read a slight right
  turn). The curve depends on the floor, so no calibration removes it: heading comes from the IMU
  only (`dust/archive/2026-11-09_to_11-16/notes.md`, runs `11_10_1955` and `11_10_2002`).
- The gyro reads about 0.12° a second standing still, the same in every run of 2026-12-14 and 15. The IMU's own heading
  takes off part of it, or none: its heading was 6 to 30° off after 5 to 7 minutes. So the PC adds up the gyro itself and
  learns the bias whenever the robot stands still (`rrv2/sensing/odometry.py`): leave it standing 10 s before Start.

`68b6`:
- ToF: the floor at +4, +1 and +2 mm (A, B, C; 7 mm at worst) with the CAD mounts.
- `min_pwm` 10: at 20 the right wheel ran 8% more counts than the left and the robot curved.
- 3,100 counts per turn is within about 1% against a tape. Track in clean turns 50.3 to 51.1 mm;
  `calibrate.py` on a whole run can read more (58 mm on `11_16_2125`) when the wheels slip.
- The IMU board is mounted upside down compared with `ccac` (gravity on -y, not +y); its z still
  points forward. Nothing needs changing: heading comes from the quaternion and "up" is learned at
  rest. Standing still it drifted 0.03° in 10 s.
- The right gearmotor's output shaft had play and was replaced on 2026-11-16.

## Adding a robot

1. Flash `firmware/bench_tests/connection_test`; it prints the chip ID as `efuse_mac`.
2. Add the chip ID to `ROBOTS` in `rrv2/robots/profiles.py`, as `TYPE_A` or `TYPE_B`.
3. Add it to the table above.

The firmware builds are `plus` (XIAO ESP32S3 Plus, three ToF, WT901) and `cam` (XIAO ESP32S3
Sense, two ToF, no IMU). Their pin maps in `firmware/include/boards/` are from the previous
robots, so confirm them before flashing a new type.

There is no battery telemetry: a low battery can look like a connection or motor fault.
The previous robots are recorded in git history at `788e862`.
