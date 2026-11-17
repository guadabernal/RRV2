# Data notes

- `runs/`: captures from `python web/server.py --record`, gzipped. Each holds every packet every robot sent,
  every command sent to them, and the mission's decisions. Rebuild and draw one with
  `python analysis/replay.py data/runs/<run>.jsonl.gz`.
- `tof/`: ToF recordings from the Test tab, one row per zone and target of every frame. Draw one with
  `python analysis/tof.py data/tof/<run>.csv`.

Names give the local date and time a recording started, as month_day_HHMM. A second recording in the same
minute gets `_2`. Figures for every run are in `analysis/figures/`.

## Runs

| Run | Robot | Code | What | Outcome |
| --- | --- | --- | --- | --- |
| `11_9_2346` | ccac | before 0f9f519 | First explore runs, two missions | No reachable frontier left |
| `11_9_2353` | ccac | before 0f9f519 | Explore | No reachable frontier left |
| `11_10_0006` | ccac | before 0f9f519 | Explore | Stopped |
| `11_10_1848` | ccac | 0f9f519 | Maze | Hit a wall end; map drifted (see below) |
| `11_10_1955` | ccac | none recorded | Driven straight at a wall by hand, hallway floor | Curves left 18.5° over 1.1 m |
| `11_10_2002` | ccac | none recorded | Same again | Curves left 14.6° |
| `11_10_2329` | ccac | 8f9a4ec | Maze | Drove 0.27 m in 61 s, wheels slipping; gave up on two openings |
| `11_11_1643` | ccac | 1906b3c | Maze, new layout with an L-shaped inner wall | Explored the whole arena in 134 s |
| `11_11_2159` | ccac | d8a9862 | Maze, then home | Explored, then stood with its wheels turning for 130 s and gave up |
| `11_16_2048` | 68b6 | none recorded | Driven straight by hand, hallway floor | Encoder and tape check |
| `11_16_2057` | 68b6 | none recorded | Same, longer | Curves right; gearmotor replaced |
| `11_16_2125` | 68b6 | df07217 | Maze, then home | Complete, home in 143 s |
| `11_16_2140` | ccac | df07217 | Maze, then home | Went home at 82 s with the east half unexplored |

**11_10_1848** (maze). The map drifted: when the robot came back near its start, it showed the same wall
twice, 5 to 10 cm apart. Neither the encoders nor the IMU had drifted. The scan matcher had pushed the pose;
placed by odometry alone, the walls lie within 7 mm of each other over the whole run, so the matcher was
removed. The IMU turned 906° against the encoders' 887°. The collision reads as the nose 9° up and the right
side 16° up: the right front corner rode onto a wall end that had left every sensor's view.

**11_10_1955, 11_10_2002** (driven straight at a wall, about 1.2 m to 0.14 m, twice). The angle to the wall
at the start and end comes from sensors A, B and C together, fitting within 1-3 mm:

| Run | Turn by the walls | IMU | Encoders | Toward the wall / odometry |
| --- | --- | --- | --- | --- |
| 11_10_1955 | 18.5° left | 18.8-19° left | 2.8° right | 1.095 / 1.127 m |
| 11_10_2002 | 14.6° left | 13.7° left | 3.4° right | 1.073 / 1.089 m |

The IMU sees the curve and the encoders do not, so heading comes from the IMU only. Standing still for 60 s,
the IMU heading did not move.

**11_10_2329** (maze). The spin took 38.6 s, then about 21 s of exploring. The wheels slipped: the encoders'
turn was 1.5 to 1.9 times the IMU's. The openings to the north and the south-east corridor were left as
suspect cells (55 frontier cells behind something doubtful, looked at twice), so it never drove through them.
Observed: the robot moved much less smoothly than before.

**11_11_1643** (maze). Spin 25 s, then 108 s of exploring. It covered the loop round the centre wall and the
north room, with no contact, guard stop or tilt. Slip was 2% of wheel travel. Things seen again 10 s or more
later lie 3 mm apart (median), 90% within 35 mm. It ended with 37 unresolved frontier cells, 33 of them beside
holes in the east wall seen only from across the arena. Walls seen at a slant read short: 7.6% at 55-65° and
17% at 65-75°.

**11_11_2159** (maze, then home; the capture is cut to this attempt). The spin took the wheels round 773° and
the robot 380°. It explored normally from 40 to 166 s. From 172 s it stopped moving. Over the next 47 s the
left wheel turned 1.14 m and the right 0.10 m, while the IMU read no turn. Three turns in place to face a target
failed, and it stopped at 304 s: "could not turn to face the target, 3 times in a row". 22% of the wheel
travel was slip. Checked straight after from the test page: wheels and motors fine.

**11_16_2048, 11_16_2057** (68b6, hallway floor, driven straight). With `min_pwm` 20 the right wheel ran 8%
more counts than the left; with 10 the two count within 0.3%. Measured against a tape, 3,100 counts per turn
is within about 1%. With equal counts it still curved right on this floor: 37° over 1 m, then 80°. The right
gearmotor's shaft had play and was replaced; after that it curved 43°. The IMU agreed with the tape each time.

**11_16_2125** (68b6, maze, then home). Complete, with no frontier left, home in 143 s; it believed it ended
8 mm and 3.2° from its start. Slip 3%, walls single lines. During this run the maze floor was slightly lifted
in one place. At 74-86 s it rode up about 3° there, then the left wheel pushed while the robot did not turn,
until it was lifted free.

**11_16_2140** (ccac, maze, then home). An earlier attempt stopped 16 s into the spin with "encoder data
stale": every kind of packet stopped for 0.7 s and then 1.0 s at once, a link stall. It was not kept. The floor
had been flattened before this run. It went home after 82 s, with 113 frontier cells behind a line of suspect
cells across the north room. That line was the floor: the near-level row of zones drew a low rise 20 to 35 cm
away as a thing 2 cm up. Since then a return counts as a thing only when its whole zone is above 2 cm. Home was
within 1 mm and 1° by its own pose.

## ToF recordings

`11_16_1739` to `11_16_1842_2`: 68b6, a marker test from the Test tab's ToF recording, ambient included.
`11_16_1739`, `11_16_1739_2` and `11_16_1842` are a few frames each.
