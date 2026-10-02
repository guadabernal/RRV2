# Phase 0 interface handoff checklist

This is planning input to T03a, T21a, and T02g, not an implemented API/schema. It supplies the cross-lane obligations that must be settled before parallel work. The integrator owns this checklist; the foundation/contract cards own the eventual contracts. No lane may invent an incompatible private substitute for a missing shared interface.

## Contracts to freeze before T02g

| Contract document (future path) | Required decisions | Consumers |
|---|---|---|
| `contracts/interfaces/config.md` | Versioned hardware/robot/experiment/resolved models; merge/array semantics; units; calibration scope; immutable hashes; stopped-only activation; persistence ACK and rollback. Include fleet capacity, network policy, stream rates, footprint, sensor transforms, camera limits, and capability constraints. | All lanes |
| `contracts/interfaces/transport.md` | Authenticated logical robot identity versus boot/session identity; negotiated v1/v2 behavior; immutable received messages; independent per-robot writers; consumer subscription and drop policies; replacement fencing. | Network, control, validation |
| `contracts/interfaces/diagnostics.md` | Typed reason/category/SDK code, boot/session correlation, monotonic/wall time, last-good RSSI, queue/heap/camera/worker metrics, local event ring replay, redaction. | All lanes |
| `contracts/interfaces/control.md` | Modes, owner token/epoch/lease, STOP priority, safety veto, config arming, local versus remote renewal, mission pause/resume, independent acquisition demand, control-mediated reset. | Control, network, navigation, clients |
| `contracts/interfaces/sensors.md` | Single bus owner, immutable sample snapshots, acquisition/configuration timing, sensor health, power-demand inputs, bounded buffers, safe config/recovery commands. | Control, estimation, network |
| `contracts/interfaces/estimation.md` | Acquisition/serialization/arrival time domains, boot-aware wrap handling, odometry gap/uncertainty, transform convention, bounded rolling grid snapshots, buffered observation identities/loss. | Mapping, control, navigation |
| `contracts/interfaces/mapping.md` | World/map/odom/base/sensor frame IDs, immutable submap identity and provenance, transform revisions, registration confidence, revision-consistent occupancy and display tiles, readiness/query interface. | Mapping, navigation, clients |
| `contracts/interfaces/storage.md` | Bounded writer submissions and loss reports; SQLite metadata/chunk indexing; atomic checkpoint/transform revisions; replay/reset/config epochs; worker-failure reporting. | Mapping, network, validation |
| `contracts/interfaces/navigation.md` | Goal/critical-zone identity, localization/route readiness, bounded path segment validity, desired velocity through arbiter, reservation grants/expiry, robot-intent and dynamic occupancy snapshots. | Navigation, control, mapping |
| `contracts/interfaces/camera.md` | Lifecycle and health, start control service independent of sensor detection, borrowed/copied buffer ownership, bounded JPEG metadata, capture request deadlines, registry address updates, fanout subscriptions. | Camera, network, clients |
| `contracts/interfaces/clients.md` | Persistent service API, discovery and telemetry subscriptions, motion/config grants, loopback/authentication policy, client disconnect/focus-loss effects, numeric-map versus image access. | Control, camera, mapping, validation |

Protocol definitions in `contracts/protocol/**`, `include/protocol/**`, and `host/rrv2/protocol/**` must identify which of these concepts are wire messages and which are only in-process interfaces. Keep generated artifacts and golden vectors owned by contracts. A specification must not accidentally turn an in-process event bus into an unbounded queue.

## Composition and package handoff

T02g leaves compatible, importable entry points at stable module paths and documents their factories/callbacks in SOURCE-MAP.md. Feature lanes may replace implementation behind those interfaces without touching global composition. Establish parent package files and build source discovery before the gate. Domain modules must not import GUI implementations or reach into another lane's private state.

The extraction adapters initially call existing behavior. A camera-service callback can be separated from sensor initialization without changing when the legacy caller invokes it; T19a later activates independent startup through the frozen interface. Similar staged adapters are needed for sensor demand, map reset, background mapping/recording, and protocol negotiation. If behavior-preserving extraction cannot supply a required hook, record a concrete request and resolve it serially before the gate.

Ownership placement after extraction:

| Former responsibility | Destination/owner |
|---|---|
| `Profile` / configuration validation | `host/rrv2/config/**` / contracts |
| `Session` transport identity, sockets, link metrics | `host/rrv2/registry/**`, `transport/**` / network |
| Goal/explorer/authority/sensor-demand state | `host/rrv2/control/**`, `src/control/**` / control |
| Sensor drivers, I2C ownership and sample acquisition | `src/sensors/**`, `include/sensors/**` / control |
| Odometry/time/frame and robot-local map state | `host/rrv2/estimation/**`, `src/estimation/**` / mapping |
| LiveMap, submaps, fusion and rendering | `host/rrv2/mapping/**` / mapping |
| Recorder, durable chunks and checkpoints | `host/rrv2/storage/**` / mapping |
| Waypoint/path planning and coordinator | `host/rrv2/navigation/**`, `src/navigation/**` / navigation |
| Tk/web/teleop service clients | named client subdirectories / control |
| Camera-only host worker/viewer | `host/rrv2/camera/**`, `clients/camera/**` / camera |
| Simulator and end-to-end fault injection | `host/rrv2/simulation/**`, `host/tests/system/**` / validation |
| Legacy launch/import shims and global wiring | contracts follow-up when not already explicitly granted |

Do not retain a mutable Session object that lets every domain mutate every other domain's data. Use explicit handles/snapshots while preserving baseline behavior during extraction.

## Required edge cases and decisions

