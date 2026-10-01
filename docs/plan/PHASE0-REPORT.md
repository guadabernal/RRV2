# Phase 0 boundary gate — T02g

Audit date: 2026-09-30. Original baseline `c40581c`; assignment base
`b377442d69a6168633ec3abbc779a75df2a9da3a`. This is a software boundary and
compatibility report, not evidence of physical calibration, stopping, radio,
thermal, camera or multi-robot qualification. Feature behavior remains with its
assigned cards. T02g adds only the approved inert numeric query port; deadlines,
wire bytes, legacy payloads and default operating policy stay unchanged. The
implementation was rebased onto main `9bd4118d9be289e973da1a1ca5566198c83a898b`.

All explicitly enumerated T02h–T02m concrete gate adapters are reachable through real composition and
transport callers with fake owners/policies. The final cross-lane audit found a missing instance-bound numeric map-query port
and an unsatisfied sensor snapshot dependency. Both are resolved under approved
main amendments063142d/9bd4118 and the tested adapter below. No unresolved gate
request remains.
The new architecture suite checks the complete current domain tree, not only
selected imports. Existing foundation characterizations and the original 66
host cases remain enabled. Integrator review/merge remains required to release
post-gate work.

## Interface inventory

Paths below are repository-relative; Python names omit `host/`. Each interface
has a current compatibility adapter and an owner for future behavior. A planned
API/budget is a contract constraint, not a claim that its algorithm/worker runs.
All eleven documents in BOUNDARIES.md are accounted for.

