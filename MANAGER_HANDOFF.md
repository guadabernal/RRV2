# RRV2 manager handoff for project completion

Prepared for the next pstack manager run on 2026-10-19. Working repository:
`/Users/gbernal/dev/RRV2`. Baseline: branch `cleanup/handoff`, commit
`76e258ea924bba99e2442fd234d61ea555bbca1c`.

RRV2 has modular firmware, a persistent fleet service, configured local safety,
camera recovery, and independent manual teleop. The remaining project is to connect
authentic observations to bounded mapping and durable replay, complete shared maps,
planning and coordination, migrate the remaining clients, and qualify the integrated
system. Interfaces and readiness checks exist in several of these areas; they do
not establish that the corresponding implementation works.

The user has requested a completion run and expects the manager to plan and spawn
workers. The previous stop after teleop explains the unfinished work; it is not a
reason to stop the new implementation run there. Complete software work autonomously
within the repository instructions. Keep physical qualification distinct and collect
operator-dependent needs together. This handoff does not authorize flashing, motion,
publishing, or modifying private configuration.

## Start here

1. Read [AGENTS.md](AGENTS.md), [README.md](README.md),
   [HANDOFF.md](HANDOFF.md), and this handoff. Check the actual branch, working tree,
   worktrees, and current HEAD before editing. The baseline tree was clean before
   this new handoff was added; this file is initially uncommitted.
2. Read the pstack entry supplied by the run. Fleet's installed copy was verified
   at `/Users/gbernal/dev/fleet/.local/pstack/plugins/pstack`, version `0.9.93`,
   repository revision `3cff27a2dda8ab0390e3db55f4190539c5b86759`.
   The entry is `skills/poteto-mode/SKILL.md`; Codex also needs
   `skills/poteto-mode/references/codex-tools.md`. Recheck availability at launch.
3. Establish the Python 3.12 environment and non-hardware verification tools before
   dispatch. The existing `host/.venv` is Python **3.9.6**, which is unsuitable.
   `/tmp/rrv2-cleanup-venv` currently has Python 3.12.13, but is temporary. Use an
   appropriate isolated environment with `pyproject.toml` and `uv.lock`; preserve
   the user's existing environment. Fleet's headless pstack context prohibits
   dependency installation and interactive setup during the run, so provision
   missing dependencies beforehand or report that specific blocker.
4. Freeze the first shared contracts and assign bounded implementation slices from
   the dependency order below. Writing workers and independent reviewers use
   isolated worktrees/copies; only the designated author integrates. Give every
   worker the applicable instructions and access to this handoff, including when
   it is not yet present in their Git base.
5. Begin with native sample provenance, runtime isolation/replay contracts, and
   API publication. Configuration tooling can proceed on disjoint paths. Advance
   consumers against integrated contracts and test the real composition boundaries.

The previous restructuring expanded to 67 cards and a long orchestration run before
the user stopped at teleop: 48 cards delivered, 19 deferred. The later cleanup
deliberately removed migration scaffolding and repetitive meta-tests. Recover old
requirements from Git, but keep this run focused on implementation and useful
evidence. Do not restore the old ownership scripts, per-card paperwork, or repeated
full-suite gates merely because archived cards mention them.

## Repository and evidence baseline

| Item | Verified state or use |
| --- | --- |
| Active repository | `/Users/gbernal/dev/RRV2`, `cleanup/handoff`, `76e258e`; no configured Git remote. Do not assume anything is pushed or backed up remotely. |
| Last cleanup | `76e258e` simplified maintenance docs and removed migration infrastructure. `9df4fa3` retains the historical roadmap, decisions, questions, and task cards. |
| Performance work | `e975e3a` contains the firmware correction; later acceptance includes `f459463`. It is already in the current baseline. |
| Retained T13b worktree | `/Users/gbernal/dev/RRV2-T13b`, branch `task/T13b`, clean at `591906e3678c9abbdfbc1ceb4b6673a916946d3f`. Request-only checkpoint: no submap/replay implementation. Read its requests; do not merge its old tree or restore deleted infrastructure wholesale. |
| Stable reference | `/Users/gbernal/dev/RRV2-stable`, independent clean repository, branch `stable`, `c40581c60974a68721cb792c83fde3664613947e`. Pre-restructuring comparison only; leave it intact. |
| Source priority | Current code and Git establish software capability. Dated tool output establishes a particular bench observation. Memory and old summaries can be stale. |

The October 5 maintenance docs describe the software cleanup accurately but predate
some bench evidence. Robot 1 subsequently ran the performance build; robot 4 ran an
earlier restructured build. This does not fill the v2, calibration, or qualification
gaps listed below. No robot was contacted or operated while preparing this handoff.

