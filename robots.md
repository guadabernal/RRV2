# Robots

There are two types of robot. A robot is identified by its chip ID, not its IP address.
Type B production is paused, so a robot with no recorded type defaults to Type A.
The code reads these facts from `analysis/profiles.py`, so keep the two in step.

| | Type A | Type B |
| --- | --- | --- |
| Shape | wide | compressed |
| Chip IDs | `68b639d9b4dc`, `ccac39d9b4dc`, `f0b239d9b4dc`, `b0f21aad4f7c` | not recorded |
| Board and build | not recorded | not recorded |
| ToF sensors and mounting | three VL53L5CX, positions from the CAD (`structure.html`); roll not checked | not recorded |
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

Until a value is set, `analysis/profiles.py` uses a placeholder from the previous robots,
so a wheel may run backwards and maps will be wrong. Try each robot with its wheels off the
ground first; the speed loop stops a wrong-signed wheel after 300 ms. No robot may run
`main/autonomy` or `explore/` (except as a dry run) until its type is marked `calibrated`.
`explore/` also needs each type's `footprint_radius_m` (circle around the axle centre containing the
chassis: the room it takes to turn on the spot), `outline_m` (how far the chassis reaches from the
axle centre every 22.5 degrees, counter-clockwise from straight ahead: what the guard checks and,
to the sides, the room it takes to drive on) and `height_m` (top of the chassis). Type A, from
the top view in `structure.html`: 71 mm (the back of the case); 41.5 mm to the front, 42.4 mm to
each side at the wheels, 70.6 mm to the back; 62 mm (the wheel tops). Type B: placeholders, and no
outline, so the circle is used for everything.

`tof_mounts` in `analysis/profiles.py` says where each ToF sensor sits (position, the way it
looks, tilt, and roll about its own axis); `analysis/pointcloud.py` builds point clouds from it.
Type A's positions are from the CAD. Its roll is assumed to be the previous robots' (0): open the
test page's Point cloud view with the robot on a clear floor, and the floor should lie flat and
grey at z = 0. If one sensor's floor shows on a side instead, set that sensor's `roll_deg`
(the profile explains the values). Type B uses the previous robots' layout as a placeholder.

`python analysis/calibrate.py data/explore_*.jsonl.gz` checks a robot against its captures without
a tape measure: where each sensor puts the floor (it must be z = 0) and the pitch and roll that
would put it there, whether the encoders and the IMU agree in turns, and whether the range ahead
shrinks by the distance driven. It only reports. On the three captures of 2026-11-10, `ccac`:

- Sensor B put the floor 11 mm low, 30 mm at worst, and 91% of its frames read as a floor drop
  0.3 m ahead. It looks about 5° up (fits between -4.2° and -5.8° across the captures), now in its
  profile; the floor then lies within 3 mm and 1% of frames read a drop.
- Sensors A and C put the floor within 6 mm with the CAD mounts. The fits suggest a few degrees of
  roll (A about -3.5°, C about +3.7°) but disagree between captures, so the profile keeps 0.
- Turning: the IMU and the encoders agree within 1.5% (track 50.7 mm against 50.0 in the profile).
- Distance: only three short straight runs (0.22 m in all), reading about 0.85 m per metre of odometry.
  Too little to act on: drive it straight at a wall for a metre or so and run the check again.

Maze run of 2026-11-10, `ccac` alone (`data/explore_20261110T234807Z.jsonl.gz`):

- The map drifted. The robot hit a wall, and when it came back near its start the map showed the
  same wall twice, about 5-10 cm apart. Neither the encoders nor the IMU had drifted: the scan
  matcher pushed the pose (`phase2_plan.md`, section 1.2). Placed by odometry alone, the same walls
  lie within 7 mm of each other across the whole run. The matcher has been removed.
- `calibrate.py` on this capture: turning 906° by the IMU against 887° by the encoders (a track of
  48.9 mm would make them agree); distance 1.02 m per metre of odometry, from three short straight
  runs (0.28 m); the floor within 3 mm for all three sensors, but sensor A read a floor drop in 41%
  of frames (B 6%, C 7%; 2-3% each with the robot standing still before the run). That 41% is the
  13 minutes before Start, while the robot was being handled; `calibrate.py` now uses only frames
  taken within 3 s of the wheels turning, and reads 1% for each sensor on this capture.
