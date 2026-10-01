# Source map — Phase 0 extraction index

Source baseline: **`c40581c`**. T01a established the initial index. T02a, T02b and T02c implement the firmware destinations; T02d implements
host transport/registry; T02e implements host config/control/navigation/estimation;
T02f implements mapping/storage/simulation/clients/runtime; T02h adds inert
firmware lifecycle extension points. T02i–T02m complete the host/native gate
adapters; T02g adds the inert instance-bound numeric query route and final audit.
Other future
destinations remain **planned, not implemented** until their establishing card lands. Resolve old line references with `git show c40581c:<path>`. Existing
legacy files remain authoritative for the remaining responsibilities.

The owning extraction card updates its rows with concrete files/symbols and
compatibility entry points. T02g verifies the final paths and interfaces against
[BOUNDARIES.md](BOUNDARIES.md); this table grants no ownership beyond task cards.

| Baseline source / responsibility | Future destination | Establishing card |
|---|---|---|
| `src/main.cpp:153` encoders, `:188` setMotor, `:217` speedStep, `:260` driveSpeed, `:279` stopAllMotors, `:913` motorService and setup timer | **Implemented:** `src/control/motors.cpp`, public `include/control/motors.h` (`control` namespace); `protocol/usb.cpp` retains USB parsing; `app/runtime.cpp` wires fleet callbacks | T02a |
| `src/main.cpp:434` ranging payload, `:505` sensor configuration, `:1095` queued bring-up log, `:1128` collection demand, `:1149` power service, `:1166` bring-up worker, `:1266` IMU, loop acquisition | **Implemented:** `src/sensors/service.cpp`, public `include/sensors/service.h`; `protocol/usb.cpp` retains USB parsing and LED callbacks | T02b |
| `src/tof_multi.cpp`, `include/tof_multi.h`, `src/imu_bno085.cpp`, `src/imu_wt901.cpp`, `include/imu_bno085.h` driver APIs | **Implemented:** same basenames under `src/sensors/` and `include/sensors/`; original headers forward to the new headers | T02b |
| `src/fleet_network.cpp`, `include/fleet_network.h` Wi-Fi/TCP/OTA | **Implemented:** `src/network/fleet_network.cpp`, `include/network/fleet_network.h`; legacy header forwards unchanged public global callbacks | T02c |
| `src/camera_stream.cpp`, `include/camera_stream.h` camera lifecycle and HTTP | **Implemented:** `src/camera/camera_stream.cpp`, `include/camera/camera_stream.h`; legacy header forwards unchanged `camera::` API | T02c |
| `src/main.cpp:302` USB framing, `:587` banner, `:1002` command dispatch; `include/fleet_wire.h` fleet codec/guard | **Implemented:** `src/protocol/usb.cpp`, `include/protocol/usb.h`, `include/protocol/fleet_wire.h`; legacy fleet codec header forwards | T02c; future contracts T21a |
| `src/main.cpp:1295` setup and `:1428` loop wiring | **Implemented:** thin `src/main.cpp` delegates to `src/app/runtime.cpp` / `runtime.h` (`app::setup`, `app::loop`) | T02c; boundary gate T02g |
| `host/fleet_server.py:72` Session, `:128` FleetServer connection/registry responsibilities | **Implemented:** `host/rrv2/registry/sessions.py` (`TransportSession`, `RobotRegistry`), `host/rrv2/transport/server.py` (`ConnectionServer`, `TransportHooks`); `host/rrv2/runtime/{session,server}.py` holds `Session`/`FleetServer` application adapters (moved by T02f); `host/fleet_server.py` re-exports them | T02d |
| `host/fleet_server.py:33` load_profiles; `host/fleet_navigation.py:17` Profile | **Implemented:** `host/rrv2/config/profiles.py` (`Profile`, `load_profiles`) and `exploration.py` (`ExploreConfig`, `config_for`); legacy imports re-export identities | T02e |
| `host/fleet_navigation.py:87` Pose, `:98` Odometry, heading/time helpers | **Implemented:** `host/rrv2/estimation/odometry.py` (`Pose`, `Odometry`, time/heading helpers, `PoseReader`) and `state.py` (`EstimationState`) | T02e |
| `host/fleet_navigation.py:147` Waypoint, `:159` wheel_speeds, `:201` guide | **Implemented:** `host/rrv2/navigation/guidance.py` (`Waypoint`, `wheel_speeds`, `guide`); legacy `fleet_navigation.py` re-exports | T02e |
| `host/fleet_server.py` goal/explorer/controller/sensor-demand methods; `host/fleet_explore.py:32` ExploreConfig, `:177` CliffDetector, `:298` Explorer; channel conversion helpers | **Implemented:** `host/rrv2/control/{mission,state,handles,commands,channels,exploration}.py`; `ExploreConfig` lives in config; legacy `fleet_explore.py` re-exports | T02e |
| `host/fleet_map.py:35` MapConfig, `:97` LiveMap, `:361` replay; server map mutation | **Implemented:** `host/rrv2/mapping/live_map.py` (unchanged algorithms), `state.py` (`MappingState`); legacy `fleet_map.py` re-exports | T02f |
| `host/fleet_server.py:53` Recorder | **Implemented:** `host/rrv2/storage/recorder.py` (`Recorder`); legacy `fleet_server.Recorder` re-exports | T02f |
| `host/fleet_gui.py:21` Dashboard, `:341` launch | **Implemented:** `host/rrv2/clients/dashboard/tk_dashboard.py`; legacy `fleet_gui.py` re-exports | T02f |
| `host/fleet_web.py:107` WebServer; server-facing UI methods | **Implemented:** `host/rrv2/clients/web/server.py`, `host/rrv2/api/client.py` (read/command adapters); legacy `fleet_web.py` re-exports | T02f |
| `host/fleet_sim.py:28` SimRobot and demo_profiles | **Implemented:** `host/rrv2/simulation/robot.py`; legacy `fleet_sim.py` re-exports | T02f |
| `host/fleet_server.py:631` run, `:684` main | **Implemented:** `host/rrv2/runtime/launcher.py` (`run`, `main`), `paths.py` (repository root/default token), `server.py` (composition), `session.py` (compatibility facade); compatible `host/fleet_server.py` launcher/import surface | T02f; gate T02g |
| `include/boards/*.h`, `include/fleet_config.h`, `configs/fleet.example.json`, Profile: current compile-time defaults and host geometry | **Implemented:** `contracts/config/{common,hardware,robot,experiment,resolved}.schema.json`, `contracts/interfaces/config.md`, synthetic examples in `configs/{hardware,robots/examples,experiments/examples}/`, and standalone `host/rrv2/config/schema.py` | T03a (dormant validation/hash contract only; loader T03b) |
| `include/fleet_wire.h`, `host/fleet_protocol.py` wire v1 and command guard | **Implemented, dormant:** `contracts/protocol/fleet-v2.md`, `include/protocol/contracts.h`, `host/rrv2/protocol/contracts.py`; legacy codecs/defaults unchanged | T21a |
| Current cross-domain calls and planned boundary obligations | **Specified:** `contracts/interfaces/{config,transport,diagnostics,control,sensors,estimation,mapping,storage,navigation,camera,clients}.md`; shared types and required serial gate adapters distinguish existing and future callables | T21a; configuration also T03a |
| Current `host/tests/**`, native `host/tests/fleet_wire_test.cpp` | new `host/tests/foundation/**`, `host/tests/contracts/**`, `host/tests/fixtures/wire/**`, `host/tests/fixtures/config/**` alongside unchanged legacy tests | T02a–T02g, T03a, T21a |

## Later lane destinations with no standalone baseline implementation

Feature behavior at these destinations remains **planned, not implemented**.
T02h establishes only inert firmware lifecycle scaffolding as marked below;
absence of feature behavior is not authority to implement it during extraction.