## Delivered software and where it lives

| Area | Current behavior | Main locations |
| --- | --- | --- |
| Composition | Separated firmware and host owners with typed interfaces and lifecycle bindings | `src/main.cpp`, `src/app/runtime.cpp`, `host/rrv2/runtime/server.py` |
| Configuration | Versioned hardware → robot → experiment resolution, canonical bytes/hash, stopped durable activation with NVS recovery | `contracts/config/`, `host/rrv2/config/`, `src/control/`, `contracts/protocol/config-transaction.md` |
| Recovery and transport | Independent Wi-Fi/TCP recovery, bounded jitter, reserved control capacity, immutable active frames, explicit delivery loss | `src/network/`, `include/network/`, `host/rrv2/transport/`, `host/rrv2/registry/` |
| Acquisition and local safety | Persistent acquisition task, configured local grid, obstacle/cliff/stall checks, exclusive authority and explicit local exploration | `src/sensors/`, `src/estimation/`, `src/control/`, `docs/control/local-safety.md` |
| Host estimation and mapping | Existing live mapping and bounded scan corrections; typed observations reach domains when supplied | `host/rrv2/estimation/`, `host/rrv2/mapping/`; heavy work still needs isolation |
| Camera | Recoverable capture lifecycle, owned frames, independent JPEG requests, bounded latest-frame host fanout and viewer | `src/camera/`, `host/rrv2/camera/`, `host/rrv2/clients/camera/` |
| Persistent API and teleop | Authenticated loopback API, discovery/configuration/diagnostics, grants, independent Tk arrow-key client | `host/rrv2/api/`, `host/rrv2/clients/teleop/` |
| Navigation foundation | Validated persisted goals/zones and conservative readiness checks; `plan()` is `UNSUPPORTED`, default service inert | `host/rrv2/navigation/`, `host/rrv2/protocol/map_query.py`, `docs/navigation/goal-readiness.md` |
| Recording | Legacy JSONL writer serializes and flushes synchronously for each event | `host/rrv2/storage/recorder.py`; durable worker/checkpoints remain to implement |

Legacy `host/fleet_*.py` modules are compatibility entry points/imports. Preserve
their supported launch behavior while moving clients to the persistent service.
`host/runner.py`, `host/postprocess/`, and direct USB study tools are a separate
serial acquisition path; do not migrate them merely because they are old.

The performance correction samples diagnostic heap/RSSI at 1 Hz while keeping
critical ingress/safety checks frequent, preserves normal IMU batches over the
25 ms flush interval, distinguishes coalescing/capacity/invalid-metadata losses,
and saves 19,744 bytes of static RAM on WT901 builds (19,736 on other production
variants). Preserve these gains when adding metadata, queues, and workers.

## Contracts and safety invariants

- **Compatibility:** firmware defaults to `RRV2_PROTOCOL_MODE=0` (v1); `1` prefers
  v2 and `2` requires it. Host modes are `legacy`, `prefer-v2`, and `require-v2`.
  The ordinary build matrix does not opt into v2. The headers are 26 bytes for v1
  and 34 for v2. Negotiate capabilities conservatively and preserve old peers;
  an old chat's blanket claim that old/new software cannot interoperate is stale.
- **Identity and time:** keep robot, boot, connection session, runtime generation,
  authority epoch, configuration revision/hash, acquisition stream, and reset/odom
  epoch distinct. Preserve original acquisition and receipt times. Old observations
  cannot become fresh by receiving a new session or serialization timestamp.
- **Authority:** authenticated STOP remains available without a motion grant.
  Reconnect, configuration activation, client reconnect, and regained focus never
  start or resume motion. Only previously explicitly started `local_safe` operation
  may continue an ordinary link outage. Operator, protocol-fault, and OTA stops
  remain unconditional.
- **Safety:** native safety is authoritative. Remote leases cap at 350 ms; local
  checked sweep horizons can be 100 ms or less even when a client requests 300 ms.
  Front-only sensing may reject reverse/pivot. Do not bypass unknown space,
  missing calibration, or sensor coverage to make tests or a demo move.
- **Clients:** key release, focus loss, robot/speed changes, failed or stale replies,
  and close disarm teleop. Explicit takeover is required. Acquisition demand is
  separate from motion; one client leaving cannot stop other consumers' sensing.
- **Configuration:** exact canonical bytes and SHA-256 identify the candidate.
  Disk validation, admission, ACK, or socket completion is not activation. Require
  durable device RESULT, matching authenticated STATE, and successful host active
  publication. Activation itself never starts motion. Examples are synthetic and
  unvalidated; changing an evidence label does not supply calibration.
