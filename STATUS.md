# Fleet status — 2026-09-22

Four robots. All share one firmware source tree, one private network header
(`include/robot_local.h`, git-ignored), and one fleet server. Robots are
identified by chip ID; IPs come from the router's DHCP and can change, the
`rrv2-<id>.local` name does not.

## Robots

| Robot | Chip ID | Board / env | ToF | IMU | Motors + encoders | Camera | Wi-Fi / OTA |
|---|---|---|---|---|---|---|---|
| 1 | `ccac39d9b4dc` | Plus / `rrv2` | 3 of 3 ranging; sleep/wake verified | **working** over SPI, game rotation vector at 100 Hz, yaw sign checked (+90 on a left quarter turn); offline after an OTA until a battery power cycle | verified; speed loop holds both wheels within 3.5 % on a 1.5 s straight pulse | — | working, antenna on; on the current firmware (2026-09-23) |
| 2 | `68b639d9b4dc` | Plus / `rrv2` | 3 of 3 ranging | not talking: asserts INT, answers on no interface | not yet tested | — | working |
| 3 | `f0b239d9b4dc` | Plus / `rrv2` | 3 of 3 ranging (sensor A's board was replaced; the old one is dead) | not talking: asserts INT, SPI returns garbage | not yet tested | — | working, antenna on |
| 4 "CAM" | `70b48b0af6e8` | Sense / `rrv2_cam` | 2 of 2 ranging | none fitted | verified, drives straight | **live MJPEG** at `http://<robot>/` (Play/Pause, port 81 stream); new OV3660 module; not in the fleet protocol | working, antenna on |

Last known addresses on the bench router: robot 1 `192.168.8.164`, robot 2
`192.168.8.104`, robot 3 `192.168.8.194`, robot 4 `192.168.8.201`.

## What is verified end to end

- Cold and warm boots on every robot: sensors self-assign addresses, the
  robot joins Wi-Fi, connects to the fleet server, streams state at 20 Hz and
  every ToF sensor at 10 Hz, and takes over-the-air updates (`rrv2_ota`,
  `rrv2_cam_ota`). A stalled or missing sensor no longer affects any of that.
- Robot 1: BNO085 rotation vector, gyro, and accelerometer at ~100 Hz over
  the fleet link after a cold power-up.
- Robot 4: camera streams 10 fps over Wi-Fi with Play/Pause and sensor standby;
  motors pulsed on the camera build (2026-09-22).
- Robot 1 on the current build from a cold power-up: all three ToF at 10 Hz,
  IMU at 100 Hz, motors pulsed over Wi-Fi (2026-09-21).
- Robots 1 and 4: motors driven over Wi-Fi and USB, encoders counting, the
  chassis goes straight on L +80 / R -80. Four DRV8410 controller boards
  tested, all equivalent.
- Host: fleet server, GUI with a per-sensor ToF selector, captures with IMU
  and multi-sensor ToF, 49 offline tests passing.

## Critical details

- **Credentials** live only in `include/robot_local.h` (Wi-Fi, fleet token,
  OTA password, router admin password). Losing it means reflashing every robot
  over USB with a new copy. The fleet server needs the same token in
  `RRV2_FLEET_TOKEN`; OTA needs the password in `RRV2_OTA_PASSWORD`.
- **ToF ENABLE switch** on the Plus robots must be at 0 V (on) or no sensor
  answers. The firmware waits 3 s for it at boot and keeps checking every 3 s.
- **Robot 1's IMU only starts from a cold power-up** of the sensor rail: its
  RST line does not reboot the chip, so after any ESP32 reboot (OTA, USB
  reconnect) switch the battery off and on or the IMU stays offline. The
  fleet HELLO omits the IMU bit when this happens.
- **IMU jumpers**: the BNO085 boots in SPI mode only with PS0 and PS1 tied
  high. Robot 1's are bridged. Robots 2 and 3 show the "asserts INT, no valid
  data" signature that robot 1 had before bridging; check those first.
- **Sensor rail**: on the Plus carriers the sensors run from the XIAO's 3.3 V
  regulator (about 700 mA). Three ranging sensors plus Wi-Fi are near its
  limit; a sag resets sensors back to 0x29, which the firmware recovers from
  but which looks like a random sensor dropout in captures.
- **No battery telemetry** (no free pin). A drained pack looks like a robot
  that never joins Wi-Fi; the boot banner's `last_reset=BROWN-OUT` line is the
  only hint. Robot 1's pack drained fully on 2026-09-19 and again while
  idle on 2026-09-22.
- **Sensors range only while a host is collecting** (2026-09-23 build, on
  robot 1): with no fleet session and no USB host the ToF sensors are
  stopped and asleep and the IMU reports at 4 Hz; the radio uses modem sleep,
  11 dBm and batched packets. Verified on robot 1: the sensors woke and
  ranged at 10 Hz on two consecutive connections after idling. Before this build a powered robot ran three
  ranging sensors, the IMU at 100 Hz and a wide-awake radio from boot, which
  is what drained robot 1's full pack while it sat idle on 2026-09-22. Idle
  draw is now the ESP32 plus the radio; still switch robots off overnight.
- **Motors need about 80 % raw PWM to start moving**; 40 % does not
  overcome stiction. The firmware speed loop ramps through that on its own;
  the profile's `min_pwm` (40 for robot 1) is only a floor. Forward on robot
  1 is left -, right + with the left encoder counting up and the right
  counting down while rolling forward (2026-09-22). The motors were swapped
  again on 2026-09-23 and the swap crossed the sides: the driver's left
  channel now drives the chassis-right wheel and its encoder. Robot 1's
  profile carries `swap_sides: true` with the signs in chassis terms
  (forward = left -, right +; left encoder counts up, right counts down);
  the host maps sides to channels at the wire. A straight drive with equal
  counts cannot reveal a side swap; command one side faster and watch which
  way the robot turns. A wrong sign stops that wheel after 300 ms and is
  logged.
- **Camera heat**: the OV3660 module runs hot at full rate. The firmware keeps
  it at 10 MHz and 10 fps and puts it in standby when paused or idle; open the
  viewer only while watching.
- **Wheel-speed control** (2026-09-23, verified on robot 1): the H-bridge
  is driven symmetrically and a 100 Hz per-wheel PI loop in the firmware
  holds a commanded speed in encoder counts/s (`DRIVE_SPEED`), with signs
  and gains loaded by `CONFIG` from the profile. On the bench a 1.5 s pulse
  at 2500 counts/s gave 4160 / 4017 counts (left / right, forward-corrected),
  with the loop settling at about 50 % duty on the left and 54 % on the
  right; the same test with raw ±80 % PWM the day before gave 4133 / 5577
  and a visible curve. Robot 4 has not run the test yet.
- **State packets arrive at about 16 Hz, not 20**: reading three ToF sensors
  takes about 0.7 s of every second of loop time and a long read delays the
  50 ms state timer (p90 gap 89 ms, worst 230 ms). Within the host's 350 ms
  staleness limit; moving the ToF reads into the ToF task would fix it.
- **Sensor addresses are volatile**: they survive ESP32 resets and LPn
  toggles but not a sensor power cycle. The bench sketch's `SEL` hold is
  saved to flash and skips the sequence at boot until `INIT`; don't leave a
  robot on the bench sketch by mistake.

## Not done yet

- Flash the 2026-09-23 firmware to robots 2, 3 and 4 and run the
  straight-line pulse on robot 4: `motor_pulse.py --robot 70b48b0af6e8
  --speed 2500 --seconds 1.5 --signs=<motor L,R,encoder L,R> --gains 0.02,0.01,0.05,40
  --pulses FORWARD:1,1`; matching left/right counts is the pass mark (robot
  1 passed).
- `configs/fleet.local.json`: robot 1 is calibrated from measured floor runs
  on 2026-09-23 (62 mm wheels, 6 cm track as measured between the wheels,
  3151 / 3068 counts per turn left / right, the right wheel covering about
  2.7 % more ground per count). Confirm the track is centre-to-centre.
  Robot 4 has signs and gains only; robots 2 and 3 have no profile yet.
- **Closed-loop 0.5 m forward works on robot 1** (2026-09-23,
  `host/bench/forward_test.py`): reached in 5.2 s, odometry 0.488 m forward
  and 0.002 m sideways against 0.48 m and 0.015 m left measured on the
  floor; heading held within 1 degree at cruise and the run looked smooth. Open-loop
  pulses still drift a few centimetres over 0.66 m (one wheel breaks free
  first; on a 6 cm track 3 mm of head start is 3 degrees), which the
  waypoint controller's heading feedback removes. In the last 5 cm both
  wheels sit at the 20 % floor, so the heading can wander a few degrees
  there; the gyro heading planned next will show whether that is real.
- **Gyro heading in the odometry** (2026-09-23): the host takes heading from
  the IMU yaw (game rotation vector, no magnetometer) whenever a sample under
  250 ms old exists and from the encoders otherwise; distance is always from
  the encoders. On the 0.5 m run the gyro was used for 95 of 97 steps and
  agreed with the encoder heading within a degree (+1.8 vs +2.7 at the end),
  odometry 0.486 m forward, 0.001 m sideways. `host/bench/heading_watch.py`
  checks the yaw sign by hand-turning the robot.
- **A fresh fleet connection sometimes drops within its first second** and
  reconnects two seconds later (seen twice on 2026-09-23, "connection closed:
  369 bytes read on a total of 1239 expected"). The connect burst (drained IMU
  ring, three ToF frames, held log lines) is the suspect; not yet fixed. Bench
  scripts must follow the new session.
- The first closed-loop run exposed a speed-loop bug (floor applied in the
  output's sign plus integral wind-up drove a wheel backwards at 40 % during
  the approach); fixed the same day with anti-windup, a floor that follows
  the target, and coasting instead of reverse drive.
- IMU sample batching: the 100 packets/s cost the other streams a few percent.
- Camera frames from robot 4 into the fleet protocol (the HTTP stream exists).
- Robot 2 and 3 IMUs; robot 2 and 3 motor tests.
- A first fleet connection after boot was seen to drop once and reconnect;
  not yet investigated.

## How to check a robot

```bash
# over Wi-Fi: 40 s capture, shows the boot sequence log if the robot just booted
RRV2_FLEET_TOKEN=... host/.venv-fleet/bin/python host/fleet_server.py --headless --bind 192.168.8.2
# over USB: boot log and banner
python host/bench/serial_log.py /dev/cu.usbmodemXXXX --baud 921600 --seconds 40 --send BANNER --after 30
# drive one robot's wheels by chip ID (wheels free or supervised)
RRV2_FLEET_TOKEN=... python host/bench/motor_pulse.py --robot ccac39d9b4dc
```