| Future destination | Baseline input / intended consumer |
|---|---|
| `src/estimation/**`, `include/estimation/**` | T02h inert `service.cpp`/`service.h` lifecycle hooks exist; robot-local estimation/grid remains future mapping-lane behavior |
| `src/navigation/**`, `include/navigation/**` | T02h inert `service.cpp`/`service.h` lifecycle hooks exist; local path tracking remains future navigation-lane behavior |
| `host/rrv2/camera/**`, `host/rrv2/clients/camera/**` | Firmware HTTP camera; later one host capture/fanout owner |
| `host/rrv2/clients/teleop/**` | No standalone persistent-service teleop client in baseline |
| `host/tests/{network,control,mapping,navigation,camera,system}/**` | Future lane-local regression/fake-device suites |
| `scripts/radio/**`, `scripts/camera/**`, `scripts/validation/**` | Future diagnostic/qualification tools; no hardware claims |
| `docs/{network,control,mapping,navigation,camera}/**`, `docs/validation/system/**` | Future lane procedures and evidence |

## Extraction constraints and compatibility

Preserve the USB frame bytes, fleet v1 bytes/guard, motor timer, sensor
scheduling/power, current link deadlines, reconnect policy and map results.
Keep public legacy launch/import paths working. Bench tools and original USB
analysis tools stay in place unless a later card owns their move. Board headers
and ignored secrets stay in place; do not copy secrets into worktrees.

T02g must record explicit handles for camera service startup, sensor demand,
control-mediated reset, diagnostics, configuration, estimation, mapping,
recording and subscriptions. Baseline `Session` combines these concerns; this
index does not bless shared mutable state as a final interface. Adapter
creation must preserve legacy invocation timing until a later behavior card
activates the new policy. The camera's initialization failure behavior and
host exploration resumption are known baseline behavior, not extraction fixes.

## T02a concrete control boundary

`src/control/motors.cpp` owns the original encoder ISR/state, PWM writes, PI
state, motor mutex, lease state and independent 10 ms timer. It is compiled as
one separate translation unit by `+<control/>` in the production source filter;
all eight production/OTA variants inherit it. Diagnostic filters are unchanged.

| Baseline symbol/call site | Current symbol / caller |
|---|---|
| `Encoder`, `encR`, `encL`, `encUpdate`, `isrEncL`, `isrEncR`, `readEnc` | Private in `src/control/motors.cpp`; callers use `control::encoderCount(bool left)` |
| `motorPct`, `setMotor`, `speedStep`, PI arrays | Private in `src/control/motors.cpp`; telemetry uses `control::motorPercent(bool left)` |
| `driveBoth`, `driveSpeed`, `configureSpeed`, `stopAllMotors` | Same-signature `control::` functions; `setup()` passes them to unchanged `fleetBegin` |
| Single-wheel `cmdMot` critical section | `control::driveSingle(bool left, int pct, uint32_t ms)`; parsing, guards, ACK and STOP session cancellation stay in main |
| `motorService` | `control::motorService()` from both main loop and timer; timer calls lease service before private `speedStep()` |
| Setup mutex creation, motor hardware, timer, encoders | `control::createMotorMutex()` then existing main LED setup then `control::beginMotors()` |
| SPD ACK profile-sign reads, `MOT_MAX_MS` | `control::speedConfig()` read-only reference, `control::kMotorMaxMs` |
| Loop fault reporting | `control::takeSpeedFault(bool left)` consumes the original once-per-latch report; main retains exact log and right-before-left order |

Public bool side arguments are `true = left`, while private motor arrays remain
`[right, left]` and `FleetSpeedConfig` arrays remain `[left, right]`. The config
struct remains in its existing `fleet_network.h` contract pending T21a. Reads
and fault-report latching retain the baseline's unlocked behavior; this is not
a new atomic snapshot API. USB command strings and wire payloads are unchanged.

Preserved baseline quirks for later behavior cards: single-wheel MOT leaves
speed mode active, so the next speed tick may overwrite its PWM; CONFIG clears
fault/integral/report latches but not opposed-motion duration; renewing an
already active speed command does not clear its fault. Lease deadline zero is
still represented as one. No scheduling, hardware policy or fault reset fixes
are part of this extraction.

Native characterization lives in `host/tests/foundation/test_motor_extraction.py`
and `motor_harness.cpp`. The harness links the production module against fake
GPIO/PWM, interrupt, clock, mutex and timer APIs. It checks startup/callback
order, channel/sign mapping, encoder transitions, exact PWM writes, stop/lease
boundaries including wraparound, speed faults and controller/mode transitions.
These are simulator checks, with no physical motion or safety qualification.

## T02b concrete sensor boundary

`src/sensors/service.cpp` owns ToF fleet/configuration state, per-position
sequence counters, payload construction, configuration stop/readback/restart,
bring-up task and queued logs, retry/recovery, power service and acquisition.
The three driver sources moved byte-for-byte to `src/sensors/`; their public
headers moved byte-for-byte to `include/sensors/`. Legacy `tof_multi.h` and
`imu_bno085.h` include paths forward to those headers and preserve `tofm`/`imu`.
Production source discovery now uses `+<sensors/>`; `tofinit` selects only
`+<sensors/tof_multi.cpp>` so it does not pull in the application service.

| Baseline symbol / call site | Current symbol / caller |
|---|---|
| Setup bus initialization, pin diagnostic, ToF/IMU start | `sensors::begin()` at the original setup point; camera startup still follows in main |
| Main logging, ACK, banner, USB frame, LED transition | `sensors::bind(Hooks)` passes original main functions; `frameLed` runs only after a successful A read, before payload timestamp/emission |
| `serviceTofBringUp`, `retryTofIfAbsent`, `serviceSensorPower`, `pollImu` | Same names in `sensors::`, same main-loop order before profiling and `fleetPoll` |
| Main-loop data-ready/read/emission block | `sensors::acquire(uint32_t &profileTofUs)` after `fleetPoll`; 2 ms poll throttle and B/C-before-A order unchanged |
| `hostCollecting` | `sensors::collecting()`: original short-circuit fleet demand OR USB-open-and-streaming expression |
| `buildRangingPayload` | `sensors::buildRangingPayload`; original serialization-time `millis()`, v1 bytes, separate A/B/C sequence counters and static buffers |
| Cached banner/fleet status | `online()`, `present(position)`, `busHz()`, `sequence()`, `lastImu()`; no new sensor reads |
| USB configuration commands | `configuration()` and `primary()` compatibility handles, `danceStop()` / `danceStart()`; USB parsing and individual command setters remain in main |

`configuration()` is the existing mutable configuration/LED cache and `primary()`
is the existing sensor-A command handle. Both are deliberately limited to the
legacy synchronous command path; neither promises concurrency or atomic
snapshots. T02c retains these adapters while extracting USB parsing; T21a/T02g
must freeze later safe configuration and snapshot contracts before parallel
lanes. Public fleet calls remain through `fleet_network.h`, never network
private state. No background acquisition worker or new demand policy is enabled.

Characterization in `host/tests/foundation/test_sensor_extraction.py` separately
compiles the production service with fake clock, tasks, I2C, sensors and fleet
calls. It verifies actual power delay/wake and wraparound, busy/OTA suppression,
wake failure, partial presence, sample order/sequences/poll gating, exact sample
bytes at 16/64 zones and one/two targets, timeout/recovery ordering, and IMU batch
forwarding. Topology checks compile the actual ToF driver for Plus decoder, CAM
one-LPn and legacy per-bus selection, also compiling legacy header shims.

Preserved quirks: STREAM off prevents all ranging reads even when fleet demand
keeps power active; cached configuration describes A after USB changes, while
B/C retain bring-up settings; failed wake may mark all ToF offline; retry closes
the fleet session before creating the bring-up task; task abandonment replaces
rather than reuses the potentially locked Wire driver. These remain later
behavior-card work. Tests/builds are software evidence only, not hardware proof.


## T02c concrete firmware adapters and composition

Network and camera implementations moved byte-for-byte to
`src/network/fleet_network.cpp` and `src/camera/camera_stream.cpp`. Their public
headers moved byte-for-byte to `include/network/fleet_network.h` and
`include/camera/camera_stream.h`; the legacy headers forward to those paths.
The standalone fleet v1 codec/command guard moved byte-for-byte to
`include/protocol/fleet_wire.h`, with the original `include/fleet_wire.h` as a
forwarding shim. Public global `fleet*` names, `FleetSpeedConfig`, default
callback arguments, `camera::` names and fleet frame bytes are unchanged.

