# RRV2 delivery handoff

Latest update (2026-10-05): **Firmware performance fixes are on main**, merged in `e975e3a`. The independent gate passed **3,475 tests and all 12 firmware builds**. Diagnostics now sample at 1 Hz; normal IMU batches survive the flush interval; separate counters identify coalescing, capacity loss and invalid metadata. Smaller buffers and cached mounting calculations recover about **19.3 KiB of static RAM** while retaining per-pass safety checks. See [changes and hardware comparison procedure](../control/firmware-performance.md) and [gate evidence](integration/T21d-M24.json). Board targets and credential provisioning below remain applicable. The existing missing v2 sensor-stamp provider remains fail-closed and is now reported separately; this correction does not implement that provider. No firmware was flashed or robot operated.

The requested delivery ends at standalone teleop. **T21d M20 → T11c → T18a → T18b and their required merges are on main.** The roadmap contains **48 done and 19 deferred** cards. The final merged-state check on `ba698f77b1951f3dcc5c58c5ec3cfbd9dda35a79` passed **3,428 host tests and all twelve firmware environments**; [exact evidence](integration/FINAL-TELEOP.json) is committed. Nothing was pushed, flashed, or physically operated by the agents.

## What changed

- Firmware and host code now have separate control, sensing, transport, camera, configuration, estimation and client owners. Versioned JSON configuration resolves hardware → robot → experiment, with canonical hashes, validation and explicit durable activation.
- Wi-Fi association and TCP reconnect have separate state machines, bounded retries and diagnostic evidence. Packet loss and delayed writes do not justify tearing down an otherwise associated radio. Motion freshness remains much shorter than transport liveness. Bounded queues retain current telemetry and reserve control capacity.
- Camera capture uses independently recoverable JPEG requests, checked frame ownership, bounded delivery and a latest-frame host viewer. Default host capture is 1 fps; failed frames retry without requiring a host restart.
- Configured motion requires explicit authority and current robot-local safety evidence. Boot, reconnect and configuration activation do not start motion. Local exploration must be explicitly started; only an already-running local-safe mode may continue through ordinary link loss.
- A persistent authenticated loopback API now supports independent clients without opening another robot connection. The standalone Tk window selects one robot, requests manual ownership, drives with arrow keys and releases its captured owner on key-up, focus loss, switching or close. A separate UI pulse timeout prevents a frozen window from retaining motion.

This is a software delivery. Physical calibration, stopping/cliff response, radio performance, antenna/supply checks, thermal limits and stack high-water remain pending. Heavy mapping/storage isolation, merged maps, waypoint planning and fleet coordination remain deferred.

## What to flash

Use the following **recorded** inventory; confirm the physical board, IMU and identity before building. The numbering comments in `platformio.ini` are older than this inventory.

| Robot | Recorded identity | Firmware environment | Recorded limitation |
|---|---|---|---|
| 1 | `ccac39d9b4dc` | `rrv2_wt901` | Plus/WT901, three ToF; historical calibration has no immutable deployed revision. |
| 2 | `68b639d9b4dc` | `rrv2_wt901` | Plus/WT901; intermittent 38° tilt and untested heading retune recorded. |
| 3 | `f0b239d9b4dc` | `rrv2_wt901` | Placeholder calibration, right encoder failure and 88° pitch recorded; not ready for motion qualification. |
| 4 CAM | `70b48b0af6e8` | `rrv2_cam` | Sense, 8 MB flash/8 MB PSRAM, two ToF/OV3660; signs/counts unqualified. The historical `rrv2_cam_nocam` image excludes the camera driver. |

Build deployment images from the accepted source using your separately provisioned private credentials. **Do not flash regression-gate artifacts:** they contain non-operational dummy credentials. Agents did not inspect or copy private headers/configuration. For teleop, firmware must explicitly enable v2; the compile-time default `RRV2_PROTOCOL_MODE=0` remains legacy. Mode 1 prefers v2; mode 2 requires it. Match the host protocol selection below.

For a provisioned build shell, select v2 explicitly while preserving any existing private build flags:

```sh
export PLATFORMIO_BUILD_FLAGS="${PLATFORMIO_BUILD_FLAGS:+${PLATFORMIO_BUILD_FLAGS} }-DRRV2_PROTOCOL_MODE=1"
pio run -e rrv2_wt901
pio run -e rrv2_cam
```

These commands build only. Confirm the selected board/port and perform deployment yourself using the corresponding environment. Initial installation of the intended partition layout is via USB; OTA is only for a previously compatible, provisioned installation. The environment-specific image is `.pio/build/<environment>/firmware.bin`; deployment also depends on the matching partition/bootloader layout. Do not treat a standalone application binary as a complete initial-flash recipe.

See [recorded inventory](../inventory/recorded-fleet.json), [native configuration validation](../../include/control/README.md) and [local safety](../control/local-safety.md). `rrv2` is the Plus/BNO085 variant, not the recorded WT901 fleet; `rrv2_cam_nocam` intentionally leaves out the camera.