- **Resources:** preserve bounded queues, reserved control bytes, immutable active
  frames, explicit gaps/loss, and bounded cancellation/shutdown. Optional mapping,
  storage, render, or subscriber work cannot stall control or other robots.
- **Frames:** use `world → map/<robot> → odom/<robot>/<epoch> → base → sensor`.
  Unknown alignment is absent, not identity. Keep continuous odometry separate
  from map correction. Preserve provenance and idempotence through fusion/replay.
- **Sensor models:** use calibrated transforms and fixed A/B/C identifiers rather
  than assumed left/center/right roles. Existing ToF weighting uses status 5 at
  weight 1 and status 9 at weight 0.5. Do not transplant old capture rotations or
  floor assumptions without matching the actual mount and model.
- **Architecture:** TCP remains the initial transport. Consider UDP only with
  measured justification. The coordinator starts centralized behind a replaceable
  interface; completing this project does not require distributed consensus.

Reference [architecture](docs/architecture.md), [fleet v2](contracts/protocol/fleet-v2.md),
[shared values](contracts/interfaces/types.md), and
[persistent API](docs/control/persistent-client-api.md) before changing contracts.

## Prerequisites that must be made concrete

These are cross-cutting implementation needs, not a second competing backlog.
The manager should fold them into small owned slices supporting the 19 deferred
tasks. Historical question IDs below are lookup keys in the archived questions.

### Authentic native observations

`sensors::sampleStamp()` in `src/sensors/service.cpp` currently returns `false`.
Local acquisition already records IDs, device acquisition time, generation, and
health, but the delayed fleet delivery path lacks captured binding/revision/reset
evidence. `src/app/runtime.cpp` binds this provider into networking; v2 measurement
emission rejects the missing metadata. This specifically blocks authentic typed
ToF/IMU emission through that path, not every v2 feature.

Capture the necessary provenance at the correct acquisition boundary and retain it
through queuing. Define honest behavior for disconnected/unconfigured acquisition.
Prove ToF and IMU delivery through the actual application/network binding, including
delay across reconnect, reset, configuration activation, wrapping legacy sequence,
and repeated wire IDs under a new runtime generation. Do not stamp an old buffer
using whichever session happens to exist when it is sent. Keep legacy operation
working and distinguish invalid metadata from capacity pressure.

### Host publication and client service ports

Q020 is separate from the native fix. The public API currently publishes only
`health`, `config`, and `registry`; typed STATE/IMU/ToF reach internal domains when
supplied but do not reach public subscribers. Reset, navigation, and map queries
return `UNSUPPORTED`; camera uses its separate viewer.

Define bounded immutable publication with original identities/times and explicit
loss, then connect it through runtime and API. Implement the additional map,
navigation, and reset ports as their real domain owners become available. A reset
must establish its domain barrier rather than merely acknowledge a request.
Test slow clients, reconnect/replacement, subscription cleanup, control priority,
and simultaneous consumers against the actual service. Web clients must preserve
uint64 identities losslessly; ordinary JavaScript `Number` conversion is inadequate.

### Mapping isolation and historical replay

Q015 and T13b requests are still unresolved. Cooperative deferred callbacks do not
isolate synchronous CPU work; recording also flushes inline. Supply bounded mapping
admission and actual CPU isolation, plus explicit lifecycle binding, retirement,
and bounded shutdown. Carry immutable payloads across the worker boundary. Preserve
immediate STATE/control observations and captured original source scope. Test a
real CPU stall while ACK/control and another robot continue, not just an async fake
that yields. Never call a failed or cancelled worker joined until it has settled.

T13b also requires actual over-wire outage replay. The earlier integrator accepted
the need for a distinct bounded carrier; the proposed **kind 13 / feature bit 10**
contract is not implemented/frozen in the current tree. Existing feature bit 5
alone does not prove carrier support, and LOG cannot carry a full ToF observation.
Read `REQ-T13b-1` and `REQ-T13b-2` in the archived T13b card before choosing the final
contract. Important constraints from that preflight:

- Project validated `policy.memory.observation_buffer_bytes` into native local
  configuration; absent budget defaults to zero. Keep full revision/equality and
  rollback behavior meaningful.
- Authenticate the current outer delivery identity while retaining original inner
  robot/boot/config/reset/time/observation identity. Replay is mapping/history-only;
  it cannot refresh control, live estimation, or the latest safety observation.
- Legacy records need explicit unknown provenance and a nonreused host source
  scope. Do not invent boot zero or a current typed Stamp for them.
- The existing TX queue has 8,192 bytes with 4,130 reserved for control, leaving
  4,062 non-control wire bytes. A 34-byte v2 header leaves a **4,028-byte maximum
  replay payload**, including metadata. Full ToF is 3,190 bytes. Test 4,028 accepted
  and 4,029 rejected; do not assume an arbitrary 4,096-byte payload fits.