The remaining USB compatibility code is in `src/protocol/usb.cpp`, with public
`include/protocol/usb.h`. It retains the original COBS encoder, one Serial write
per frame, short-write count, text truncation, cached banner, ASCII command
buffer/overflow handling, ACK sequence count, configuration dance and LED state.
Its sensor configuration/primary handles remain the synchronous compatibility
handles documented under T02b, not a new thread-safe configuration interface.

| Baseline responsibility / invocation | Stable current interface / owner |
|---|---|
| Arduino `setup()` and `loop()` | Five-line `src/main.cpp` delegates to `app::setup()` / `app::loop()` declared in `src/app/runtime.h`; app composition is contracts-owned after the gate |
| Motor mutex → LED → motor hardware startup | `app::setup()` calls `control::createMotorMutex()`, `usb::initializeLed()`, `control::beginMotors()` in that order |
| USB command polling, ACK/banner/log and sensor frame output | `usb::pollCommands()`, `ack()`, `printBanner()`, `logf()`, `sendFrame()` |
| Sensor-successful-A-read LED capture | `usb::captureFrameLed(uint8_t &, uint8_t &)` passed through unchanged `sensors::Hooks` |
| Raw/speed/stop/configuration fleet callbacks | `app::setup()` binds unchanged `control::driveBoth`, `stopAllMotors`, `driveSpeed`, `configureSpeed` to `fleetBegin` |
| Camera initialization versus HTTP service startup | Existing independent `camera::begin()` and `camera::startServer()` calls; app still invokes server startup only when begin succeeds, after `sensors::begin()` |
| Camera periodic power service | `camera::service()` remains after motor fault logs and before sensor lifecycle services in `app::loop()` |
| Network state publication/poll | `fleetPoll(...)` remains after sensor power/IMU service and profiler reporting, before `sensors::acquire(...)`; cached encoder/PWM/sensor fields retain left/right order |
| Wi-Fi-change log and pass profiler | Private functions/state in `src/app/runtime.cpp`; original 1 s / 10 s intervals and log strings |

Production discovery now includes `app/`, `network/`, `camera/`, `protocol/`
alongside existing control/sensors directories. All eight production/OTA
environments inherit the filter. All four bench filters and every environment
name are unchanged; legacy headers continue to support bench/external callers.

Preserved behavior for later cards: absent camera at boot prevents HTTP service
startup; `begin`/`startServer` remain separate hooks so T19a can activate the
later policy through the frozen contract. Camera idle/retry/stream timing and
buffer locking are unchanged. Network connect/welcome/stall deadlines remain
1,000/2,000/1,500 ms, reconnect remains 2,000 ms (invalid host address 5,000 ms),
and STATE/flush cadence remains 50 ms/configured 25 ms. The closed-CDC startup
wait still ends after 3,000 ms. No recovery, power, scheduling or transport policy
is changed by these adapters.

`host/tests/foundation/test_firmware_adapters.py` links the actual USB and app
translation units to fake services; the no-camera variant also links the actual
camera no-op implementation. It compiles both old/new public headers together
and checks callback types, routing, configuration/LED behavior, one-ERR overflow,
ACK count, Serial short writes and log fanout. Actual encoded output is compared
to the host COBS codec at zero/full-254-byte boundaries and maximum one/two-target
payloads. Setup/loop checks cover camera success/failure, bounded closed USB wait,
and offline/stopped sensors. Existing native fleet guard tests continue through
the legacy codec shim. These checks and firmware builds make no physical claims.


## T02d concrete host transport and registry boundary

`rrv2.registry.TransportSession` owns link fields; `RobotRegistry` owns the
logical-ID table, active duplicate rejection, fleet capacity and 16-entry
history eviction. `rrv2.transport.ConnectionServer` owns authentication, TCP
accept/read/write/close, identity/sequence checks, packet-kind callback dispatch
and handler tracking. Neither module imports control, navigation, estimation,
mapping, storage, clients, or `fleet_server`. The injected profile is opaque to
these modules. `rrv2` and the two child packages have explicit import surfaces.

`fleet_server.Session` remains a temporary application compatibility subclass:
its first nine arguments and all optional positional/keyword arguments retain
the baseline order through a constructor shim. Introspection and positional
pattern matching retain that argument order. `FleetServer` retains its public
constructor, methods and writable transport/registry attribute aliases. Its
`_accept`, `_receive` and `_send` adapters remain callable. `start()` still binds
the legacy `_accept` method. No public launch/import path moved.

### Field ownership

| Owner / fields | Meaning and permitted application interaction |
|---|---|
| Registry session: `robot_id`, `session_id`, `writer`, `capabilities`, `firmware`, `peer` | Connection identity/socket and advertised metadata; constructed by the explicit application factory |
| Registry session: `profile` | Opaque application-owned profile handle; transport/registry never inspect it |
| Registry session: `rx_seq`, `packets`, `sequence_gaps` | Transport updates after identity/replay checks, before invoking the packet callback |
| Registry session: `tx_seq`, `pending` | `begin_command` guards connection/backlog and increments the sequence; application command encoder registers the pending operation/purpose before write, and ACK callback correlates/removes it |
| Registry session: `uptime_ms` | HELLO initializes it; application STATE callback alone refreshes this command-freshness anchor, never LOG/IMU/ToF receipt |
| Registry session: `ready`, `connected` | Factory defaults remain false/true; application ACK and disconnect callbacks retain original welcome/offline transitions |
| Registry: `sessions`, `max_robots` | Legacy writable FleetServer aliases; admission remains synchronous and occurs after authentication but before construction/carryover/replacement |
| Transport: `token`, `listener`, `handlers`, `closing`, `address`, `port` | Legacy writable FleetServer aliases over a single owner; token is never recorded or exposed by snapshots |
| Application (T02e): `profile` contents, `goal`, `explorer`, `resume_explore`, `resume_sensors`, `explore_faulted`, `last_drive_at`, `status`, `last_command`, `speed_mode`, `sensors_on`, `sensors_control`, `last_change`, `controller` | Control/navigation/profile state and presentation; remains in fleet_server pending explicit domain handles |
| Application (T02e/T02f): `odom`, `last_state_at`, `state`, `samples`, `imu`, `imu_yaw`, `imu_gap_s`, `yaw_rate`, `last_imu_at`, `imu_count` | Telemetry, estimation and freshness consumed by control; split through estimation/control handles in the next serial cards |
| Application (T02f): `map`, `trajectory`, `last_tof_at`, `tofs`, `tof_at`, `tof` | Mapping and latest sensor data; transport has no knowledge of these fields |
| Application server: `profiles`, `recorder`, `events` | Configuration selection, record output and human-readable events remain application-owned |

### Injected callbacks and invocation order

`TransportHooks` names every application crossing; callbacks are synchronous
unless shown as awaited below. They run inline, without adding tasks/queues or
changing when existing awaits occur.

| Hook | Current application adapter / invocation |
|---|---|
| `create_session(first, writer, capabilities, firmware)` | `_create_session`: choose the profile and construct the compatibility Session after admission |
| `prepare_session(s, old, first)` | `_prepare_session`: existing <60 s/nondecreasing-uptime odometry/map/exploration carryover before registry replacement; no waypoint resumption |
| `registered(s, first, carried)` | `_registered`: HELLO recording and connected event, after replacement and TCP_NODELAY |
| awaited `started(s)` | `_started`: await WELCOME, then create the existing controller task |
| awaited `packet_handlers[kind](s, packet, now)` | `_receive_state`, `_receive_tof`, `_receive_imu`, `_receive_ack`, `_receive_log`; unchanged domain statements, capability/readiness guards and awaits, returning decoded record data |
| `received(s, packet, data)` | `_record_received`: record decoded packet/pose after its callback succeeds; no record on rejected packet |
| `error(s_or_none, exception)` | `_connection_error`: existing rejection or connection-closed event text, retaining the same caught exception classes |
| awaited `disconnect(s)` | `_disconnect`: cancel/gather controller, attempt STOP, clear connected/ready, mark offline/goal fault, append offline event; transport then closes writer, awaits close and discards handler |
| awaited `stop()` | Existing application `stop`: after listener closes during server shutdown, before all session writers close |
| `closed()` | Recorder close after transport handlers finish |