| Interface / post-gate owner | Stable current module, callback and binding | Data and resource bounds | Compatibility and reachability proof |
|---|---|---|---|
| Configuration / contracts; activation / control | `rrv2.config.runtime.snapshot_for(Profile)`; `runtime.session.Session` binds the same `ConfigSnapshot` to estimation/mapping; `ControlHandle.config_snapshot` reads it. `MissionControl.activate_config` uses the stopped, captured-session effect. Firmware `control::readPolicyConfig/readRevision` in `include/control/service.h` is bound from `src/app/runtime.cpp`. | Detached immutable validated JSON/revision/hash; shared JSON envelope ≤65536 bytes. Native `PolicyConfig` is an optional by-value projection with validated robot/revision/readiness/connect budget, not full host JSON or activation proof. Prepared owner inputs commit synchronously as non-failing swaps. | `test_host_lifecycle_seams.py::test_snapshot_identity_immutability_before_initialization`, `test_atomic_stopped_config_activation_and_generation_fencing`; native policy config absent/invalid/mismatch tests. Default snapshot is None, native false leaves absent; old profiles and constructor remain unchanged. |
| Transport / network; codecs/policy / contracts | `rrv2.transport.server.ConnectionServer/TransportHooks`, `rrv2.registry.sessions.RobotRegistry`; protocol-local `rrv2.protocol.session.create_policy(Credentials)` and `include/protocol/session.h::SessionPolicy`; `src/network/fleet_network.cpp` owns execution and private credential callbacks. | Authenticated robot/boot/session identity; selected prefix/header ≤34 bytes, v2 payload ≤4096; ≤8 actions/replies and ≤4096 full encoded bytes per disposition/buffer. Native retained backing is static, owned, erased after use. Default native RX76/TX8192; host 8 accepts, 4 robots, 16 retained identities, 8 pending commands. | `test_host_policy_binding.py` real-reader/fake-policy tests cover authentication before effects, held WELCOME/CONFIG, selected parser, ordered drain, stale async completion and failure close. `test_native_network_binding.py` compiles actual network callers with default/replacement policies under ASan/UBSan; covers fragmentation, producer reuse, partial/preexisting writes, one sequence, teardown/deadlines. V1 timing/guard/error ACK remains characterized. |
| Diagnostics / network; shared typed values / contracts | Network-owned `fleetBegin/fleetPoll` and boot identity in `src/network/fleet_network.cpp`; typed `Event` in protocol features; runtime `_receive_feature` feeds bounded health subscriptions and redacted recorder; control-category health also goes once to control. T06a/T06b implement their local diagnostic ring modules behind owner-local startup. | One boot identity per app startup, stable across reconnects; ≤16 numeric metrics, closed source/category/reason vocabulary, exact integer IDs. No raw credential/packet/exception text in typed diagnostic records. Future ring has explicit item/byte capacities and copied replay limit. | Native `identity`, `deliver`, `completion` scenarios; host `test_typed_delivery_routes_owners_and_detached_estimate` verifies exact identity/times and redaction. No ring or SDK diagnostic policy is falsely claimed active. Existing app Wi-Fi text log remains compatibility-only. |
| Control / control | `include/control/motors.h`; `MissionControl` and `ControlHandle` in `rrv2.control`; named reset/send/read/config effects supplied by runtime. `control::dispatchFeature/captureState` in `include/control/service.h` and host `receive_feature/feature_sender` are bound through the policy. | No broad Session/socket/map/odometry mutation handle crosses to control. Typed requests/replies share action bounds. Coherent STATE snapshot supplies one encoder/output acquisition. Planned remote lease max350 ms and stopped reset barrier are future policy, distinct from existing300 ms lease. | `test_host_control_extraction.py` detached inputs, captured live pose across await, reset/halt/ACK/controller characterizations; host request routing/stale sender tests; native dispatch/stopped/samples tests. Default feature dispatch unsupported, capture false; current motor timer/lease behavior preserved. |
| Sensors / control | `include/sensors/service.h`, `src/sensors/service.cpp`: bind/begin/power/IMU/acquire callbacks and `sampleStamp(kind,sensor,seq,out)`; app binds stamp lookup to network feature hooks. | Three fixed A/B/C slots (CAM A/B), one IMU; state has its separate kind. Metadata belongs to exact captured sequence, not serialization/latest time. Planned4-entry stamp ring per stream; misses reject/count v2 measurement. Shared sample body ≤4096. USB configuration/primary handles remain synchronous compatibility-only. | `test_sensor_extraction.py` real service/driver fakes exercise demand, power, recovery, acquisition order and exact16/64-zone bytes. Native `samples` verifies exact ToF/IMU sequence, coherent STATE, metadata miss and identity. Default stamp false preserves v1 without inventing acquisitions. |
| Estimation / mapping | `rrv2.estimation.state.EstimationState` update/arrival/IMU/reset via composition, immutable config binding, `receive_feature/snapshot_estimate`; `include/estimation/service.h` begin/service called by app. | Immutable typed Estimate carries9 finite symmetric PSD covariance values and explicit status/stamp/revision. Legacy `PoseReader` is a captured read-only live view intentionally preserving post-await behavior. Planned native grid max256×256 plus metadata/double-buffer bytes must fit configured/compiled limits. | Host typed routing checks same Sample/Estimate and detached ToF snapshot; inert default unsupported/None. `test_firmware_lifecycle_seams.py::test_default_estimation_navigation_hooks_are_inert` and real app adapter tests prove lifecycle reachability and no default allocation/work. Odometry legacy results/errors remain covered. |
| Mapping / mapping | `rrv2.mapping.state.MappingState`: initialize/observe_pose/record_position/receive_frame/carry_from/reset; receive_feature receives immutable Sample and detached Estimate. `rrv2.mapping.live_map` remains the algorithm owner; `MapReader` supplies legacy snapshot/render; `rrv2.mapping.query.create_query_service(lookup,inventory)` supplies the instance-bound typed port through runtime to navigation/API. | Same immutable config as estimator/control; no Session handle. Future query max256×256/65536 numeric cells, tile≤512px/1MiB, frame IDs≤64 bytes; mapper/storage budgets explicit. Legacy mutable map state stays inside owner and legacy rendering remains synchronous. | `test_host_service_extraction.py` preserves partial-error ordering, map-before-arrival/control, carry/reset identity and client read isolation; host policy tests prove typed routing/config/estimate. `test_map_query_port.py` proves typed bounds and two-runtime/reset/config fences. No new map worker, local grid, frame correction, numeric query algorithm or solver is active. |
| Storage / mapping | `rrv2.storage.recorder.Recorder.write/close/aclose`; transport invokes awaited `TransportHooks.closed` after sockets/handlers; runtime closes optional services then awaits recorder. | Current JSONL flush remains synchronous and finite-only. Planned records/checkpoint metadata≤65536, replay≤256 records/1MiB, separate queued/inflight bytes and explicit durable tickets/commit. Only allowlisted decoded records; no sealed frame retention. | `test_host_lifecycle_seams.py::test_factories_reachable_after_listener_reverse_close_before_awaited_recorder`, `test_recorder_aclose_has_no_suspension_and_propagates_legacy_exception`, sync/async closed callback checks; existing exact JSONL/error/count test remains. Default aclose immediately delegates close; T15a supplies future drain. |
| Navigation / navigation | `rrv2.navigation.guidance` legacy algorithms; `rrv2.navigation.service.create_runtime_service(RuntimePorts)` receives typed reservation callbacks; native `include/navigation/service.h` begin/service/dispatchFeature/emitter bound in app. | Frozen narrow ports, no raw motors/writer. Reservation≤16 zones, ASCII IDs≤64; shared8/4096 reply limits. Future path2–64 points, zone3–32 vertices; coordinator≤16 robots and explicit zone budget. | Host factories/start/close and exact-owner request/event routing tests; native dispatch/authentication/default unsupported and app lifecycle tests. Current Waypoint/guide exports preserve identity. No planner/coordinator/tracker behavior or path codec is claimed. |
| Camera / camera | `include/camera/camera_stream.h`, `src/camera/camera_stream.cpp::boot/begin/startServer/service`; app calls owner-local boot. Host `rrv2.camera.service.create_runtime_service(RuntimePorts)` is lifecycle-bound. | Gate boot returns sensor result and retains success-only server startup. Future leases carry ID/generation and caller-configured JPEG/client/deadline/memory bounds; host fanout one capture task/cache plus latest-only subscriber slots. | Real camera SDK-fake success/sensor-fail/server-fail/no-camera tests plus real app fake-boot caller and host replacement factory tests. T19a can change startup entirely in camera ownership; D042 test migration below must accompany that change. |
| Clients/subscriptions / control (camera client / camera) | `rrv2.api.client.ClientAPI/RuntimePorts/ServiceEvent`; runtime `Services` invokes navigation/camera/API factories after listener start and closes reverse-order before recorder. Client commands route to `MissionControl.service_command`. Embedded dashboard/web compatibility stays in named client packages. | Frozen ports and detached/redacted snapshots. Inline topics restricted, ≤8 listeners per optional service, event/command envelope≤65536, idempotent cancellation. Listener may copy/admit bounded work but cannot await/block/reenter. Default factories create no subscriptions/threads/queues/endpoints; unsupported commands do not arm. | `test_host_lifecycle_seams.py` bounds/fault/cancel/partial-start/shutdown tests and actual registry/state/reset events reaching replacement factories. `test_host_service_extraction.py` exercises old CLI, Tk fakes, HTTP loopback, detached maps and launcher cleanup. Persistent API/authenticated grants remain T18a behavior. |