- A valid IMU packet means the link is active; it does not make encoder state or obstacle sensing fresh.
- Transport may wait 5–10 seconds while remote motion authority still expires around 300 ms. These are distinct settings and tests.
- A replacement connection must authenticate before displacing an old session; old cleanup cannot alter current registry state. Shared fleet credentials alone are not strong per-device identity, so the contract must document the trust model and any provisioning needed to strengthen it.
- A map reset is routed through control and estimation; it cannot silently move the frame under an active goal.
- Mapping and control consume the same sensor transforms and calibration revision. No fallback to robot 1's mounting angles for robot 4.
- A stopped robot may continue acquisition/recording; demand is not inferred solely from a connected host or a motion flag.
- Dropping queued telemetry is permitted only before the record is partially transmitted. Acquisition IDs expose loss separately from transport sequence.
- Firmware flash/PSRAM variants get explicit memory budgets; absence of PSRAM must not silently permit large grids or camera copies.
- Fleet capacity remains a configured/admission-controlled limit. T09b makes the registry limit configurable for later 8/16-robot simulation, while preserving the legacy default of four. T18c makes client layout dynamic; scale claims wait for T21f.
- Pose-graph backend selection remains T14c. New third-party dependencies or interface changes need an approved contracts follow-up before T14d.
- Foundation characterizations deliberately pin existing behavior (for example single-wheel speed-mode retention and sensor power demand). After T02g their single owner is contracts, initially T21d. A feature card that intentionally changes those semantics requests a capability-aware test migration; it must not edit shared foundation tests or silently remove baseline assertions. The gate must verify those tests exercise stable interfaces and identify expected policy migrations.

## T09b caller-boundary amendment

T21d M14 temporarily owns only the exact mapping state/live_map admission/application split and focused deferred-map test required by REQ-T09b-2, after explicit T12a prerequisite. T12b and successors already follow T21d; active T13a native kernel is quiescent and disjoint. Runtime retains critical observation/authority admission inline; deferred work owns original immutable data/pose/context. No whole-ToF safety deferral, arbitrary thread offload or claim of disk isolation from queues. Exact command_op compatibility signatures in transport are serialized while T09b is quiescent.

## Serialized M16 publication query exception

Existing T21d M16 owns only include/control/service.h and src/control/service.cpp for REQ-T13a-3 bounded committed-configuration query/publication, plus its exact docs/fixture/provider test paths. T11bM1 isaccepted/control lane free, and no other control work launches until M16accepted. T13a requester isquiescent. This does not authorize general control/motor/parser changes or future concurrent edits; normal control ownership resumes after supplementalacceptance.

M16 exact additional native sensor exception: src/sensors/service.cpp TryGuard/four private lock definitions only, to eliminate verified target subwordCAS retries on the snapshot path; newproviderfile owns tests. No sensor driver/scheduling/publicAPI change, and normal sensorownership resumesafteracceptance.

## Supplemental M17 radio provider ownership

Existing T21d exclusively owns the eleven exact REQ-T10a-1 paths listed in its M17 section, including temporary control/configuration.h and config_validation.cpp only for detached validated radio projection. Control lane remains free/reserved until provider integration. T13a owns estimation only and may continue. T10a owns five exact existing network test builders solely to emit the accepted shared esp_wifi.h fixture after provider acceptance; no contracts edit of those builders. All original dependency ancestry and zero-overlap checks remain intact.

### M17 / T13b concurrent scope verification

T13b may start after accepted T13a to complete Q015 network processing isolation. Effective M17 scope is only its eleven enumerated provider paths (protocol/features, control configuration/validation/service, three interface docs, one new contracts test, three shared/control fixture files) plus its own notes. It excludes all historical mapping grants. T13b edits only its mapping/estimation paths, own submap test/card/inbox. Their effective path intersection is empty. Serialized direct startup is authorized because the generic launcher conservatively compares cumulative historical T21d Owns; no other task or main merge authority is granted. T10a remains blocked/quiescent for native consumption; T11c stays reserved until M17 control changes land.

M17 exact measured-budget amendment: native_session_policy.cpp only adjusts its detached ProtocolContext bound160→168. Actual natural alignment and reference construction retain512-byte callback limit (measured480); no other assertion change. Effective twelve provider paths remain disjoint from T13b.

## M18 local safety composition reservation

Exact ten app/USB/network/docs/provider-test paths in T21d M18 are reserved to contracts. T10a author is quiescent and retains network lane; no native radio source editing until M18 lands. T11c has not started and awaits actual caller/retirement provider; actual safety behavior remains control-owned. Added accepted T07a prerequisite serializes historical network ownership, with all later network tasks already descending T21d. T13b is request-only blocked and disjoint; its replay carrier/projection are not M18 scope.

## M19 client read provider concurrency

Existing T21d M19 has exactly api/client.py, runtime/server.py+services.py, transport/diagnostics.py, three interface documents and one new contracts test plus own notes. T10a has only native network/radio tooling and its specified network tests; T11c has control/sensor and its own tests/docs. Both effective intersections are empty. No historical T21d native/control/mapping grants apply. T18a is unstarted and waits its actual provider; host transport diagnostic inventory is serialized after accepted T09b. T13b remains request-only blocked. Root may reattach the fully merged contracts branch under the supplemental procedure.

## M20 exact fixture reservation

Only the eight test files enumerated in T21d M20 plus its card/inbox are active. Three added exact control fixture paths serialize after T04b and before T11c through existing ancestry; T11c remains quiescent. T10a native network/tooling/network tests and T13b request-only paths have zero effective intersection. No production or historical grant applies. Same-file configuration app-caller scope includes strict source selection, USB binding fake and reusable public snapshot helper; provider never imports unmerged consumer code.