The compatibility Session is **staged application code, not a permanent shared
cross-lane mutable object**. T02e/T02f may move its domain fields/callback bodies
into their owned modules and update the factory/wiring without modifying any
transport/registry implementation. T21a/T02g must replace cross-domain mutation
with their explicit handles/snapshots before parallel work. Callback acceptance
of a TransportSession does not grant another lane ownership of the class or of
other domains' fields. This extraction does not freeze new service contracts.

Preserved limits and behavior: 8 concurrent accept handlers, 4 default/maximum
active robots, 16 retained identities, 8 pending command cap, 2 s initial HELLO
read, 1 s subsequent read, 200 ms drain, 300 ms writer-close wait, 300 ms command
lease, unchanged controller timeouts and synchronous recording. Active duplicate
IDs are rejected even with valid credentials; no replacement/recovery policy was
introduced. Reconnect carries odometry/map/trajectory and exploration/sensor
intent only under the original conditions, resetting odometry anchoring.

`host/tests/foundation/test_host_transport_extraction.py` characterizes legacy
constructor compatibility, registry admission/history, domain-independent
imports, real loopback authentication/duplicates/teardown, independent callback
dispatch, identity/session/replay rejection, exact read/write/close deadlines and
teardown order, carryover boundaries, command wrap/backlog and stalled writes.
These are software/fake-device checks; no hardware was operated.


## T02e concrete host config, control, navigation and estimation boundary

The algorithms/models moved without body changes: `Profile`/`load_profiles` and
`ExploreConfig`/`config_for` live in `rrv2.config`; `Pose`, `Odometry`, `wrap`,
`count_delta`, `yaw_from_quat` in `rrv2.estimation.odometry`; `Waypoint`,
`wheel_speeds`, `guide` in `rrv2.navigation.guidance`; chassis/channel conversion
in `rrv2.control.channels`; sensor range reductions, `CliffDetector` and
`Explorer` in `rrv2.control.exploration`. The `fleet_navigation` and
`fleet_explore` compatibility modules re-export the same class/function objects.
`fleet_server.load_profiles` is likewise the config implementation.

### State ownership and compatibility facade

`Session` remains the legacy dataclass constructor/introspection/pattern-matching
surface. Its field descriptors route storage to separate domain owners, without
running a second set of field defaults or reading the monotonic clock twice.
The transport-owned fields remain in `TransportSession`; T02d compatibility tests
cover the unchanged complete positional/keyword signature. The facade is global
composition/legacy-client compatibility code, never a domain service argument.

| Owner | Fields / effects |
|---|---|
| `ControlState` | `goal`, `explorer`, `resume_explore`, `resume_sensors`, `explore_faulted`, `last_drive_at`, `status`, `last_command`, `speed_mode`, `sensors_on`, `sensors_control`, `last_change`, `controller` |
| `EstimationState` | `odom`, `last_state_at`, `state`, `samples`, `imu`, `imu_yaw`, `imu_gap_s`, `yaw_rate`, `last_imu_at`, `imu_count`; `update_odometry`, `record_arrival`, `receive_imu` preserve original computation/error ordering |
| Mapping staging in composition (T02f) | `map`, `trajectory`, `last_tof_at`, `tofs`, `tof_at`, `tof`; map pose/frame ingestion, carryover and allocation remain in `fleet_server` |
| Registry/transport | Identity, pending commands, readiness/connected state and STATE-only command uptime anchor remain their existing owner; only explicit composition callbacks change link flags |

`MissionControl` accepts a registry-read callback producing `ControlHandle`s and
a closing-state callback. A handle exposes only its own mutable `ControlState`,
explicitly enumerated read-only input properties, and named effects. It does not
expose Session, socket/writer, odometry or map objects. Input properties read the
requested field at the original read point, including after awaits: scalar values,
a detached profile copy, read-only copied state/pending/ToF-age dictionaries and
deep-copied ToF frames (nested lists retain the legacy decoder shape). Reading a
link/encoder field does not copy any ToF frames. Snapshot contents never grant
permission to mutate their owning service.

Pose is the deliberate live-read exception: `PoseReader` exposes read-only
coordinates of one captured `Pose`. The old waypoint path captures the pose
before awaiting SENSORS delivery and measures its initial error afterwards. A
STATE update during that await must remain visible; replacing/resetting odometry
must not redirect the previously captured pose. The view preserves both cases
without permitting navigation/control to mutate estimator coordinates.

### Mission and composition hooks

| Legacy responsibility | Current interface / ordering |
|---|---|
| Command payload/channel configuration | `control.commands.command_payload`; `_send` still owns begin-command → encode → pending/record → transport write order and excludes the token from records |
| WELCOME/controller task creation | `MissionControl.started(handle, controller_factory)`; factory still invokes the legacy `_controller` adapter after WELCOME completes |
| Reconnect intent carryover | `prepare_reconnect(handle, previous_control)` after existing map/odometry carryover and anchor reset; <60 s/nondecreasing-uptime decision remains staged composition for T02f |
| Disconnect cleanup | `disconnect(handle)`: cancel/gather controller → attempt STOP → explicit link-disconnected callback → control status/goal fault → event; transport closes writer afterwards |
| STATE control/estimation | `observe_encoders` before odometry update; map pose callback before state/uptime/arrival/trajectory updates; `state_received` then handles reached/coasted goal and sensor-off |
| ACK domain behavior | Composition validates/decodes/pops pending, then `acknowledged` handles CONFIG/sensor fallback, welcome readiness, and automatic explore resume |
| Mission commands | `explore`, `waypoint`, `forward`, `halt`, `stop`, `sensors`, `set_sensors`, `_controller`, `_resume_explore`, `_explore_step` live in `MissionControl`; existing FleetServer methods delegate |
| Mapping reset | `MissionControl.reset_map/reset_maps` invoke the explicit `ControlHandle.reset` callback; composition resets odometry then clears trajectory then allocates a calibrated map; event/record follow |
| External effects | Handle callbacks `send`, `event`, `record`, `reset`, `close`, `mark_ready`, `mark_disconnected`; record/write callbacks retain existing synchronous/await boundaries |

No new control policy is activated. Group exploration still reuses the first
selected profile's config; reset is allowed while a goal/explorer is active;
halt sends STOP then disables sensors; faulted exploration can automatically
resume after reconnect/CONFIG ACK. Controller polling remains 50 ms, drive
renewal 100 ms, state freshness 350 ms, ACK timeout 1.5 s and command lease
300 ms. Odometry invalid-interval/jump errors, IMU freshness/fusion/smoothing,
waypoint timeouts and synchronous recording remain unchanged.

T02f completed the map/capture/client/composition moves and mapping-owned state
described below, preserving the reset and lifecycle wiring above. T21a/T02g
freeze service contracts before parallel lanes. These extraction adapters are
not permission for future modules to take the broad legacy Session facade.

`host/tests/foundation/test_host_control_extraction.py` pins legacy identities,
import isolation, profile validation, owned state/alias behavior, read-only and
detached inputs, live pose across awaited sensor drain (including origin reset),
first-config group reuse, stop/reset/sensor policy, post-await link rechecks,
automatic explore resume, command bytes/channel mapping, controller timing and
odometry errors. Existing fleet/transport tests remain unchanged. Tests and builds
are software-only evidence; no physical robot was operated.


## T02f concrete mapping, recording, client and launcher boundary