- Replay cannot consume control reserve or evict fresh observations. Fresh/control
  admission may need transactional eviction of complete pending replay frames;
  active selected/partial frames remain immutable. Keep diagnostic replay cursors
  separate. A copied Submit means admission, not delivery or permission to erase
  the only retained source record. Specify delivery/dedup/retention semantics.
- Update both language codecs, feature dependencies/negotiation, application
  advertisement, bounded backing ownership, and real runtime routing together.
  Avoid adding a large payload to every union/stack frame. Preserve measured size
  assertions and remeasure target memory/stack costs rather than relaxing limits.

### Provisioning and timing evidence

Q019: implement usable candidate generation/validation and complete compiled-manifest
export around the existing public loader and transaction API. The manifest must
describe the actual build, board, pins, drivers, layout, flash, and PSRAM. Retain
versioned source bytes and exact hashes; native canonical storage currently caps
at **4,608 bytes**. Separate software tooling from operator calibration. Provide
failure/retry/status behavior that respects ambiguous COMMIT and connection-scoped
transaction tickets. See the existing recipe in the API reference.

Q012: navigation needs a production `acquisition_age_ns(stamp, now_ns)` provider
with a conservative device-to-host age bound including alignment uncertainty and
transport delay. It must be scoped to boot and runtime generation and invalidated
when that evidence changes. Receipt age, nominal `Stamp.uncertainty_us`, guessed
zero uncertainty, and the synthetic test converter cannot substitute. Navigation
also needs named transform availability. Missing evidence must remain NOT_READY.

## Remaining implementation backlog

These are the **19 deferred cards**, with functional acceptance retained and obsolete
process instructions omitted. Dependencies are the historical DAG; the manager may
split implementation slices but must preserve the actual data/contract dependencies.
Existing dependencies such as T13a/T16a/T11c are foundations already delivered, not
new work to restart. The prerequisites above still apply.