- The IMU board's +z axis points forward: it reads +0.12 m/s2 as the robot sets off and -0.13 as
  it stops (`imu_forward` in the profile). With it the collision reads as the nose 9° up and the
  right side 16° up, which is the right front corner riding onto the wall end.

Straight drives at a wall, 2026-11-10, `ccac` (`data/fleet_20261111T005505Z.jsonl.gz` and
`data/fleet_20261111T010241Z.jsonl.gz`): driven forward through the test page from
about 1.2 m to 0.14 m on a hallway floor, twice. The angle to the wall at the start and end comes
from sensors A, B and C together (fits within 1-3 mm):

| Run | Turn by the walls | IMU | Encoders | Toward the wall / odometry |
| --- | --- | --- | --- | --- |
| 1 | 18.5° left | 18.8-19° left | 2.8° right (18181 left, 18142 right) | 1.095 / 1.127 m |
| 2 | 14.6° left | 13.7° left | 3.4° right (17530 left, 17482 right) | 1.073 / 1.089 m |

- Asked to drive straight, the robot curves left, 15-18° over about 1.1 m. The IMU sees the turn;
  the encoder counts do not, and read a slight right turn instead.
- Distance is close: a path bending 15-18° covers about 1-2% less ground toward the wall than its
  length, which accounts for most of the difference. `calibrate.py`'s distance check reads 0.94 on
  run 1 because it treats these curved runs as straight.
- Standing still for 60 s before run 1, the IMU heading did not move (0.00°).
- `calibrate.py` now fits the curve separately (IMU turn = a × encoder turn + k × distance) and
  allows for the heading in the distance check: it reads 0.96 and 0.99 on these two drives, and a
  curve of 0.4° per metre in the maze against 14 to 22° per metre here. The curve depends on the
  floor, so no calibration removes it; heading comes from the IMU only. This floor is not one the
  robots have to work on.

Phase 2 maze run, 2026-11-11, `ccac` alone, code `8f9a4ec` (`data/explore_20261111T042902Z.jsonl.gz`).

Observed during the run:

- The robot did not seem to move correctly: nowhere near as smooth or as fast as before.
- It is not known whether the slower motion let the IMU drift. Whatever correction is applied was
  not enough: the software thought the gap was smaller than it is, and although the robot had plenty
  of space, it did not go through it.
- Suggestion: a smaller clearance for driving forward than for turning in place, since the robot is
  not round.

From the recording (`analysis/replay.py`):

- 61 s in all: the spin took 38.6 s, then about 21 s of exploring in three follow-and-look rounds.
  It drove 0.27 m and ended 0.14 m from its start; while following a path it averaged 0.044 m/s
  (cruise is 0.06).
- It ended "explored, with frontier cells unresolved": 55 behind something doubtful, looked at twice
  and still doubtful, and 6 in groups smaller than the robot. The openings to the north and the
  south-east corridor were left as suspect cells, so it never drove through them.
- The guard read a cliff at 57.7 s and the way blocked at 58.4 s, just before the end.
- The walls are single lines. Things seen again 10 s or more later lie 13 mm apart (median), 90%
  within 73 mm, and the report shows no pose trouble.

Phase 2 maze run, 2026-11-11 (second), `ccac` alone, code `1906b3c`
(`data/explore_20261111T214342Z.jsonl.gz`). From the recording (`analysis/replay.py`):

- 134 s in all: the spin took 25 s, then 108 s of exploring. It covered the whole maze (the loop
  round the centre wall and the north room); the wheels travelled 3.3 m, the spin included.
- The wheels slipped 63 mm that was seen and left out of the pose, 2% of their travel. It never
  tilted more than 4°, the IMU was never stale, and the guard never stopped it.
- The walls are single lines, also where it passed its start again. Things seen again 10 s or more
  later lie 3 mm apart (median), 90% within 35 mm.