This section supersedes the T02d/T02e mapping/composition staging notes above.
All five legacy modules remain identity-preserving import shims. The original
`python host/fleet_server.py ...` command invokes `rrv2.runtime.launcher.main`;
`run(args, publish=None, ready=None, shutdown=None)` keeps its original callback
and return behavior. `runtime.paths.ROOT` resolves the repository root from its
new location, preserving the default `data/` capture directory regardless of
working directory. Headless imports do not load Tk or web client implementations.

### Mapping ownership and inline composition

`MappingState` in `rrv2.mapping.state` owns `map`, `trajectory`, `last_tof_at`,
`tofs`, `tof_at` and `tof`. The compatibility `Session` now lives in
`runtime.session`; its original dataclass fields, positional/keyword constructor,
annotations and writable field aliases route to control, estimation and mapping
owners. Transport still owns only its original link fields. Domain services do
not receive the facade; runtime composition performs cross-domain wiring.

| Operation | Explicit mapping interface and preserved order |
|---|---|
| Session construction | `initialize(calibrated)` allocates the default map only for calibrated profiles, preserving an explicitly passed map for an uncalibrated profile; dataclass defaults run once |
| Encoder sample | Runtime estimates odometry, calls `observe_pose(uptime_ms, calibrated, encoders, PoseReader)`, then updates STATE/uptime and estimator arrival, calls `record_position(x_m, y_m)`, then awaits control processing |
| ToF sample | Runtime validates advertised capability/readiness and decodes; `receive_frame(data, uptime_ms, now, anchored)` stores the latest frame, integrates inline if map/encoder anchor exist, updates per-sensor age, sets sensor-zero compatibility field, and updates last ToF age; transport records only after success |
| Reconnect | Runtime keeps the original recent/non-reboot decision; carries odometry, `carry_from(previous_mapping)` preserves only map/path identity, resets estimator anchors, then passes control reconnect intent; latest ToF dictionaries are not carried |
| Control-mediated reset | Runtime callback replaces odometry first; `reset(calibrated)` clears the existing trajectory then allocates a new map; control emits the original event/capture afterward; latest ToF fields remain unchanged |
| Client map access | `MapReader.snapshot()` and `render_png()` call the captured live map synchronously; no grid/config/estimator mutation handle is exposed |

`LiveMap`, `MapConfig`, `frame_points`, `png_bytes` and `replay` moved mechanically
to `mapping.live_map`; scan matching, pending frame integration, time interpolation,
map reset/replay semantics and PNG bytes are unchanged. The synchronous recorder
moved mechanically to `storage.recorder`: one compact finite-only JSON object
per line, flush after every event, then count increment. Filenames, UTC stamping,
capture payloads, exception propagation and close ordering are unchanged. There
are no worker tasks, queues, checkpoints or new backpressure policies here.

### Embedded clients and runtime lifecycle

`ClientAPI`, `ClientRobot`, `ClientProfile` and `MapReader` in `api.client` are
frozen in-process read/command adapters assembled by `FleetServer.client_api`.
They expose snapshot reads, robot key/camera URL, map snapshot/render methods,
read-only profile summaries, and named existing exploration/stop/reset/forward/
waypoint/sensor commands. They do not expose Session, socket, control state,
estimator, mutable profiles or map grids. Client snapshots are detached copies
of the unchanged legacy snapshot structure, including nested ToF lists;
`FleetServer.snapshot()` retains its original shallow compatibility behavior.

`WebServer(fleet, host, port)` remains accepted and normalizes a FleetServer to
its client adapter; a ClientAPI can also be supplied directly. HTTP routes,
methods, payload fields/bytes, status/errors, offline profile listing and map
rendering stay unchanged. The adapter is not a persistent service API: web
remains unauthenticated on its configured address and renders maps inline;
T18a/T18c own service conversion and policy. No new authentication or subscription
policy is activated by this extraction.

Dashboard still embeds the runtime loop in its non-daemon worker thread. Its
ready callback retains only the client adapter; snapshots still use the existing
one-item latest-value queue and commands use the worker's event loop. Tk version/
display checks and shutdown-event → join(timeout=3) → destroy ordering remain.
`runtime.launcher` preserves server startup, ready callback, optional web startup,
simulator tasks, 100 ms loop, optional sensors/forward rehearsal, and finally
web close → fleet close → simulator cancel/gather. `SimRobot` and demo profiles
moved mechanically to `simulation.robot` with unchanged wire/sensor/motion math.
Empty teleop/camera client packages are ownership scaffolding, not implementations.

`host/tests/foundation/test_host_service_extraction.py` covers module identities
and import isolation; mapping aliases/carry/reset and partial failure ordering;
encoder/map/control ordering; exact JSONL bytes and synchronous flush/failure count;
client ownership and snapshot keys; all HTTP routes and real-loopback error/header
responses; headless launcher with real TCP simulated sensors and cleanup; legacy
CLI validation/default dispatch; and mocked Tk wrapper/worker shutdown and queue
behavior. Tests open no physical device and construct no actual Tk window.


## T03a dormant configuration contract

`rrv2.config.schema.validate_document` validates detached JSON objects using
offline Draft 2020-12 schemas plus finite/type, geometry, capability and resource
checks. `canonical_bytes` implements RRV2-PYJSON-1; `config_hash` hashes a validated
resolved document. The legacy loader/runtime imports neither API; no firmware
settings, mapper geometry, loading or activation behavior changes.

`contracts/interfaces/config.md` freezes hardware → robot → experiment resolution,
policy allowlists, whole-array semantics, atomic radio replacement, physical
identity/name binding, calibration revisions/frames/units, compiled capability
constraints, secrets separation and stopped-only persistence/ACK/rollback rules.
T03b implements the resolver and strict lexical parsing/migration; T04a/T04b own
configuration transactions and device activation. Resolved fixtures and canonical
bytes/hash live in `host/tests/fixtures/config`; tests in
`host/tests/contracts/test_config_schema.py` never activate hardware. All examples
are synthetic/unvalidated; hardware budget values and calibration revisions are
not measurements or operational qualification.

## T21a dormant wire and cross-lane contracts

Legacy `host/fleet_protocol.py` and `include/protocol/fleet_wire.h` remain unchanged
and are the only runtime codecs. New `host/rrv2/protocol/contracts.py` exports
frozen `Frame`/`Offer`, `decode_frame`/`decode_offer` and `ContractError`;
`include/protocol/contracts.h` provides fixed-width, allocation-free equivalent
`fleet_contract` codecs. V2 decoding requires explicit opt-in; neither module
negotiates, loads configuration, changes scheduling or activates a capability.
`host/tests/fixtures/wire/contracts.json` and `host/tests/contracts/test_wire_contracts.py`
with native `wire_contract_test.cpp` pin cross-language bytes and malformed bounds.

`contracts/protocol/fleet-v2.md` defines exact legacy-safe upgrade, boot/session/
authority/acquisition identity, hashes/transaction prefixes, time/wrap/freshness,
feature dependencies and queue classes. T04a owns transaction payload codecs;
T21b owns live negotiation through the required protocol-policy seam.
`contracts/interfaces/{transport,diagnostics,control,sensors,estimation,mapping,
storage,navigation,camera,clients}.md` materialize all BOUNDARIES obligations;
`types.md` defines immutable shared values and `config.md` retains T03a's schema
and activation contract. Factories, callback ownership, size/time limits and
legacy/future distinctions are explicit. These documents are not feature
implementations and do not authorize a lane to edit another owner's paths.

`contracts/interfaces/gate-adapters.md` lists concrete **required, not yet
implemented** gate hooks: camera owner-local boot, immutable config propagation
to mapping/estimator/control, awaited recorder closure, inert host service
factories/subscriptions, and protocol-owned negotiation policy bindings. The
integrator schedules serial T02h (firmware), T02i (host), T02j (protocol) scaffolding
before T02g verifies them and seals Phase 0. No post-gate lane may substitute an
unbounded queue, mutable Session or direct motor/socket access for these hooks.


## T02h concrete firmware lifecycle extension points

These hooks are implemented scaffolding, not active local mapping, navigation or
camera recovery. They allocate no queues, start no tasks and introduce no new
hardware effects. `src/app/runtime.cpp` retains the existing USB, motor, sensor,
fleet and camera calls in their original relative order and retains both exact
camera success/failure log messages.