| Card | Depends on | Required result and decisive acceptance |
| --- | --- | --- |
| **T13b** submaps and outage buffers | T13a; runtime/replay providers above | Replace the fixed world array with bounded per-robot submaps and observation identity. Prove travel beyond 6 m, rollover, buffer exhaustion with gaps, fresh-data priority, ordered/deduplicated reconnect replay, and actual CPU isolation. Retain robot/boot/config/frame/resolution/sequence provenance. |
| **T15a** durable storage worker | T13b | One bounded writer using SQLite metadata/indexes and compressed binary chunks. Preserve JSONL import/export and loss records. Test slow/full disk, queue exhaustion, partial writes, shutdown, checksums, and chunk/index commit ordering. |
| **T15b** checkpoints and replay | T15a | Recover the last complete revision after interruption between chunk/index/checkpoint writes. Replay deterministically within declared numeric tolerances. Keep boot/frame/config/reset segmentation, duplicates, and missing intervals explicit. |
| **T14a** fusion with supplied transforms | T15b | Fuse heterogeneous robot submaps with provenance and idempotent updates. Test known synthetic walls, duplicates, incompatible resolution/configuration, and absent world transforms. Keep unresolved maps separate. |
| **T14b** bounded registration | T14a | Produce accepted/rejected rigid constraints with uncertainty. Test known transforms, no overlap, corridor symmetry, low information, and false loops. Gate confidence/observability and bound candidate search. |
| **T14c** graph backend decision and adapter | T14b | Choose an existing backend from measured evidence, dependency/license/resource needs, and a backend-neutral contract. Test nodes, constraints, uncertainty, gauge, and rejected constraints with a fake. Integrate any shared dependency/adapter changes before T14d. |
| **T14d** graph optimization | T14c | Integrate the selected backend with anchored gauge and weighted constraints. Test loop closure, disconnected components, outliers, solver failure, and numeric tolerances. Bound work outside transport and atomically publish a complete transform revision. |
| **T14e** corrected fused tiles | T14d | Rebuild affected tiles without old wall ghosts or duplicate evidence. Readers see a complete old or new occupancy/transform revision. Interrupted rebuild recovery produces the same fused result. |
| **T15c** numeric map queries and display tiles | T14e | Expose revisioned occupancy/cost queries and cached rendering through the service. Test slow subscribers, unchanged-revision caching, invalidated regions, worker failure/restart from checkpoint, and consistent numeric tiles. Measure 4/8/16 simulated producers plus viewers. |
| **T16b** obstacle-aware planning | T16a, T15c; timing/transform providers | Search numeric occupancy with footprint, localization uncertainty, clearance, and stopping inflation. Test detours, narrow passages, different footprints, unknown/disconnected regions, unreachable goals, and revision changes. Bound search and return explicit failure reasons. |
| **T16c** bounded path tracking | T16b, T11c | Track bounded segments through the control arbiter and local safety. Test expiry, transform changes, blocked paths, goal tolerance, and controller-generation mismatch. Hold/replan on failure and never resume automatically after manual takeover. Native reserved path support remains to be made real. |
| **T17a** shared-space reservations | T16c, T21b | Time-bounded corridor/critical-zone grants with uncertain dynamic occupancy. Test crossings, single-width corridors, stale pose, expiry, invalid authority, and disconnected robots. Conflicting grants never coexist; local avoidance remains mandatory. |
| **T17b** assignment and deadlock recovery | T17a | Deterministic priority/right-of-way and bounded-wait recovery. Test differing capabilities, starvation, contention, blocked retreat, and cancellation. Record reasons and never command blind reverse. |
| **T17c** coordinator replacement and partitions | T17b | Run one contract suite against centralized and alternate fake adapters. Test stale grants, split authority, healing, and hold until reauthorized. Document future decentralized requirements without implementing consensus or claiming decentralized operation. |
| **T18c** dashboard and web clients | T18b; necessary public ports | Migrate existing dashboard/web UI to subscriptions and explicit ownership while preserving wrappers. Client close leaves fleet listener/recording alive. Preserve map/status/STOP; test independent lifecycle, lossless IDs, and dynamic layouts beyond four robots. Perform Tk visual QA separately. |
| **T18d** read-only bench subscribers | T18c; typed publication | Migrate `enc_watch.py`, `cliff_watch.py`, `heading_watch.py`, `tof_grid.py`. None may bind the robot port or instantiate a fleet service. Two concurrent watchers coexist with recording/mapping, report reconnect/offline state, and never acquire motion. Leave direct USB tools unchanged. |
| **T18e** motion and calibration clients | T18d | Migrate `motor_pulse.py`, `forward_test.py`, `yaw_sign.py`, `explore.py`. Preserve useful CLI/output through safe public contracts. Test grants, expiry, finally-stop/release, stopped-only config updates, and other consumers continuing. If a legacy operation has no safe port, specify it explicitly instead of bypassing the arbiter or silently changing semantics. |
| **T21f** integrated recovery and scale | T21e, T10a, T18e, T15c, T17c, T20c, T21d | Actual public services under 100 ms–3 s delays, brief outages, congestion, stalled mapper/storage/robot, teleop takeover, replay, and camera interruption. Verify lease stops, stale-session fencing, subscription survival, recovery, and bounded resources. Report CPU/memory/queue-age distributions for 4/8/16 simulated robots. |
| **T21g** staged physical qualification | T21f | Human-executed progression from bench safety to four-robot coordination, with report validation for build/config IDs, calibration, measured stopping, radio/thermal conditions, and raw logs. Include rollback/USB recovery and supervised stop. Actual physical outcomes remain pending until authorized and observed. |

## Implementation order and worker boundaries

The main dependency chain is T13b → T15a → T15b → T14a–e → T15c → T16b–c →
T17a–c → T21f → T21g. The client chain T18c–e can progress alongside mapping after
its required API ports land. Backend evaluation can gather evidence early, but
integration must use the accepted registration/adapter contracts.

Use these waves to obtain working increments:

1. **Complete the data path:** authentic native stamps, approved replay and runtime
   lifecycle contracts, bounded publication, provisioning tooling, and acquisition
   age design. Exercise genuine v2 ToF/IMU → runtime → subscriber and keep legacy
   compatibility. Test physical-evidence absence as an expected rejection.
2. **Bound and persist observations:** T13b, then T15a/b. Integrate true worker
   isolation and crash recovery before expanding map computation. Start T18c/d
   against the landed service contracts; complete T18e once control/config ports
   cover its operations.
3. **Build shared maps:** T14a/b/c/d/e, then T15c, including failure recovery and
   atomic map/transform revisions. Finish map-facing client features.
4. **Plan and coordinate:** production timing/transforms, T16b/c and T17a/b/c.
   Every motion request still passes authority and native safety.
5. **Qualify the integrated software:** T21f, focused review of failures and fixes,
   final regression/build evidence, and T21g's executable operator procedure.