- Three looks at a doubt, each recorded: at 40 s more ground came into reach (the south corridor);
  at 76 s still doubtful; at 91 s nothing there, which opened the way north. Between 59 and 93 s it
  changed target several times ("doubt moved on") before that.
- It ended "explored", `complete` false: 37 frontier cells with no way to them a robot could fit
  through. 33 of them are free cells beside holes in the east wall and its north corner, which the
  robot saw only from across the arena; 4 are by the north room's wall end (`phase3_plan.md`,
  section 1). No opening inside the maze was left untried.

Home-and-heading test (test 1), attempt of 2026-11-11, `ccac` alone, code `d8a9862`
(`data/explore_20261112T025916Z.jsonl.gz`, cut to this attempt). Not completed: it stopped before
going home, so nothing was measured against the tape. From the recording:

- The spin took the wheels round 773° and the robot 380° (IMU).
- From 40 to 166 s it explored normally: the IMU and the wheels agree on every turn within about
  10%, and it made six looks (more ground twice, something there twice, still doubtful, not seen).
- From 172 s it did not move again. In the next 47 s of following, the left wheel turned 1.14 m and
  the right 0.10 m. The IMU read no turn, and all three sensors read the same 11-20 cm in every row.
  It never tilted, and the guard never stopped it.
- Three turns in place to face a target (219, 258 and 296 s) each ran the wheels about 200° of turn
  with no turn by the IMU and no change in any sensor. After the third it stopped: "could not turn
  to face the target, 3 times in a row" (304 s).
- `analysis/replay.py`: 22% of the wheel travel was slip left out of the pose (2% on the run before),
  and the north part of the map is skewed.
- Checked straight after, from the test page: no problem with the wheels or motors. Turning in
  place for 2 s each way, both wheels turned about 50 mm in opposite directions, and the robot
  turned 80° left and 87° right by the IMU, about 70% of what the wheels give.
- From 172 to 219 s the PC asked for a hard turn (one wheel 18,391 counts, the other 1,763) and
  the encoders counted 18,325 and 1,621, within 8% of what was sent; the robot did not turn. The
  pursuit kept asking for the turn because the heading never changed. So the commands were carried
  out as far as the motor shafts, where the encoders are, and the motion was lost between them and
  the floor. Each wheel carried half the load in the bench check; here one wheel did all the work.
- What the PC side lacks: nothing notices that commanded motion is not happening. It drove for
  47 s, then tried three turns, with no turn by the IMU, and took 130 s to give up. A check such as
  "a turn commanded and none seen by the IMU for 2 s: stop and report" would catch it at once.

`68b6` on the ground, 2026-11-16, hallway floor (`data/fleet_20261117T014831Z.jsonl.gz`,
`data/fleet_20261117T015710Z.jsonl.gz`), driven straight from the test page:

- With `min_pwm` 20 the right wheel ran 8% more counts than the left (5,029 against 4,657 over 30 cm,
  three runs) and the robot curved left: its PWM sat on the floor of 20 while the speed loop wanted
  less. With `min_pwm` 10 (as `ccac`) the two wheels count within 0.3%.
- Distance: 30 cm by the encoders against 31.5 cm by tape, and about 101 cm of path against 100.5 cm
  over 1 m: 3,100 counts per turn is within about 1%.
- With equal counts it still curved right on this floor: 37° over 1 m (93 cm forward, 35 cm to the
  right by tape), then 80° on the next run. The right gearmotor's output shaft had play and was
  replaced; after that 43° (about 25 cm to the right), most of it in the second half metre. The
  IMU agreed with the tape each time; on the maze floor the wheels and the IMU agree (below).
- ToF: `analysis/calibrate.py` puts the floor at +4, +1 and +2 mm (A, B, C; 7 mm at worst) with the
  CAD mounts, so the profile keeps them. The turning and distance parts of that capture are not
  usable: the robot was handled during the turns.
