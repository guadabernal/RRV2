# Maintenance handoff — 2026-10-05

The delivered software reaches standalone teleop. See [STATUS.md](STATUS.md) for
capabilities and unresolved limits, and [architecture](docs/architecture.md) for code locations.
No physical robot was operated during the recent performance correction or cleanup.

## Recent correction

Commit `e975e3a` contains the firmware performance fixes. Diagnostic heap/RSSI
sampling is 1 Hz while event ingress and safety checks still run every pass.
Normal IMU batches survive the 25 ms flush interval; pressure replaces older
pending samples while preserving control reserve and immutable active frames.
Counters distinguish coalescing, capacity loss and invalid metadata. Smaller
producer buffers and cached mounting trigonometry save 19,744 bytes of static
RAM on WT901 and 19,736 on other production variants.

The correction was verified with 3,475 tests and all twelve firmware variants
before this cleanup. That is historical software evidence, not a runtime heap,
radio or thermal measurement. [Performance notes](docs/control/firmware-performance.md)
describe the hardware comparison still needed.

## Continue here

1. Implement genuine native acquisition stamps before claiming end-to-end v2
   ToF/IMU delivery. Preserve original acquisition time and fence boot/session,
   configuration revision and reset generation. Test delayed delivery across
   reconnect/reset; never replace missing evidence with current receipt time.
2. Keep host client-subscription publication separate from that native fix.
   Typed samples currently reach host domains when supplied, but are not exposed
   by the persistent API. Preserve bounded delivery and control priority.
3. Isolate expensive mapping and recording from the host loop before expanding
   mapping/storage features. Historical outage observations must never refresh
   live safety. There is no negotiated replay carrier yet.
4. Qualify physical configuration and stopping/cliff behavior before motion.
   Test Tk focus/key-release/close visually, then Wi-Fi interruption and camera
   recovery with the documented procedures. Record firmware/configuration identity,
   loop timing, heap/stack margins and loss-counter deltas under identical load.

Future map storage was intended to use SQLite plus compressed chunks; merged-map
transforms follow world → map → odom → base → sensor. A replaceable centralized
coordinator and measured-only consideration of UDP remain design intentions,
not implemented features.

## Run the delivered clients

Use [persistent-client-api.md](docs/control/persistent-client-api.md) for service
launch and canonical configuration admission. The host and clients share a separately
provisioned `RRV2_CLIENT_TOKEN`; the API is loopback-only. The fleet token is separate.
Configuration activation alone never starts motion. The firmware must support v2;
legacy discovery does not establish manual readiness.

With the service running, launch teleop with
`host/.venv/bin/python -m rrv2.clients.teleop --port 8765`.
Select a robot, Arm, and hold an arrow. Release, focus loss, selection change and
close disarm. There is no automatic takeover/reconnect/resumed motion. Current
front-only sensing can reject reverse/pivot; native motion horizons may be 100 ms
or less despite a nominal 300 ms requested lease.

For camera viewing, enable `RRV2_CAMERA_FANOUT=1` in the service and run
`host/.venv/bin/python -m rrv2.clients.camera --port 8081`.
The viewer is at `http://127.0.0.1:8081/`; capture defaults to 1 fps with independent
requests and retry backoff. See [camera qualification](docs/camera/qualification.md)
and [radio procedure](docs/network/conference-radio-procedure.md).

## Cleanup verification

The repository now uses direct maintenance documentation and one regression CI job.
Historical migration records remain available in Git at `9df4fa3`.
The existing checkout's `host/.venv` resolves to Python 3.9 and is unsuitable for
this project. It was left untouched. Cleanup verification uses an isolated Python
3.12.13 environment at `/tmp/rrv2-cleanup-venv`; runtime command examples above
assume a Python 3.12 project environment. Initial collection under the old 3.9
environment failed, then verification restarted under 3.12.

Cleanup verification: **3,092 tests passed**, 16 warnings, in 506.18 seconds under
Python 3.12.13. The command was `PYTHONDONTWRITEBYTECODE=1
/tmp/rrv2-cleanup-venv/bin/python -m pytest -q -p no:cacheprovider
--disable-warnings host/tests` (one shell line). Inventory checks: **6 passed**.
The dependency lock check, final environment imports, Python syntax, Markdown
links and diff whitespace checks passed. Firmware executable settings are unchanged;
firmware was not recompiled for this documentation/test-infrastructure cleanup.

The cleanup removes 383 migration/meta/packaging cases from the earlier 3,475-test
suite, plus obsolete coordination tooling, reference firmware and duplicate dependency
exports. The tracked tree is approximately 44% smaller by bytes. Remaining regression
coverage still takes about eight minutes; no runtime-speed improvement is claimed.
Private configuration and the old local Python environment were left untouched.
