# Wi-Fi fleet software validation — 2026-09-15

This historical record retains the results from 2026-09-15. The later
[2026-09-30 baseline](validation/baseline/2026-09-30.md) has **66 passing tests**
and **twelve successful firmware builds**, with no new physical validation.
Reconnect exploration behavior changed after this historical rehearsal; see
[FLEET_PROTOCOL.md](FLEET_PROTOCOL.md) for the reconciled software behavior.

## Results

- `host/.venv/bin/python -m pytest -q --disable-warnings host/tests`:
  **49 passed** in 29.21 s. The 324 warnings are deprecations from the existing
  plotting dependencies. This includes the USB regression suite and 21 new
  fleet cases, with the C++ command guard compiled and executed natively.
- ESP32 `rrv2` build with Wi-Fi and password-protected OTA enabled:
  **passed**, 61,928 bytes static RAM and 862,421 bytes application flash.
  The application fits in each 6,553,600-byte OTA slot.
- `rrv2_ota` and `bringup` build environments: **passed**. A build-only OTA
  invocation without `--upload-port` prints PlatformIO's missing-target
  diagnostic; actual OTA uploads must specify the intended robot IP.
- Two-robot TCP rehearsal: **passed**, each stopped within the configured
  0.02 m odometry tolerance of its 0.5 m target.
- Four-robot TCP rehearsal using the GUI's Python 3.12 environment: **passed**,
  final errors 0.0173, 0.0170, 0.0170, and 0.0170 m. The robots had different
  wheel sizes, encoder scales, and motor/encoder signs.
- Native Tk GUI: launched successfully with the project's separate
  `host/.venv-fleet` (Python 3.12 / Tk 8.6). The original Python 3.9 / Apple Tk
  8.5 crashes during window creation on this Mac; the launcher now detects
  unsupported Tk before creating a window. The native UI automation provider
  could not select this standalone Python application, so visual/button QA
  remains a manual check; server-side controls were exercised over TCP.

The integration suite also covers missing state/ACKs, per-wheel stalls,
reconnects without resumed motion, duplicate/full-fleet rejection, identity
spoofing, malformed/fragmented frames, credential checks, motor lease expiry,
manual stop and subsequent waypoints, heading-relative forward motion,
turning with unequal wheel response, incorrect motor direction, unknown
calibration, missing encoders, profile loading, and complete ToF captures.

## Hardware still to validate

No physical robot was flashed or driven in this validation. Wi-Fi association,
OTA transfers and recovery, actual encoder signs/counts, wheel geometry,
traction, and measured chassis travel require the bench procedure in
[WIFI_FLEET.md](WIFI_FLEET.md). Simulator position is encoder-derived and is
not evidence of physical 0.5 m accuracy. Builds used non-operational test
network settings; real credentials belong in ignored `include/robot_local.h`.