## Configuration and host startup

From the repository root, install the locked Python 3.12 environment:

```sh
UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups
```

The teleop window also requires Tk. Tests require loopback socket access and Node.js for camera-page checks. The original 17 sandbox socket failures were environmental, not product failures.

Prepare evidenced versioned hardware, robot and experiment files. A fleet manifest references those source files relative to its own directory:

```json
{"schema_version":1,"kind":"fleet","robots":[{"hardware":"hardware.json","robot":"robot.json","experiment":"experiment.json"}]}
```

Legacy flat profiles and the checked-in examples are not an activated canonical configuration. Use the executable public-loader recipe and configure/status example in [persistent-client-api.md](../control/persistent-client-api.md). Native documents are limited to **4,608 canonical bytes**, require actual compiled board/pin/layout/flash/PSRAM facts and calibration evidence, and must match their exact SHA-256. There is no dedicated compiled-manifest export or candidate-generation CLI yet (Q019). Relabelling example evidence as validated is not calibration.

The API returns an admission ticket first. A non-null committed revision from `configuration_result` requires the durable device result, matching authenticated STATE and successful host publication. A socket ACK alone is insufficient. Configuration activation never starts motion.

Provision `RRV2_FLEET_TOKEN` separately to match the robots. Set a different API credential of 32–256 ASCII characters in both host and teleop shells; do not put credentials in profiles, captures or command arguments. For Bash, hidden input is one option:

```sh
read -r -s -p 'Client API credential: ' RRV2_CLIENT_TOKEN
printf '\n'
export RRV2_CLIENT_TOKEN
export RRV2_CLIENT_API=1
export RRV2_CLIENT_PORT=8765
export RRV2_CAMERA_FANOUT=1
host/.venv/bin/rrv2-fleet --headless --protocol require-v2 \
  --config /operator/fleet-manifest.json --capture-dir /operator/captures
```

Replace `/operator/...` paths with your reviewed files/directories. `prefer-v2` permits discovery of legacy peers, but they cannot obtain configured manual authority through this API. The service owns robot connections and survives teleop/viewer closure. Only the existing robot-facing fleet listener needs network reachability; the API binds 127.0.0.1:8765.

## Standalone teleop

In a second terminal, using the same separately provisioned `RRV2_CLIENT_TOKEN` as the host:

```sh
host/.venv/bin/python -m rrv2.clients.teleop --port 8765
```

The fleet service must already be running. Select the intended robot by name and ID, choose a speed (default 0.03 m/s), click **Arm**, then hold an arrow. Up/down request forward/reverse; left/right request ±0.3 rad/s, and chords combine them. Opposing arrows cancel. Selection alone never grants motion.

Releasing any held arrow clears the whole chord and disarms. Click Arm again for another interval. Focus loss, Stop/disarm, speed/robot changes and close also disarm. Switching waits for successful captured-owner release, which emits the actual STOP, before a new Arm is accepted. Cleanup failure closes the client; close and relaunch the window deliberately. It does not automatically reconnect, take over another owner or resume motion.

The UI attempts drive every 20 ms and renewal every 100 ms, with one ordinary request in flight. UI pulse/response age over 80 ms stops the interval independently of the API heartbeat. Its nominal 300 ms authority request may be rejected by stricter robot configuration; it does not guess new limits. API replies remain bounded, and native leases govern motion during delayed cleanup.

See [standalone-teleop.md](../control/standalone-teleop.md) for operation, limits and manual visual QA. Automated tests cover real API/runtime interactions with three synthetic robots, frozen UI with a live background client, and continued mapping/recording/viewer demand. **Live Tk visual QA and physical driving remain pending.**

The native checked motion horizon can be 100 ms or shorter despite a nominal 300 ms request. Latency may therefore stop motion safely rather than preserve smooth driving. Reverse/pivot and some turns may be rejected by current front-only sensing; the UI must display the rejection. Test direction, stop response and sensor geometry under human supervision before floor operation. Detailed qualification remains in [local-safety.md](../control/local-safety.md).

## Test Wi-Fi recovery

Start with stopped motors and independently qualified provisioning. Keep the camera off for the baseline, then compare one changed factor at a time. Preserve firmware/configuration hashes, AP/channel/distance, selected host uplink, original robot boot/session identity and numeric diagnostics.

1. Observe normal authenticated registration and diagnostics using the public client methods `list_robots`, `diagnostic_epochs`, `diagnostic_snapshot`, `diagnostic_replay` and `diagnostic_usage`. The API documentation includes a connection example; historical diagnostic handles must not be relabelled as the current session.
2. Under human control, introduce brief Wi-Fi interruption, packet loss and delayed delivery. Check that recovery occurs without synchronized reconnect storms, an old session cannot evict its replacement, and motion does not restart on reconnect. Compare Wi-Fi disconnect/SDK reason evidence with TCP/write/heartbeat events; a slow interval alone is not proof of lost association.
3. Repeat with camera capture enabled and multiple robots. Check independent robot health and bounded loss/backlog counts. `RRD1` retained events preserve original identity/time and explicit loss; `RRR1` reports requested/applied radio revision and SDK readback. Do not equate a successful API setting with measured radio improvement.
4. Use the offline trial tools to plan and summarize operator-supplied observations:

```sh
python3 scripts/radio/experiment.py matrix --seed 41 --repeats 3 > trials.csv
python3 scripts/radio/experiment.py header > observations.csv
# Populate observations.csv from retained numeric evidence, then:
python3 scripts/radio/experiment.py summarize observations.csv > summary.json
```

The tools are not live collectors. See [conference procedure](../network/conference-radio-procedure.md), [firmware diagnostics](../network/firmware-diagnostics.md) and [host diagnostics](../network/host-diagnostics.md). Native send-progress/peer defaults are 5 s/10 s; broader JSON timer projection remains Q008. Typed mapping and recording can still block the host loop under heavy CPU/disk load (Q015); this delivery does not claim full processing isolation.

## Test camera recovery

With `rrv2_cam` installed and camera fanout enabled in the host:

```sh
host/.venv/bin/python -m rrv2.clients.camera --port 8081
```

This opens the read-only local viewer at `http://127.0.0.1:8081/`. It captures from the currently registered robot IP on port 80 `/capture`, not the old port 81 MJPEG stream. Default capture is 1 fps, with one independent request at a time. Multiple viewers share it. Incomplete frames are discarded whole, the last good decoded image remains visible, and retries use 1/2/4/8/30-second delays while demand remains. A successful frame resets backoff.

Have a human interrupt the connection during capture, restore it, reconnect the robot and pause/resume the viewer. Verify that fresh complete images resume, stale completions do not replace the current association, other robots keep reporting, and closing the viewer removes only its demand. Recovery should not require automatic camera reset; supervised device reset has idle/cooldown constraints.

Generate the unperformed qualification matrix with:

```sh
host/.venv/bin/python scripts/camera/qualify.py matrix --output /tmp/camera-matrix.json
```

Follow [camera qualification](../camera/qualification.md) for interruption and sustained 1–2 fps thermal trials; physical capture requires its explicit `--physical` mode. No radio/thermal trial was run by agents. Device HTTP itself is unauthenticated and has no reliable boot-identity header (Q007); host registry association fences completions but does not authenticate image content. See [host fanout](../camera/host-fanout.md) for exact limits.

## Deferred work and restart point

Nineteen cards remain deferred: T13b, T14a–T14e, T15a–T15c, T16b–T16c, T17a–T17c, T18c–T18e, T21f–T21g. Do not interpret them as completed or failed. T13b is paused at clean request-only commit `591906e3678c9abbdfbc1ceb4b6673a916946d3f`; its worktree/branch and mapping lease are retained.

[ROADMAP.md](ROADMAP.md) is the task source of truth. [QUESTIONS.md](QUESTIONS.md) preserves pending physical evidence and software follow-ups, including Q019 provisioning and Q020 missing typed STATE/IMU/ToF client subscriptions. Health/config/registry subscriptions and discovery are available; map-reset completion, navigation and map queries are not advertised by the new API. Later dashboard/bench migrations were not started.

## Final verification and repository state

T18b merged at `ba3ce59`; the final merged-state gate ran once on `ba698f77b1951f3dcc5c58c5ec3cfbd9dda35a79` with no source or ref changes during execution. The host suite passed **3,428 tests, 16 warnings, in 502.25 seconds**. All twelve PlatformIO environments passed:

- `rrv2`, `rrv2_wt901`, `rrv2_cam`, `rrv2_cam_nocam`;
- `rrv2_ota`, `rrv2_wt901_ota`, `rrv2_cam_ota`, `rrv2_cam_nocam_ota`;
- `bringup`, `conntest`, `tofinit`, `camtest`.

Final ownership was zero changed paths because the clean test worktree was fast-forwarded to the exact merged main commit. Before merge, independent ownership checks covered all ten T18a paths and all eight T18b paths. All submitted file contents survived their rebases unchanged. The default twelve-environment matrix does not itself claim v2 opt-in validation; the earlier accepted T11c evidence separately includes Plus mode1 and CAM mode2 builds.

The exact host command was:

```sh
PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests
```

[AGENTS.md](../../AGENTS.md) contains locked-environment setup, non-operational regression build settings and the exact build command for every variant. Reproduce regression builds in a clean checkout without private configuration; do not use their dummy-credential artifacts for deployment. [FINAL-TELEOP.json](integration/FINAL-TELEOP.json) records every command, exit code, duration and tested ref. The handoff/status commit follows this tested commit and changes documentation/evidence only.

The completed API and teleop worktrees have been removed and their lanes released. Task branches are retained. Only the paused T13b worktree remains beside main; no worker or gate process remains active. No remaining authorized software card is blocked. The autonomous run is stopped at the requested boundary; deferred work requires a new user instruction.