Common native ownership is tested separately in `native_session_policy.cpp`:
all pointees copied before deferral, self-alias rejected atomically, typed arrays
aligned, sensitive arenas erased, no allocation. Tested64-bit object ceilings are
9216 bytes for OwnedDisposition and8704 for OwnedReplies, independent of their
4096 encoded-byte budgets. Header helper stack frames≤512 bytes; actual default
network compilation stack frames≤1536 bytes and no allocator symbol references.
These compiler-specific checks do not claim measured MCU free memory or timing.

## Real gate adapter proof index

| Establishing card | Executed proof and meaningful fake substitution |
|---|---|
| T02h | `test_firmware_lifecycle_seams.py` compiles actual camera code with fake SDK; `test_firmware_adapters.py` compiles actual app/USB with replaced owner hooks, including setup/loop and typed hook bindings. |
| T02i | `test_host_lifecycle_seams.py` replaces config and all three owner factories, opens loopback listener, observes config before initialization, publishes real callback events, checks atomic stopped update/fences and delayed recorder drain. |
| T02j | `test_protocol_feature_values.py` plus `protocol_feature_values.cpp` test shared immutable/bounded values, exact u64/per-ToF identity, full wire size, invalid subtype/reply atomicity, covariance and native allocation traps. |
| T02k | `test_host_policy_binding.py` replaces protocol factory and owners at real transport/runtime entry points. Includes full stopped upgrade, held controller/ACK effects, failure-before-resume, malformed/auth rejection, real fragmented reads and stale asynchronous completions. |
| T02l | `test_native_session_policy.py` compiles real policy/owned containers with sanitizer/allocation/stack proofs; absent/invalid projection and legacy CommandGuard input compatibility are explicit. |
| T02m | `test_native_network_binding.py` compiles actual network source against both default and replacement policy, not a mock executor.18 replacement scenarios plus4 default scenarios cover routing, memory, framing, sequence, drains, deadlines and fencing; app feature wiring is separately exercised. |
| T02g | `test_map_query_port.py` adds52 actual-factory/query value and fencing cases. `test_phase0_boundaries.py` adds33 cases: complete AST/import isolation including lazy/relative imports, clean-process transitive headless imports for12 domains, native reverse includes, all8 source-discovery variants/4 bench exclusions, downstream ownership and cwd-independent legacy CLI help. |