| Suggested ownership | Paths and integration responsibility |
| --- | --- |
| Manager or one shared-contract owner | `contracts/`, cross-language protocol types, `src/app/`, `host/rrv2/runtime/`, shared fixtures, packaging/build settings. Serialize edits here; do not let several workers independently invent the same port. |
| Native observation/replay owner | `src/sensors/`, native estimation retention, approved network/queue provider changes and their tests. Coordinate union sizes, config projection, and application bindings before editing shared files. |
| Mapping owner | `host/rrv2/mapping/`, submaps, registration/graph adapter, fused revisions, bounded processing and corresponding tests. Receive immutable observations through the agreed runtime port. |
| Storage owner | `host/rrv2/storage/`, chunks/indexes/checkpoints/replay and tests. Agree on observation IDs and checkpoint revisions with mapping before parallel implementation. |
| API/client owner | `host/rrv2/api/`, `host/rrv2/clients/`, assigned bench tools and tests. Runtime/provider changes are integrated through the shared owner. |
| Navigation/coordinator owner | `host/rrv2/navigation/` and the agreed coordinator location, consuming map/timing/control contracts. Native tracking changes need an explicitly assigned control slice. |
| Independent verification owner | Review integrated commits and run appropriate contract, failure, and integration scenarios in an isolated checkout. Report failures to the implementation owner; do not patch the real repo. |

These are ownership suggestions, not a demand for seven simultaneous workers.
Respect available slots and avoid concurrent writers in the same subtree. Dispatch
each worker with its base SHA, allowed paths, required behavior, invariants, and
acceptance checks. Require a compact return: commit/diff, behavior changed, observed
checks, remaining risks. The author integrates and verifies the resulting whole.
Do not claim independent review passed if the reviewer could not run.

## Known secondary follow-ups

These archived observations deserve an audit while touching the corresponding
owner. They are not reasons to delay the main dependency chain or redesign it:

- Q005: camera HTTP route-registration failures may need cleanup/retry coverage.
- Q007: the standalone camera page lacks trustworthy cross-boot frame identity;
  a Play action resets its freshness window. Prefer actual authenticated identity
  where available rather than inferring reboot from a dropped frame.
- Q008: native network policy projects `connect_timeout_ms`; send-progress and
  peer-death defaults are 5 s and 10 s. Do not claim all JSON write/idle fields
  control those timers. Add projection only with clear operation/link semantics.
- Q010: retire explicitly unverified legacy mapping adapters only after consumers
  migrate. Dynamic floor/chassis-tilt models need their own evidence.
- Q011: audit captured-connection cleanup for cancellation of an asynchronous seal
  without an assigned-receipt callback. Preserve sequence monotonicity and legacy
  behavior; never repair cancellation by reusing a reserved sequence.
- Teleop currently requests a nominal 300 ms lease and rejects lower configured
  limits. Configurable/advertised lease selection is a possible usability follow-up;
  the safety limit must not be raised to accommodate the client.
- Sensor-stream fairness changes require measurements. Preserve fresh STATE,
  control reserve, explicit gaps, and bounded replay under congestion.

## Physical fleet and bench state

These are last recorded observations, not a live inventory. Hardware identities
are stable robot keys; DHCP addresses are not identities. The October 5 evening
bench events appear as October 6 UTC in session logs. A later October 18 summary
recaps them; it does not establish a new October 18 experiment.

| Robot | Last recorded configuration and result | Outstanding physical work |
| --- | --- | --- |
| **1** `ccac39d9b4dc` | Plus 16 MB, sphere, three ToF, WT901 on GPIO 41/42 at 100 kHz; BNO085 retired. `rrv2_wt901` performance build timestamp Oct 5 22:27. A 27 s Wi-Fi capture recorded ToF A/B/C 256/250/255, IMU 737 (~28/s), STATE 532 (~20/s), no reported link drops. Steady sampled loop 2,104–2,576 passes/s, heap 122,624–124,208 bytes; coalescing/capacity/invalid-metadata counters zero. Both speed-loop motors operated. | New-build 0.5 m floor check; immutable calibration/build evidence, configured v2 activation/telemetry, stopping/cliff and full resource qualification. The legacy capture does not prove the missing v2 stamp provider works. |
| **2** `68b639d9b4dc` | Compact Plus, WT901, three ToF, September firmware. Encoders repaired; intermittent ~38° IMU tilt and ~±10° heading wobble recorded. Retuned heading profile untested. | Flatten/verify IMU mounting before interpreting drift, recheck calibration and closed-loop behavior, then qualify the current firmware. |
| **3** `f0b239d9b4dc` | Compact Plus, WT901, three ToF, September firmware. Right motor operated but right encoder remained dead across two motor units; base connector path suspected. ~88° IMU pitch, placeholder calibration. | Right-connector continuity/repair, IMU mount repair, full calibration. Exclude from coordinated-motion readiness until resolved. |
| **4 CAM** `70b48b0af6e8` | Sense, 8 MB flash + 8 MB OPI PSRAM, sphere, two ToF (A ~35° right/B ~35° left), no IMU. OV3660 fitted, but deployed `rrv2_cam_nocam` excludes its driver. Earlier restructured Oct 5 20:05 build; both ToF ~10 Hz and motors operated on battery. | Performance build not yet recorded; watched channel/direction checks and counts asymmetry (1,440 vs 4,489) unresolved, signs/calibration unknown. Camera previously produced frames but later failed/dropped out and became hot; thermal causation is unproven. |

