# Fleet status — 2026-09-22

Four robots. All share one firmware source tree, one private network header
(`include/robot_local.h`, git-ignored), and one fleet server. Robots are
identified by chip ID; IPs come from the router's DHCP and can change, the
`rrv2-<id>.local` name does not.

## Robots

| Robot | Chip ID | Board / env | ToF | IMU | Motors + encoders | Camera | Wi-Fi / OTA |
|---|---|---|---|---|---|---|---|
| 1 | `ccac39d9b4dc` | Plus / `rrv2` | 3 of 3 ranging | **working** over SPI | verified, drives straight | — | working, antenna on; on the current firmware (2026-09-21) |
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
  only hint. Robot 1's pack drained fully on 2026-09-19.
- **Motors need about 80 % PWM to start moving**; 40 % does not overcome
  stiction. The fleet profile defaults (25 % min, 55 % max) are below that
  and must be raised before waypoint tests. Forward is left +, right -;
  both encoders count down when rolling forward.
- **Camera heat**: the OV3660 module runs hot at full rate. The firmware keeps
  it at 10 MHz and 10 fps and puts it in standby when paused or idle; open the
  viewer only while watching.
- **Drive asymmetry**: a negative motor command runs about 40 % faster than a
  positive one at the same duty because the two directions use different
  H-bridge decay modes. Not yet fixed; it will fight the waypoint controller.
- **Sensor addresses are volatile**: they survive ESP32 resets and LPn
  toggles but not a sensor power cycle. The bench sketch's `SEL` hold is
  saved to flash and skips the sequence at boot until `INIT`; don't leave a
  robot on the bench sketch by mistake.

## Not done yet

- `configs/fleet.local.json`: no robot is calibrated. Needed per robot: wheel
  diameter, track width, counts per revolution (hand-turn test with
  `host/bench/enc_watch.py`), minimum and maximum PWM. Signs are known for
  robots 1 and 4.
- Symmetric motor drive (same decay mode both directions).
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