## Downstream path audit

All51 post-gate cards were inspected: every Owns and Reads entry, plus the
extraction row that resolves historical input. Current owned implementation
prefixes match the seven lane allocations. No historical Owns replacement is needed. The missing map-query port received
a narrow T02g allocation on main063142d and is now implemented; future lanes
remain unable to edit API/runtime without explicit authorization. Directory
patterns authorize descendants only; no test grants ownership to a parent package.
Absent future tests/docs/package files are planned outputs, not missing adapters.
Existing compatibility shims, board headers and `src/protocol/usb.cpp` stay
read-only unless a future explicit contracts follow-up grants their exact paths.

The integrator amended13 historical Reads entries across12 inactive cards on
main `952586a` (REQ-T02g-1 below). Baseline findings retain `c40581c`; only current
context paths changed. Owns/dependencies/acceptance were unchanged.

| Card | Historical Reads replaced by current implementation context |
|---|---|
| T06a | `src/main.cpp:1382` → `src/app/runtime.cpp` (legacy log) and `src/network/fleet_network.cpp` (network owner) |
| T11a | `host/fleet_explore.py:298` → `host/rrv2/control/exploration.py` |
| T11b | `src/main.cpp:1428` → `src/app/runtime.cpp` and `src/sensors/service.cpp` |
| T12a | `host/fleet_map.py:29` → `host/rrv2/mapping/live_map.py` |
| T12b | `host/fleet_navigation.py:98` → `host/rrv2/estimation/odometry.py`; `host/fleet_map.py:129` → `host/rrv2/mapping/live_map.py` |
| T14b | `host/fleet_map.py:211` → `host/rrv2/mapping/live_map.py` |
| T15a | `host/fleet_server.py:53` → `host/rrv2/storage/recorder.py` |
| T15b | `host/fleet_map.py:361` → `host/rrv2/mapping/live_map.py` (legacy replay reference) |
| T16a | `host/fleet_navigation.py:147` → `host/rrv2/navigation/guidance.py` |
| T19a | `src/main.cpp:1377` → `src/app/runtime.cpp` and `src/camera/camera_stream.cpp` |
| T19b | `src/camera_stream.cpp:85` → `src/camera/camera_stream.cpp` |
| T20a | `src/camera_stream.cpp:137` → `src/camera/camera_stream.cpp` |

Narrow future directories are intentional: T14b creates `mapping/registration`,
T14c creates `mapping/graph/adapter.py`, T14d fills its graph subtree, T15b creates
`mapping/replay` and owns all storage. None needs to edit legacy `fleet_map.py` to
meet its scoped acceptance. A need to replace a compatibility shim/global caller
would still require a later explicit request. `pyproject.toml` in T14c Reads is
planned T21c packaging context, not an existing dependency declaration; T14c must
request any new dependency before T14d as its card already requires. T09b may
schedule bounded transport-owned consumer callbacks; optional runtime Services
remain an inline adapter, not a network-owned queue implementation.