Historical geometry is a calibration lead, not an active canonical revision:
robot 1 has 62 mm wheels/60 mm track and 3,151/3,068 counts per turn; robot 2 has
62 mm wheels/38 mm track and 3,109/3,326 counts. Recover associated signs, mounting,
and measurement conditions from the original evidence before generating a candidate.
Do not copy private profiles into reports or treat these numbers as validation.

Plus ToF sensors share GPIO 8/7 with decoder GPIO 9/10 and assigned addresses
0x2A/0x2B/0x2C. CAM also uses the shared GPIO 8/7 bus, with A controlled through
GPIO 9 and B held high. Some build comments about separate buses are stale; use
actual board headers and verified hardware. The default `rrv2` environment selects
the BNO variant, so it is not the correct default for the three WT901 robots.

The recorded bench uses the Opal LAN `192.168.8.0/24`, router `.1`, Mac wired `.2`,
fleet TCP port 7447, and the old page server on 8080. API 8765 is loopback-only;
camera fanout uses 8081. Old bench scripts compete with the fleet listener for
7447; this caused real failures and motivates T18d/e. Do not kill an unknown
service to free a port. Current process/listener state must be checked at execution.
Low/dead battery can mimic connection or motor failure; USB can reset the controller.
There is no battery telemetry to infer charge from.

## Validation and completion criteria

Historical evidence, not results of the upcoming implementation:

| Checkpoint | Recorded software verification |
| --- | --- |
| Teleop delivery | 3,428 tests and 12 firmware environments |
| Performance correction | 3,475 tests and 12 firmware environments |
| Cleanup baseline | 3,092 passed, 16 warnings, 506.18 s on Python 3.12.13; 6 inventory checks passed. The cleanup removed 383 migration/meta/packaging cases. Firmware settings were unchanged and firmware was not rebuilt for that cleanup. |

Run focused checks per implementation slice, then the full integrated regression
suite once at a meaningful final boundary. Repeat broad checks when new changes or
failures justify them. Use [host/tests/README.md](host/tests/README.md):

```sh
PYTHONDONTWRITEBYTECODE=1 /path/to/python3.12-venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests
```

The suite needs a C++ compiler for native fake-SDK harnesses, Node.js for browser
checks, and loopback sockets. Tk 8.6+ comes from the Python/OS installation.
Previously, 17 failures came from prohibited loopback binding; identify environmental
blockers accurately. Native fakes and sanitizers do not measure real device timing.

For firmware/shared-contract changes, record all 12 build environments:
`rrv2`, `rrv2_wt901`, `rrv2_cam`, `rrv2_cam_nocam`, their four `_ota` variants,
`bringup`, `conntest`, `tofinit`, and `camtest`. Also explicitly exercise the v2
opt-ins (historically Plus mode 1 and CAM mode 2); a default build is not that check.
Preserve the pinned PlatformIO 6.2.0, espressif32 7.0.1, and Arduino 2.0.17/IDF 4.4.7
framework artifact unless a specific implementation need justifies a reviewed change.
Build without flashing. Keep private headers and credentials out of test worktrees,
artifacts, and logs; fake/non-operational credentials must never become deployments.

Software completion requires:

- Authentic v2 observations, exact provenance through live and replay paths, and
  intentional legacy compatibility, demonstrated through actual composition.
- Control/STOP and other robots continue under CPU, disk, subscriber, and camera
  faults; memory, queue age, worker inventory, and shutdown remain bounded.
- Durable replay and fused maps survive interruption with explicit gaps and
  consistent map/transform revisions; numerical tolerances are stated.
- Planning, tracking, and coordination consume real public timing/map/control
  contracts and reject stale, unknown, replaced, or insufficient evidence.
- Dashboard and bench clients share one persistent service; their close/reconnect
  cannot silently take over, resume motion, stop recording, or steal port 7447.
- Integrated failure/scale scenarios, applicable builds, focused independent review,
  and current operator docs have observed results on the final integrated revision.
- Final handoff records commit IDs, changed behavior, test commands/results,
  measurements, and remaining operator-dependent work. Update current status docs
  to match delivered behavior and retain generated outputs outside tracked sources.