| Hook paths / exact signatures | Owner after gate / invocation / future activation |
|---|---|
| `include/camera/camera_stream.h`, `src/camera/camera_stream.cpp`: `bool camera::boot()` | Camera; app setup invokes under the existing `CAMERA_OV` guard after `sensors::begin()`. Calls existing `begin()`, calls `startServer()` only on success, returns the begin result. T19a may activate independent recoverable startup behind this seam. |
| `include/estimation/service.h`, `src/estimation/service.cpp`: `void estimation::begin()`, `void estimation::service()` | Mapping; setup calls begin after existing camera setup/logging; each loop calls service after sensor acquisition. Defaults are empty. T13a owns later local estimation/grid work. |
| `include/navigation/service.h`, `src/navigation/service.cpp`: `void navigation::begin()`, `void navigation::service()` | Navigation; begin follows estimation begin; service follows estimation service after acquisition. Defaults are empty. T16c owns later local path tracking; T02j first adds dormant feature dispatch. |
| `platformio.ini`: `+<estimation/>`, `+<navigation/>` | Contracts composition/build ownership; production `rrv2` filter supplies all eight production/OTA variants by inheritance. The four diagnostic source filters remain unchanged. |

Camera boot keeps the original detection/sleep/server behavior, including returning
sensor success even when HTTP startup fails. Disabled-camera app startup still
calls no camera hook; direct disabled `camera::boot()` returns false without work.
No camera recovery, retries, control policy, sensor power policy, timeout, frame
bytes, mapping or navigation algorithm is changed here.

`host/tests/foundation/test_firmware_adapters.py` compiles real app/USB composition
against fake owner hooks, proving setup/loop reachability, unchanged prior call
ordering, offline-sensor behavior, camera branching and USB behavior.
`host/tests/foundation/test_firmware_lifecycle_seams.py` separately compiles the
real camera implementation against SDK fakes with camera enabled and disabled;
it verifies detection success/failure, sleep-before-server ordering and HTTP
startup failure. It also links the real empty estimation/navigation modules
without hardware libraries and traps C++ heap allocation. These are native
software checks only; no physical camera or robot validation is claimed.


Per D042, these shared foundation characterizations remain contracts-owned after
Phase 0. T19a's intentional startup-policy change requires an approved,
capability-aware contracts test migration; T02g must track that dependency.
The legacy failure/startup assertions must not be silently waived or deleted.

## T02i immutable host inputs and optional lifecycles

`rrv2.protocol.types` supplies shared frozen `Revision`, `Ok`/`Error`/`Code`,
`Result` and bounded `ReadOnlyJSON` helpers. `freeze_json` detaches recursively,
rejects cycles/nonfinite values/invalid keys, caps depth at 32 and compact UTF-8
JSON at 65536 bytes, and preserves signed64/u64 integers exactly. This generic
in-process helper does not impose the configuration document's 2**53 bound.
`rrv2.config.snapshot.ConfigSnapshot` validates an already-resolved document,
identity, canonical bytes/hash, calibration revision and immutable tree; it does
not resolve layers, migrate profiles or manufacture activation acknowledgments.
`rrv2.config.runtime.snapshot_for(profile)` returns None until T03b implements
lookup. Construction of an active record requires a nonzero epoch; only the
future acknowledged activation owner may supply one.

`runtime.session.Session.__post_init__` looks up and binds one identical snapshot
before legacy Odometry/map initialization. Its existing dataclass fields,
constructor positions, matching, default factories and clock calls are preserved;
configuration is dynamic private storage, not another dataclass field.
`estimation.state.EstimationState` and `mapping.state.MappingState` expose
`bind_config`, `prepare_config` and read-only `config_snapshot` inputs.
**prepare_config is pure preflight and returns a non-failing pointer-swap commit:
no callbacks, suspension, domain allocations, hardware or additional mutation/irreversible effects
may be added to that commit.** Session prepares both owners before either commit,
then publishes its shared control read. A rejected preparation leaves all three
consumers on the old snapshot. Future owner validation belongs in preparation.

`FleetServer.activate_config(key, session_id)` delegates to
`MissionControl.activate_config`; its narrow `ControlHandle.activate_config`
effect refreshes through snapshot_for, fences the captured session identity,
checks control-owned eligibility, and binds synchronously with no await. The
default eligibility rejects absent/disconnected/unready/stale/future STATE,
unknown or nonzero PWM, outstanding commands and active/resumable missions;
it uses the existing .35-second STATE freshness threshold. Snapshot robot ID
must match. This is an explicit input-update seam, not configuration persistence,
physical stopping verification, a new stop policy or permission to arm. No legacy
path invokes it automatically. Future control activation can use the existing
handle without taking runtime ownership.

`navigation.service`, `camera.service` and `api.service` each expose owner-local
`create_runtime_service(RuntimePorts)` returning an inert start/close adapter.
`runtime.services.Services` creates them in that order after the existing fleet
listener starts. No factory starts a task; all defaults add zero subscriptions,
queues, threads, endpoints or policies. Factories receive frozen `RuntimePorts`
from `api.client`: narrow ClientAPI, immutable configuration lookup, the control
service-command callback and an owner-scoped subscription callback. The optional
service ClientAPI retains detached read shapes, redacts the fleet credential and
URL credentials, and redirects legacy command slots to the rejecting control
callback; the existing embedded GUI ClientAPI remains unchanged. New service
commands must use `MissionControl.service_command(ServiceCommand)`, which rejects
all gate operations as unsupported before interpreting future payload schemas.
It neither grants authority nor silently invokes a legacy motion operation.

Subscriptions are synchronous owner-loop callbacks with eight listeners maximum
per service, detached immutable `ServiceEvent` envelopes capped at 65536 encoded
bytes, idempotent cancellation and no delivery after close. Lazy producers avoid
copying/encoding/additional clock reads when no matching listener exists.
Publication is at successful registry registration/disconnection, recorded
STATE/IMU/ToF dispatch, config input update and control-mediated reset. Payloads
are allowlisted numeric/identity/revision records; raw LOG, HELLO bytes, firmware
text, exception details and credentials are excluded. Health/map_revision remain
reserved topics until owners supply actual events; no synthetic revisions or
health data are invented. Listener exceptions or awaitable returns cancel only
that subscription and append a fixed redacted failure notice to the existing
bounded event deque. No subscriber may block, await or reenter mutation.

On startup failure, the runtime closes the listener and attempts reverse service
cleanup, including a service whose start partially ran, then recorder closure;
factory/start exceptions remain the original startup error. Normal teardown keeps
legacy listener → stop → writers → handler join ordering, then closes services
API → camera → navigation and awaits `Recorder.aclose`. Close attempts continue
after a service error; recorder closure runs finally. The default aclose calls
legacy close immediately without suspension. `TransportHooks.closed` calls once
and awaits only awaitable results, retaining synchronous callback compatibility
and original exceptions. T15a may add an awaited drain behind the owner seam.

`host/tests/foundation/test_host_lifecycle_seams.py` uses validated fixtures,
replacement owner factories, real loopback listeners and fake writers to verify
these hooks, atomic rejection, exact u64s, bounded ownership, credential omission,
subscriber faults, partial-start cleanup and delayed recorder drain. Existing
extraction characterizations remain unchanged. Builds/simulation do not establish
physical stopping, calibration, radio or hardware outcomes.

## T02j dormant common and feature vocabulary

`host/rrv2/protocol/types.py` extends the existing Revision/Result/JSON module with
shared identities, Stamp, Pose2, Velocity and Submit. Existing Revision/Ok/Error
class identities stay unchanged. BootIdentity explicitly represents diagnostic
robot/boot identity before a connection; LegacyIdentity has no boot field.
`include/protocol/types.h` supplies namespace `protocol` equivalents, optional
fields, bounded borrowed byte/ASCII-ID/UTF-8-text views and Result status/detail
with typed output parameters. Native callers range-check wider/signed values
before narrowing to fixed-width fields and call validators at publication.
Neither language generates clocks, acquisitions, calibration, boot IDs or grants.