The per-card inventory below counts every list entry (including repeated shared
read context), with missing paths explicitly classified. Owns entries ending
`/**` are checked as directories; missing owned tests/docs/implementation paths
are planned creation within that card. Read-only missing paths are listed so
future availability is not mistaken for current implementation.

| Card / lane | Owns entries (present / planned) | Reads entries (present / absent) | Absent read paths / interpretation |
|---|---:|---:|---|
| T03b / contracts | 6 / 1 | 8 / 0 | None |
| T04a / contracts | 7 / 1 | 8 / 0 | None |
| T04b / control | 5 / 2 | 8 / 0 | None |
| T05a / control | 5 / 2 | 8 / 0 | None |
| T05b / control | 7 / 1 | 8 / 0 | None |
| T06a / network | 4 / 3 | 9 / 0 | None |
| T06b / network | 4 / 2 | 8 / 0 | None |
| T07a / network | 4 / 2 | 7 / 1 | `docs/network/` (planned output of this card/earlier owner; not current implementation) |
| T07b / network | 4 / 1 | 8 / 0 | None |
| T08a / network | 4 / 2 | 8 / 0 | None |
| T08b / network | 4 / 1 | 8 / 0 | None |
| T09a / network | 4 / 2 | 7 / 0 | None |
| T09b / network | 4 / 1 | 8 / 0 | None |
| T10a / network | 4 / 3 | 9 / 0 | None |
| T11a / control | 5 / 2 | 8 / 0 | None |
| T11b / control | 4 / 2 | 11 / 0 | None |
| T11c / control | 5 / 3 | 8 / 0 | None |
| T12a / mapping | 3 / 1 | 8 / 0 | None |
| T12b / mapping | 4 / 1 | 8 / 0 | None |
| T13a / mapping | 4 / 2 | 10 / 0 | None |
| T13b / mapping | 5 / 1 | 8 / 0 | None |
| T14a / mapping | 3 / 1 | 6 / 1 | `host/tests/mapping/` (planned output of this card/earlier owner; not current implementation) |
| T14b / mapping | 2 / 3 | 7 / 0 | None |
| T14c / mapping | 2 / 3 | 6 / 2 | `host/rrv2/mapping/registration/`, `pyproject.toml` (planned output of this card/earlier owner; not current implementation) |
| T14d / mapping | 2 / 2 | 6 / 2 | `docs/mapping/`, `host/rrv2/mapping/graph/` (planned output of this card/earlier owner; not current implementation) |
| T14e / mapping | 3 / 1 | 6 / 1 | `host/rrv2/mapping/graph/` (planned output of this card/earlier owner; not current implementation) |
| T15a / mapping | 3 / 1 | 8 / 0 | None |
| T15b / mapping | 3 / 2 | 7 / 0 | None |
| T15c / mapping | 4 / 2 | 8 / 0 | None |
| T16a / navigation | 3 / 2 | 8 / 0 | None |
| T16b / navigation | 3 / 1 | 8 / 0 | None |
| T16c / navigation | 5 / 2 | 8 / 0 | None |
| T17a / navigation | 3 / 2 | 7 / 0 | None |
| T17b / navigation | 3 / 1 | 6 / 1 | `docs/navigation/` (planned output of this card/earlier owner; not current implementation) |
| T17c / navigation | 3 / 2 | 7 / 0 | None |
| T18a / control | 4 / 2 | 8 / 0 | None |
| T18b / control | 3 / 2 | 7 / 1 | `docs/control/` (planned output of this card/earlier owner; not current implementation) |
| T18c / control | 4 / 2 | 7 / 0 | None |
| T18d / control | 6 / 2 | 9 / 0 | None |
| T18e / control | 6 / 2 | 9 / 0 | None |
| T19a / camera | 4 / 3 | 9 / 0 | None |
| T19b / camera | 4 / 2 | 7 / 0 | None |
| T20a / camera | 4 / 2 | 8 / 0 | None |
| T20b / camera | 4 / 2 | 7 / 1 | `docs/camera/` (planned output of this card/earlier owner; not current implementation) |
| T20c / camera | 2 / 3 | 7 / 1 | `docs/camera/` (planned output of this card/earlier owner; not current implementation) |
| T21b / contracts | 11 / 0 | 8 / 0 | None |
| T21c / contracts | 9 / 4 | 10 / 0 | None |
| T21d / contracts | 9 / 0 | 9 / 0 | None |
| T21e / validation | 3 / 3 | 9 / 0 | None |
| T21f / validation | 3 / 3 | 8 / 0 | None |
| T21g / validation | 2 / 3 | 6 / 4 | `docs/network/`, `docs/camera/`, `docs/control/`, `docs/navigation/` (planned output of this card/earlier owner; not current implementation) |