Physical completion additionally requires real build/config/calibration identities,
repair evidence, GUI visual QA, measured stopping/cliff behavior, radio interruption
and recovery, camera heat/recovery tests, and acquisition/loop task stack high-water
plus free/minimum heap under representative combined load. Use the existing
[radio procedure](docs/network/conference-radio-procedure.md),
[camera qualification](docs/camera/qualification.md),
[teleop QA](docs/control/standalone-teleop.md), and
[performance notes](docs/control/firmware-performance.md). Old short captures or
simulated 16-robot tests cannot establish these physical outcomes.

## Operator needs to batch at the end

Continue software work that does not depend on these answers. Collect a single
concrete list for the user after preparing the executable procedure and artifacts:

- Any missing run credentials, dependency provisioning, or access that prevented
  a specific software check; never include the secret values themselves.
- Current robot availability, repairs, sensor mounts, battery condition, and actual
  calibration evidence needed to instantiate the versioned configurations.
- Exact per-robot image/config candidates and the requested supervised flash,
  sign/encoder, stopping/cliff, and short motion checks. Bench commands should stay
  under one minute with no chained retries unless the user explicitly requests more.
- GUI visual checks, controlled network interruptions, and sustained camera/resource
  measurements with explicit duration and stop conditions.
- Any publication/deployment decision, only after the corresponding result is
  concrete and reviewable. No remote is configured in this checkout.

Do not ask the user to reconfirm that RRV2 is the target merely because an old
session left that question open. The current request identifies this project.
Private `include/robot_local.h` and `configs/fleet.local.json` remain outside edits,
logs, reports, and worker handoffs.

## Source index and related context

Start with current [status](STATUS.md), [maintenance handoff](HANDOFF.md),
[architecture](docs/architecture.md), [configuration loader](host/rrv2/config/README.md),
[API](docs/control/persistent-client-api.md),
[navigation readiness](docs/navigation/goal-readiness.md), and
[recorded inventory](docs/inventory/recorded-fleet.json).

Historical task details and decisions remain accessible without restoring them:

```sh
git show 9df4fa3:docs/plan/ROADMAP.md
git show 9df4fa3:docs/plan/DECISIONS.md
git show 9df4fa3:docs/plan/QUESTIONS.md
git show 9df4fa3:docs/plan/HANDOFF-TO-USER.md
git ls-tree -r --name-only 9df4fa3 docs/plan/tasks
git show 9df4fa3:docs/plan/tasks/T13b-create-per-robot-submaps-and-outage-buffers.md
```

Original conversation sources:

- [Shared restructuring conversation](https://claude.ai/share/574fb86a-2c9e-4cdb-9545-cfd11d91053e):
  architecture intent, scope growth, and the user's stop after network/camera/teleop.
  Visible conversation was reviewed; hidden attachments were not available. Git
  supplies the concrete archived plan and implementation state.
- `~/.claude/projects/-Users-gbernal-dev-RRV2/b0463ad4-4a69-4951-a611-9c1b9e070aec.jsonl`:
  software maintenance, performance/cleanup context, and resulting handoff.
- `~/.claude/projects/-Users-gbernal-dev-RRV2/1f1b2d1d-9946-47eb-bf6e-d955d6b2b922.jsonl`:
  firmware/physical fleet history. Lines 9108 and 9113 contain the October 5 local
  build/capture output; line 10037 is the October 18 retrospective summary. The
  same capture output also records a subsequent port-7447 bind failure, so do not
  report that whole shell operation as a clean successful service restart.
- `~/.claude/projects/-Users-gbernal-dev-cmu-teensyDust-DistancePerceptionDustOcclusion/c129ddec-1c5e-4818-b4a4-fa8ae6e7c66f.jsonl`:
  adjacent dust/ToF paper work, not an unimplemented RRV2 task list. Its full ToF
  model uses a logistic log-evidence mixture rather than photon counts; rejected
  model variants do not mean the full model was deprecated. Keep paper edits out
  of this completion run.

User context starts at `~/.claude/projects/-Users-gbernal/memory/MEMORY.md`;
RRV2 notes are in `~/.claude/projects/-Users-gbernal-dev-RRV2/memory/`, especially
`robot-project-landscape.md`, `hardware-bringup-2026-09-18.md`, and
`bench-network-opal.md`. These notes are navigation aids, not live readiness proof.
The global pstack evaluation note predates the verified Fleet installation.

Related `tempTOFPrototype` work used a different ESP32/TB6612/BNO/UDP stack and an
active SLAM package with IMU/odometry/ToF/ground-truth layout. The July marker study
under `robot-data/marker_study` has mount-specific rotations. There is no established
RRV2-capture-to-that-layout bridge. Reuse measurements or algorithms only with an
explicit format/frame conversion and evidence; do not merge the old stack or add
a paper/data-migration project to this scope.
