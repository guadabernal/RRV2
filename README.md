# RRV2

ESP32 robot firmware and a Python fleet service for sensing, local mapping,
Wi-Fi diagnostics, camera capture and independent manual control.

The service owns robot connections; the standalone teleop window and camera
viewer connect separately. Closing either client leaves the service running.
Configured motion requires current calibration, authority and local safety evidence.

| Area | Location |
| --- | --- |
| Firmware entry and composition | `src/main.cpp`, `src/app/` |
| Firmware subsystems | `src/`, with public headers in `include/` |
| Host service and clients | `host/rrv2/` |
| Configuration examples and schemas | `configs/`, `contracts/config/` |
| Wire protocol | `include/protocol/`, `host/rrv2/protocol/` |
| Regression tests and native fakes | `host/tests/` |
| Radio/camera observation tools | `scripts/radio/`, `scripts/camera/` |
| Legacy serial capture and analysis | `host/runner.py`, `host/postprocess/`, `host/bench/` |

Start with [current status](STATUS.md) and [maintenance handoff](HANDOFF.md).
Operational references:

- [Fleet API and service launch](docs/control/persistent-client-api.md)
- [Standalone arrow-key teleop](docs/control/standalone-teleop.md)
- [Wi-Fi observations](docs/network/conference-radio-procedure.md)
- [Camera viewer](docs/camera/host-fanout.md) and [qualification](docs/camera/qualification.md)
- [Local safety](docs/control/local-safety.md) and [performance corrections](docs/control/firmware-performance.md)
- [Architecture](docs/architecture.md), [fleet wire protocol](docs/FLEET_PROTOCOL.md), [USB protocol](PROTOCOL.md)
- [Configuration](host/rrv2/config/README.md) and [recorded inventory](docs/inventory/README.md)
- [Regression tests](host/tests/README.md)

Python 3.12 is the supported host runtime; teleop requires Tk 8.6 or later.
`pyproject.toml`, `uv.lock` and `platformio.ini` retain the executable project configuration.
Private credentials are not part of the repository examples.