- The IMU board is mounted upside down compared with `ccac` (gravity on -y, not +y); its z still
  points forward. Nothing needs changing: heading comes from the quaternion and "up" is learned at
  rest. A short check standing still: 0.03° in 10 s.

Explore runs, 2026-11-16, code `df07217`, one robot each. During `68b6`'s run the maze floor was
slightly lifted in one place; it was flattened before `ccac`'s runs, and nothing else changed.

- `68b6` (`data/explore_20261117T022533Z.jsonl.gz`, map `data/explore_20261117T022533Z.png`):
  `complete`, no frontier left, home in 143 s; it believed it ended 8 mm and 3.2° from its start.
  Slip 3% of the wheel travel, walls single lines (3 mm, 90% within 19 mm). At 74-86 s it rode up
  about 3° on the lifted floor (under the 4° contact threshold), then the left wheel pushed while the
  robot did not turn; it was lifted free at about 84 s, before the 3 s stuck check fired.
- `ccac`, first attempt: stopped 16 s into the spin, "encoder data stale". Every kind of packet
  stopped for 0.7 s and then 1.0 s at once, with the signal at -48 dBm; a link stall, not a sensor.
  Not kept.
- `ccac` (`data/explore_20261117T024001Z.jsonl.gz`, map `data/explore_20261117T024001Z.png`): went
  home after 82 s, "explored, with frontier cells unresolved": 113 behind something doubtful,
  looked at twice; 19 with no way a robot could fit; 1 too small. The doubt is a line of suspect
  cells across the north room just past the west end of the centre wall, between the robot and the
  whole east part; `68b6` had driven through that place. The two looks came from 148° and 160°,
  nearly the same side. Home within 1 mm and 1° by its own pose. Slip 2%, walls 3 mm.

What these runs showed, worked out from the recordings on 2026-11-17 (`phase3_plan.md`, Stage 0d):

- The line of doubt was the floor. The row of zones that looks nearly level returned from 20 to
  35 cm away, at that place only, from both of `ccac`'s standing spots and for `68b6` too; drawn at
  the middle of the zone that is 20 to 27 mm up, a hair over the 20 mm that makes a return a thing,
  though the zone reaches down to about 1 cm there. Something low was there in both runs (`68b6`
  stood 2.5° nose up on it); how high, the recordings cannot say. From 25 cm nothing sees through
  those cells, so the doubt stayed. `68b6` met the same line and got through because its next look
  spot happened to be 8 cm nearer, where the line cleared.
- `ccac`'s first look opened up ground, so it set no side for the second to keep away from; the
  second came from the same spot; then the new doubt took the ground away again and the first look
  was counted as failed after all. Two failed looks: home.
- `68b6` on the lifted floor, 80 to 87 s: twice it swung left at 55 to 80°/s while driving a
  right-hand arc, the left wheel turning without moving it; it drove on at the third try.
- `68b6`'s track in turns: 50.3 to 51.1 mm over the first 74 s (63 mm on the lifted floor, 56 mm
  after it). `calibrate.py` on the whole run says 58 mm; that is the slip, not the robot.
- The pose check, live for the first time: for `68b6`, 90% of things seen again lie within 19 mm
  with it and 33 mm without; for `ccac` 20 and 21 mm.

ToF recordings for a marker test, 2026-11-16, `68b6` (`data/marker_testing/`): the test page's
**Start ToF recording** button, one CSV per recording with every zone of every frame, ambient
(kcps/SPAD) included (`test/README.md`). The three smallest files are a few frames each.

## Adding a robot

1. Flash `arduino/connection_test`; it prints the chip ID as `efuse_mac`.
2. Add the chip ID to `ROBOTS` in `analysis/profiles.py`, as `TYPE_A` or `TYPE_B`.
3. Add it to the table above.

The firmware builds are `plus` (XIAO ESP32S3 Plus, three ToF, WT901) and `cam` (XIAO ESP32S3
Sense, two ToF, no IMU). Their pin maps in `main/include/boards/` are from the previous
robots, so confirm them before flashing a new type.

There is no battery telemetry: a low battery can look like a connection or motor fault.
The previous robots are recorded in git history at `788e862`.