## Resolved gate requests and exact final query route

REQ-T02g-1 resolved13 historical Reads references on main
`952586ac02e9299d03186b022ca666ae8f8f0beb` as enumerated above.

REQ-T02g-2 scope/acceptance resolved on main
`063142dd73babaa07fcd0cd63646083504c78bf2` (D087). The current implementation adds
immutable bounded records/MapQueryPort in protocol/map_query.py, an unsupported
mapping/query.py owner-local factory and runtime/map_queries.py guard. The
factory runs once per FleetServer after listener startup, before the existing
navigation/camera/API factories, which all receive that instance's port.
`MapInput(identity:LegacyIdentity,generation:object,connected:bool,state:MappingState)` carries
only mapping-owned state and immutable local identity/fence; no Session/socket.
The lookup selects the current retained mapping state for that server, so two
servers with the same robot ID never share data/factories. Its generation token
is retained, not an integer object ID subject to reuse or an invented wire epoch.

The frozen port exposes readiness(robot_key), occupancy(robot_key,Query), and
tile(robot_key,TileRequest), all synchronous and typed Result operations. Exact
records/signatures/bounds/errors are frozen in mapping.md and gate-adapters.md.
Runtime checks canonical key/request before invoking the owner and validates
immutable bounded results and exact echoed request afterward. It fences current
identity/token/MappingState/map/config snapshot around each callback. A new
immutable config object invalidates a result even if equal in value/revision;
actual in-place numeric map revision consistency remains the mapper's responsibility.
Control-mediated reset rotates the token before legacy effects, including failed
or None→None resets. Removed/replaced/reset inputs or a connectivity transition return STALE;
initial absence returns NOT_READY; closed runtime returns CLOSED. Missing map
cannot produce successful occupancy/tile or ready=True. Reentrancy returns BUSY,
malformed/failing/awaitable callbacks FAILED, and owner error detail is stripped.
The mapping factory additionally receives inventory()->Result[tuple[str,...]]
for up to16 sorted retained keys, including offline maps; overflow is FULL and
closure CLOSED. MapInput.connected is immutable and transitions are fenced.
Mapping retains offline readiness policy and can enumerate this instance's
current sources for future fusion. Multi-source revision/generation consistency
remains the mapping owner's obligation, using each current lookup; no global
registry or hidden mutable Session is required. No grid data, query algorithm,
rendering, task, queue or capability is activated.

Original four-positional RuntimePorts construction remains valid with fifth-field
map_query=None; real factories always receive the port. MapReader and all legacy
snapshot/CLI payloads stay unchanged. The existing lifecycle fake's exact
RuntimePorts-field assertion was extended to include map_query and its exact
MapQueryPort type. Every ordering/lifecycle/legacy behavior assertion is retained.
An initial focused run reported6 failures from the outdated four-field assertion;
its delayed-recorder fake required interruption while cleanup awaited release.
After this explicit schema adaptation, the focused query/lifecycle run passed73
cases and the complete suite passed552. No failed check was labelled a pass.

REQ-T02g-3 resolved on main063142d (D088), exact signature clarified on
`9bd4118d9be289e973da1a1ca5566198c83a898b`. T13a now depends on T11b, whose explicit
acceptance publishes `sensors::snapshot(SensorSnapshot&)->bool` with caller-owned
bounded backing/capacity, coherent stamps/config and atomic failure. Its native
consumer tests must cover stale/wrap/multiple readers and single I2C ownership.
This is an owner-first dependency, not implemented acquisition behavior at gate.
The DAG remains acyclic: T11b precedes T11c, which also waits for T13a. Updated
control/mapping and control/navigation potentially concurrent pair counts are64
and37 respectively, with zero shared paths in all21 lane pairs.

