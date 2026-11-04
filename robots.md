# Robots

Four robots. A robot is identified by its chip ID, not its IP address. Facts are from
the last records (2026-09-30), so check them against the real robot. The same values
are in `analysis/profiles.py`, which is what the code reads.

| | Robot 1 | Robot 2 | Robot 3 | Robot 4 "CAM" |
| --- | --- | --- | --- | --- |
| Chip ID | `ccac39d9b4dc` | `68b639d9b4dc` | `f0b239d9b4dc` | `70b48b0af6e8` |
| Chassis | sphere | compact | compact | sphere |
| Board | XIAO ESP32S3 Plus, 16 MB | XIAO ESP32S3 Plus, 16 MB | XIAO ESP32S3 Plus, 16 MB | XIAO ESP32S3 Sense, 8 MB + 8 MB PSRAM |
| Build | `plus` | `plus` | `plus` | `cam` |
| ToF | 3 x VL53L5CX: A left 25°, B centre, C right 25° | same | same | 2 x VL53L5CX: A right 35°, B left 35° |
| IMU | WT901, I2C line 2 | WT901, I2C line 2 | WT901, I2C line 2 | none |
| Motors + encoders | 2 + 2 | 2 + 2 | 2 + 2 | 2 + 2 |
| Camera | none | none | none | OV3660, not used by the firmware |
| Last address | 192.168.8.164 | 192.168.8.104 | 192.168.8.194 | 192.168.8.201 |

The ToF sensors are 8 x 8 zones at 10 Hz. There is no battery telemetry: a low battery
can look like a connection or motor fault.

## Calibration

| | Wheel | Track | Counts per turn L / R | Motor signs L / R | Encoder signs L / R | Sides swapped |
| --- | --- | --- | --- | --- | --- | --- |
| Robot 1 | 62 mm | 60 mm | 3151 / 3068 | not recorded | not recorded | yes |
| Robot 2 | 62 mm | 38 mm | 3109 / 3326 | +1 / +1 | -1 / -1 | no |
| Robot 3 | placeholder | placeholder | placeholder | not recorded | not recorded | not recorded |
| Robot 4 | 62 mm | 60 mm | not recorded | not recorded | not recorded | not recorded |

"Not recorded" values use +1 or 3100 in `analysis/profiles.py`, so on robots 1, 3 and 4
the test page's arrows may run a wheel backwards until the signs are set there. Try
them with the wheels off the ground first.

## Known faults

- **Robot 1:** the BNO085 stopped working and was replaced by the WT901.
- **Robot 2:** the WT901 has tilted 38° at times. Seat it flat before trusting the heading.
- **Robot 3:** the right side drives but never counts (the base's right motor connector).
  The WT901 is mounted on its side, 88° pitch, so it gives no usable heading.
- **Robot 4:** the camera has never delivered frames in a recorded run.