`rrv2.protocol.features` and `include/protocol/features.h` define the closed
config/authority/motion/reservation requests, command/config results, diagnostic
Event/Metric, Sample/Estimate, SampleStamp/StateSample, FeatureHooks, Action and
Disposition. Python records are frozen and detach collection inputs; byte payloads
must already be immutable bytes. Request subtype-unused fields are zero/empty;
invalid identities, tags, bounds and nonfinite typed numeric values are rejected.
Estimate covariance checks preserve original symmetry/diagonal signs and use
exponent-scaled correlations, avoiding loss of small covariance components under
a global normalization. Native aggregates expose corresponding `valid(...)`
checks; typed event size/publication checks reject invalid union tags.

Sample stream labels are `state`, `imu`, `tof:0`, `tof:1`, `tof:2` (D070).
STATE/IMU use sensor zero; ToF labels and the leading legacy payload sensor byte
must agree with the fixed A/B/C slot index. STATE and IMU retain exact legacy
20/45-byte body sizes; the original payload bytes remain intact. Full ranging/IMU
body parsing stays with the future protocol codec, not this in-process vocabulary.
Equal acquisition IDs across different ToFs remain distinct observation keys.
Unknown acquisition time/revision and pre-session diagnostics can remain explicit
local values; they cannot be admitted as complete v2 reply frames.

`FeatureReplyBuffer` and `Disposition` cap publication at eight entries and 4096
combined encoded bytes, counting the v1/v2 envelope plus all measurement/event
prefixes. Python constructs immutable tuples; native `publish` validates the
complete input before copying any record or updating count/used_bytes. Failure
leaves existing storage unchanged, including when a later item fails. Native
buffers have eight caller-owned value slots and no dynamic allocation or hidden
payload arrays. `event_size` / `encodedSize` calculate sizes only; no new wire
encoder or negotiation is activated. A successful config result requires a
nonzero epoch/hash matching the requested hash, but only the eventual owner can
prove persistence; constructing a value or accepting a buffer is not that proof.

**Native view lifetime:** publication copies records, not backing bytes behind
Sample.payload, Id/zones, diagnostic metrics, Text, or Action.frame/event pointers.
Inputs borrow only for the synchronous callback. Returned records must use
caller-provided or owner-retained backing storage that remains alive and stable
until the immediate synchronous consumer copies/encodes it; producer stack
locals cannot back returned views. Borrowed output storage must not be reused
prematurely. T02k/T02l must make bounded owned copies before any deferral, await,
queued send or drain barrier; copying the record struct alone is insufficient.
The current scaffolding neither enqueues views nor claims deep native ownership.

FeatureHooks defaults return unsupported/absent without changing caller outputs.
Action hides its potentially credential-bearing Frame from Python repr; policy
executors still must keep sealed bytes private. The native header shields the
legacy codec dependency from Arduino's DISABLED macro and restores the caller's
macro afterward. These are inert vocabulary modules, not domain/transport hooks:
T02k binds the real host policies/routing, T02l binds native policies/routing and
exact acquisition lookup, and T21b later activates negotiation. T02g must still
verify actual caller reachability; these declarations alone do not satisfy it.

`host/tests/foundation/test_protocol_feature_values.py` and separately compiled
`protocol_feature_values.cpp` cover bounds, subtype fields, immutable detachment,
cyclic/invalid inputs, exact u64 values, diagnostic pre-session identity, per-ToF
keys, frame-size budgets, all-or-nothing publication, unsupported defaults,
UTF-8 and include-order hazards. Native operator-new traps and fixed-size assertions
verify allocation-free values; paired extreme/singular covariance cases and a
deterministic exact rational oracle check numerical boundary parity. Firmware
compilation and fake-value tests establish no physical result.

## T02k host session policies and typed owner binding

`rrv2.protocol.session.create_policy(Credentials)` now supplies one policy per
accepted connection. Its default selects only v1, wraps the original envelope
and command layouts, emits empty legacy dispositions, and returns unsupported
for typed dispatch/encoding. Negotiation remains T21b. `Credentials` retains
only private authenticate/seal callbacks; the protocol-owned `credential_field`
selects exact reserved slices, so future protocol layouts require no network edit.
No credential callback, frame payload or sealed bytes enter contexts/owners.

`ConnectionServer.read_frame` asks the policy for a bounded selected header size
before reading at most eight extra header bytes and 4096 payload bytes, then
uses policy decode. Initial reads keep 2 seconds, subsequent reads 1 second,
writes/drains 200 ms and close waits 300 ms. A negotiating disposition may keep
the same pending read across tick deadlines without losing a partial header or
payload; legacy timeout still closes. Context supplies monotonic time and the
immutable configured connect budget (5000 ms without a snapshot), not a changed
legacy I/O timeout. No default negotiation, capability or authority is enabled.

Authentication precedes registry admission and policy begin; identity, selected
boot, sequence and applicable tokens precede received transitions. Actions run
in order, including write/drain barriers, validated selected-version changes,
control-mediated stop, deferral/resume, typed delivery and close. Published and
encoded action bytes both remain within the eight-action/4096-byte budget.
Explicit v1 command sends advance the common sequence counter and retain legacy
pending ACK bookkeeping. The policy sees every outgoing template through encode,
including WELCOME and STOP effects, and can track/translate or reject it after
selection. This is the T21b extension point; the transport never guesses a new
wire version from a peer byte. Failure prevents later resume, attempts control
stop and closes; policy errors/cleanup failures use fixed redacted text.

Runtime holds controller creation and successful WELCOME/CONFIG ACK effects in
private dynamic session attributes, not new dataclass fields/default factories.
WELCOME is sent once even when controller creation is deferred. Successful held
WELCOME ACK records only private handshake evidence: STATE may supply stopped
telemetry, while ordinary ready remains false and control readiness stays gated
throughout deferral. `MissionControl.protocol_stopped` reads fresh zero PWM
without treating carried exploration intent as current motion. Resume creates
one controller and replays each held ACK once; SENSORS/CONFIG and exploration
resume retain their existing owner order. None of this runs under the default
legacy dispositions. Constructor positions, Session matching, fields and default
clock calls remain unchanged. Existing config prepare stays pure; its commit
remains a non-failing pointer swap.

`TransportHooks.features` binds authenticated immutable values to runtime routing.
STATE/IMU reach `EstimationState.receive_feature`; successful STATE passes the
same Sample and detached Estimate to `MappingState.receive_feature`. ToF uses
`snapshot_estimate()` or None. Both owners retain the same bound immutable config;
no Session/socket/odometry object crosses their boundary. Command/config results
reach MissionControl, reservations reach the navigation runtime service, and
health reaches bounded service subscriptions and a numeric allowlisted recorder
entry with exact robot/boot/session identity and optional received/UTC clocks.
Control-category health (including correlated authority results) also reaches
MissionControl once. Owner defaults are unsupported/None without side effects.
Malformed callback results close/disarm; ordinary unsupported results remain inert.

`MissionControl.feature_sender(identity)` obtains a narrow callback capturing the
current session. Typed requests use policy encode_request; later completions use
encode_event. Rechecks occur after asynchronous policy/owner work and immediately
before writer.write after encode, returning explicit stale loss for replaced or
closed sessions. Returned replies use the shared FeatureReplyBuffer bounds. The
closed FeatureRequest/Event types and Revision/Result identities remain T02j's;
there are no private domain substitutes or new v2 algorithms.

`test_host_policy_binding.py` runs the real transport/runtime with StreamReader,
fake writers and replaced owner/policy factories. It verifies the full stopped
WELCOME/STOP/offer/selected-v2/resume seam, exact drain ordering, failure cleanup,
held CONFIG/sensors/exploration effects, identity/replay/authentication rejection,
fragmented/coalesced/truncated/oversize reads, ticks with partial bytes, typed
owner routing, immutable config/estimate, health correlation and stale work at
both asynchronous encoding boundaries. The earlier transport characterization
only migrates its fake-read injection from wire.read_packet to read_frame and
converts the same input packets to Frame; its timeout, bytes, lifecycle order and
state assertions are unchanged. No robot, camera, radio, physical stopping or
calibration result is established by these software checks.