## Required future characterization migrations (D042)

These tests stay enabled and passing at the gate. The behavior-card author must
request a contracts-owned migration before its deliberate policy change; lane
ownership never permits deleting or weakening the shared tests. Keep explicit
legacy/new modes or equivalent compatibility coverage and add new-policy tests.
This table is a concrete migration watchlist, not authorization or a claim that
every listed assertion must change.

| Behavior card / trigger | Existing exact foundation proof | Expected transition / retained obligation |
|---|---|---|
| T19a independent/recoverable camera startup | `test_firmware_lifecycle_seams.py::test_real_camera_boot_preserves_detection_sleep_and_server_gating` (`sensor-fail`, `server-fail`, `success`, both camera variants) | Real-camera `sensor-fail` currently asserts only mutex/init/deinit, no HTTP. New explicit recovery policy must start control HTTP despite detection failure, with health/retry tests. Disabled-camera behavior and buffer ownership remain separate. |
| T19a app binding | `test_firmware_adapters.py::test_setup_and_camera_failure_order` | This test substitutes a fake `camera::boot`; it proves call placement, boolean logging and unchanged app order, not real camera gating. It should remain valid if boot keeps its return contract. Do not loosen it merely because the real camera implementation starts HTTP independently. |
| T19b/T20a lease/power/delivery changes | `test_firmware_lifecycle_seams.py` success sleep-before-server and server-failure sequences | Explicit old/new lifecycle expectations and real lease/drain/recovery tests; preserve app boot/service binding and USB compatibility. No thermal claim from fakes. |
| T05a/T11c authority/reset policy | `test_motor_extraction.py::test_motor_characterization` (`mode_transitions`, `fault`, `leases`); `motor_harness.cpp`; `test_host_control_extraction.py::test_reset_during_motion_preserves_goal_explorer_sensor_and_commands`, `test_configuration_ack_automatically_resumes_exploration`, `test_halt_stop_then_sensor_off_and_fault_resume_config` | Single-wheel speed-mode retention, reset during motion and automatic ACK/reconnect resume are legacy expectations. New authority/reset barrier must pause/invalidate and require explicit fresh authorization, while byte/guard compatibility and motor watchdog remain covered. |
| T05b/T11b acquisition independence | `test_sensor_extraction.py::test_sensor_service` (`demand`, `power`, `busy_power`, `wake_failure`, `acquisition`, `recovery`, `upload_timeout`); `test_host_control_extraction.py::test_halt_stop_then_sensor_off_and_fault_resume_config`, `test_sensor_state_is_rechecked_after_stop_await` | Replace stream/motion-coupled power/read semantics only under explicit independent demand/scheduler policy; retain legacy mode and exact sample envelope/topology tests. New acquisition timestamp/snapshot tests are required. |
| T07a/T07b/T08a/T08b deadlines/replacement | `test_host_transport_extraction.py::test_registry_duplicate_capacity_and_bounded_disconnected_history`, `test_loopback_registration_auth_duplicate_and_teardown`, `test_application_reconnect_carryover_boundaries`, `test_command_backlog_sequence_wrap_and_write_timeout`; `test_host_control_extraction.py::test_controller_legacy_period_freshness_and_ack_deadlines`; `test_native_network_binding.py` `deadlines`, `legacy`, `errors` | Legacy duplicate rejection, four-robot default, timeout values and reconnect carryover remain explicit legacy expectations. New transport tolerance must not extend motion freshness, stale generations must be fenced; native legacy2s vs explicit policy deadline distinction stays tested. |
| T09a/T09b queues/admission | Same transport backlog/capacity tests; native `preexisting`, `upgrade`, `bounds`, `overflow` scenarios | New STOP priority/configured4/8/16 admission and bounded consumer delivery need new-policy cases; never drop partial frame barriers, full-byte accounting, single sequence or stale completion checks. |
| T12a/T12b geometry/time | `test_host_control_extraction.py::test_group_explore_reuses_first_profile_config`, `test_waypoint_keeps_original_live_pose_across_sensor_drain`, `test_odometry_errors_do_not_advance_anchor_or_pose`; `test_host_service_extraction.py::test_state_ingestion_map_before_arrival_path_and_control`, `test_map_frame_failure_preserves_legacy_partial_update_order` | New calibrated/revisioned sampling and gap policy need explicit legacy/typed modes. Immutable config identity, captured-live-pose legacy compatibility and same-Sample/Estimate typed routing must not silently disappear. |
| T15a/T15b/T15c storage/map query | `test_host_service_extraction.py::test_recorder_flush_format_finite_values_and_error_count`, mapping carry/reset/partial-failure/read tests; `test_host_lifecycle_seams.py::test_recorder_aclose_has_no_suspension_and_propagates_legacy_exception` | Async store admission/durable flush and revisioned queries replace synchronous assumptions in explicit new mode; awaitable recorder closure, ordering, loss/error reporting and legacy JSONL compatibility remain required. T02g supplies the inert query binding; T15c supplies its later query behavior. |
| T18a/T18c persistent clients | `test_host_service_extraction.py::test_web_routes_bytes_schemas_commands_and_offline_profiles`, `test_web_http_loopback_and_conflict_response`, `test_dashboard_worker_uses_client_adapter_and_latest_snapshot`, `test_launcher_defaults_and_headless_gui_dispatch` | External authenticated service and standalone clients intentionally change embedded lifecycle/auth behavior. Freeze new API tests and retain compatibility entry points or explicitly approved adapter migration. Narrow clients must never regain Session/socket handles. |
| T21b negotiated compatibility | `test_host_policy_binding.py`, `test_native_session_policy.py`, `test_native_network_binding.py` default/unsupported cases | Implement negotiated policy with explicit opt-in and legacy default modes; preserve actual-caller auth-before-effects, owned lifetime, drain barriers, selected framing and session fences. Fake policy tests prove executors, not negotiation algorithm completion. |

## Final author validation

Environment created in this worktree only:
`/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv` then
`/Users/gbernal/.local/bin/uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`.
Python3.12.13. Private `include/robot_local.h` absence was checked with `test ! -e`;
no private header contents or fleet-local file were read/copied.

- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **552 passed,16 warnings**,91.59s. This includes all original66 cases and85 new T02g cases; no skip or removed assertion.
- Focused architecture run with the same flags and `host/tests/foundation/test_phase0_boundaries.py`: **33 passed**,1.50s.
- All twelve builds passed using exactly the non-operational AGENTS credentials, no upload target. Command: `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`. Matrix total14.983s; every environment reports SUCCESS.
- Build environment: `RRV2_OTA_PASSWORD=rrv2-build-check-only`; `PLATFORMIO_BUILD_FLAGS='-DRRV2_WIFI_SSID=\"rrv2-build-check\" -DRRV2_FLEET_TOKEN=\"00000000000000000000000000000000\" -DRRV2_OTA_PASSWORD=\"rrv2-build-check-only\"'`.
- Final logs are transient `/tmp/rrv2-t02g-final-pytest.log` and `/tmp/rrv2-t02g-final-firmware.log`; authoritative results are recorded here and in the owned card. No generated binary, environment or physical measurement is a task artifact.

Coordination validator passed67 cards, DAG/metadata/acceptance and all21 zero-overlap
lane pairs before branch status changed to review. Coordination unittest suite
passed23 tests. Ownership and diff checks pass; exact commit/dirty state is in
the card handoff. All requests are resolved. Author acceptance is complete and
submitted for independent integrator review/rebase/regression/merge; only the
integrator may mark the gate done and release the lanes.

## Integrator acceptance

Accepted source2a25354493fcf654b68d4799d79881fc37263b64 after explicit author quiescence and rebase onto main05645d338bebd28781e2157035c75470dd14a10b. Independent regression552 passed/16 warnings; all12 builds, ownership and synchronized plan validation passed. Evidence: docs/plan/integration/T02g.json. The gate is now merged/done; post-gate ownership transfers to the lanes. User-directed helper persistence precedes parallel worker launch. Physical validation remains pending.