## T02l native policy and bounded ownership prerequisite

`include/protocol/session.h` supplies the inert header-only `protocol::SessionPolicy`,
`CredentialHooks`, `ProtocolContext`, `makeContext`, `credentialField`,
`OwnedDisposition`, and `OwnedReplies`. Running firmware does not yet include this
policy; real network/application binding and partial-write execution are T02m.
No v2 advertisement, authority/config activation, sensor metadata generation or
changed runtime deadline is enabled by this card.

The default policy selects RX76, v1 command lengths37/39/50, and unchanged envelope
encoding; typed dispatch/encoding/version selection remain unsupported. Framing
preserves legacy zero/wrong robot/session IDs and unknown commands for the existing
CommandGuard STOP+ACK result path. Private credential callbacks use protocol-owned
reserved token layouts; sealed output may only alter the token slice. Contexts
contain detached identity/status/time/config/capabilities and no frame/secret.

`include/protocol/features.h` adds the approved bounded `PolicyConfig` projection,
`ConfigReadiness` enum and `FeatureHooks.read_config` false/unchanged default.
The projection is not a full parsed configuration or proof of activation. Context
construction requires a matching robot ID and valid owner-provided projection;
active needs nonzero config epoch/calibration revision/hash. Unknown config stays
absent with an explicit 5000 ms policy budget fallback, independent of legacy
network deadlines. Local connected identity may carry the network-owned stable
boot value before version selection; policy never creates clocks or identities.

Owned containers validate every item before mutation, enforce eight items/4096
encoded bytes, and copy all pointees into their own bounded storage. Metadata
arrays have native type alignment. Copy/move is disabled; self-aliasing record or
backing inputs are rejected atomically. Only active records are read/copied;
uninitialized unused action slots are not inspected. Clear/replacement/destruction
wipe the sensitive byte arena. These objects require static/owner storage, not
large loop-stack locals. Actual object bytes and callback stack frames are
separate budgets from encoded bytes.

`host/tests/foundation/test_native_session_policy.py` compiles
`native_session_policy.cpp` with allocation traps, AddressSanitizer and
UndefinedBehaviorSanitizer. Checks cover selected framing/legacy guard inputs,
exact v1 output, private token layout and sealing invariants, absent/invalid config,
unsupported output preservation, every event/action union, poisoned/reused source
buffers, maximal native metric/zone arrays, exact wire bounds, atomic rejection,
aliasing, alignment and sensitive release. Separate compiler stack-usage checks
cap each native helper frame at512 bytes; object-size assertions bound static
storage. These are unit/software checks, not real-caller or physical validation.

## T02m — Native policy callers and application feature binding

`src/network/fleet_network.cpp` now owns the real protocol executor: private
CredentialHooks, per-connection SessionPolicy lifecycle/context, selected RX
capacity/header/decoder, one sequence stream through policy.encode, ordered
OwnedDisposition drain barriers, and bounded OwnedReplies completion emission.
Backing buffers are static; retained credential/frame storage is erased on use
and teardown. The default still admits RX76, queues TX8192, and preserves legacy
CommandGuard/token/replay STOP/error ACKs, coalescing, drop rules and deadlines.
Explicit negotiating mode can use its validated context budget; tick remains
reachable during partial writes without resuming pending work prematurely.

`include/network/fleet_network.h` preserves the four-callback fleetBegin ABI and
adds the optional FeatureHooks overload plus fleetEmitFeature. Runtime binds
`control/service.h` dispatchFeature/readRevision/readPolicyConfig/captureState,
`navigation::dispatchFeature`, and `sensors::sampleStamp`; control/navigation
receive the outbound emitter for later owner-loop completions. Defaults are
unsupported/false and do not activate configuration, authority, navigation,
acquisition metadata, or negotiation. Sample kind arguments use fleet wire kind
constants. ToF stamp lookup reads the emitted raw acquisition sequence at +2,
IMU uses the explicit sequence, and selected-v2 STATE uses one coherent owner
snapshot; missing/invalid metadata is a counted drop. Completion identity is
checked against the current robot/boot/session before encoding and queueing.
Local boot identity is generated once per application startup, separate from
wire version and stable across TCP reconnects.

`host/tests/foundation/test_native_network_binding.py`,
`native_network_binding.cpp`, and `native_network_policy.h` exercise the actual
network caller with fake SDK and default/replacement header policies. They cover
legacy bytes/Guard outcomes, fragmentation/coalescing/truncation/oversize,
selected parser admission, producer reuse, partial/preexisting-write barriers,
failures/teardown, typed owner routing/authentication, exact sample metadata,
coherent STATE, outbound session fencing, deadline reachability, static buffer
budgets, stack reports and absence of allocator references. Updated
`test_firmware_adapters.py` exercises actual runtime bindings while retaining the
original startup/loop/USB characterizations. These are software proofs only.

## T02g final boundary audit and numeric query route

The current acceptance/evidence index is [PHASE0-REPORT.md](PHASE0-REPORT.md).
Earlier staged T02d/e/f/T21a/l statements above are historical; later concrete
sections supersede them. All required adapter declarations now have real
composition/caller tests; feature behavior remains in its assigned owner cards.

`rrv2.protocol.map_query` holds immutable bounded Readiness/Query/Occupancy/
TileRequest/Tile and a frozen MapQueryPort. `rrv2.mapping.query.create_query_service
(lookup,inventory)` is the owner-local once-per-FleetServer factory, currently unsupported
without reading maps or allocating workers. Its lookup returns only a frozen
MapInput(identity, opaque local generation, connected flag, mapping-owned state), never Session.
`rrv2.runtime.map_queries.bind_queries` validates and fences the resulting port;
FleetServer start supplies its current mapping lookup before optional factories.
`RuntimePorts.map_query` reaches navigation/camera/API for that exact instance.
The old four-argument RuntimePorts construction and two-field MapReader remain
compatible; no legacy snapshot/CLI payload changes.

Successful results are rechecked after callbacks against current connection/reset
generation, mapping/map identity and immutable config snapshot. Control-mediated
reset rotates a private token even when the map stays None. Invalid values,
mismatched query echoes, callback/async failures and reentrancy return typed
errors; no grid/Session/exception detail escapes. Mapping owns actual committed
revision queries/caches in T15c; navigation T16b can use this port without edits
to API/runtime. Exact bounds, signatures and error meanings live in mapping.md.

`test_map_query_port.py` replaces the real mapping and optional service factories
in two running loopback FleetServers. It checks same-ID isolation, immutable
bounds, reset/replace/config/disconnect/close fences, malformed callbacks and
startup cleanup. `test_phase0_boundaries.py` covers complete domain import trees,
headless transitive imports, native reverse includes, source discovery, downstream
ownership and legacy CLI help. The existing lifecycle test only extends its
RuntimePorts field assertion to check the new typed port; all behavior assertions
remain.

All51 downstream Owns/Reads lists were audited;13 historical Reads entries were
resolved by integrator main952586a. T14b registration, T14c/d graph and T15b replay
remain intentional new owner-local paths. Existing legacy shims and unassigned
USB/board paths are read-only unless explicitly granted later. T13a now depends
on T11b's bounded immutable sensor snapshot provider (063142d/9bd4118); no mapping
card may substitute mutable I2C-driver access. Shared foundation tests transfer to
contracts after integration, with explicit D042 migrations listed in the report.

The query factory also receives an instance-bound inventory callback returning
Result[tuple[str,...]] for up to16 sorted retained robot keys. It includes offline
maps; overflow returns FULL, closure CLOSED. MapInput.connected is immutable and
fenced across a call, leaving static-map readiness to mapping. T14a/T15c can
enumerate current sources without a singleton; owners validate all contributing
source generations/revisions for fusion. Tests cover isolated inventories,
reconnect/reset/removal membership, offline queries, exact capacity and closure.
