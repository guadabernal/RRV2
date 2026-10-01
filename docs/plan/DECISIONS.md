# RRV2 restructuring decisions

Append-only canonical log. The integrator is its sole writer. Parallel task authors append proposals to `docs/plan/decisions/<TaskID>/DECISIONS.md`; integration copies accepted entries here with task and commit provenance. Supersede decisions with new entries rather than rewriting history. Seed date: 2026-09-30; these are planning decisions, not claims of implemented behavior.

| ID | Decision | Rationale |
|---|---|---|
| D001 | Use versioned JSON plus explicit schemas for configuration. | Extends current fleet JSON with validation and reproducible machine-readable contracts. |
| D002 | Resolve hardware defaults → robot calibration → experiment overrides; record resolved values and hash. | Experiment changes must be traceable and consistent across firmware, mapping, and control. |
| D003 | Compile pin maps, driver availability, flash and PSRAM layout; load calibrated geometry and operating policy at runtime. | Physical platform constraints and frequent experimental settings have different lifecycles. |
| D004 | Activate motion-affecting configuration atomically while stopped, with ACK hash and known-good persistent fallback. | Partial updates must not arm a robot with inconsistent calibration. |
| D005 | Retain TCP initially; investigate separate telemetry transport/UDP only after measuring head-of-line blocking. | Current failures can be addressed without immediately adding fragmentation, ordering, and authentication machinery. |
| D006 | Separate radio/IP/TCP/session liveness from fresh motion authority. | Multi-second transport tolerance must not extend stale drive commands. |
| D007 | Keep short motion leases and local watchdog/safety authority. | Link recovery must not permit delayed commands to restart unsafe motion. |
| D008 | Separate boot identity, connection session, command authority epoch, and observation identity. | Reconnect, reboot, takeover, and replay have different continuity semantics. |
| D009 | Use bounded message-aware queues, reserved control capacity, latest-value coalescing, and explicit loss counters. | Congestion should lose obsolete data rather than grow memory or command latency. |
| D010 | Centralize initial fleet service; make dashboard, teleop, and bench tools clients. | One transport owner preserves streaming and mapping while clients come and go. |
| D011 | Local reactive exploration and collision/cliff checks run on the robot; larger mapping/planning initially run on the host. | Independent motion requires local fresh sensing; ESP32 global compute/storage budgets remain unmeasured. |
| D012 | Motion ownership and sensor acquisition demand are independent. | Stopping or taking manual control must not implicitly stop mapping and recording. |
| D013 | Adopt REP-105 semantics: world → per-robot map → per-robot odom → base → sensors. | Continuous local odometry must remain distinct from discontinuous map corrections. |
| D014 | Use calibrated per-sensor extrinsics and timestamp domains with explicit uncertainty. | Hardcoded geometry and receipt-time assumptions distort heterogeneous maps. |
| D015 | Start map merging with known initial transforms; automatic registration must reject ambiguous alignments. | Sparse ToF observations cannot guarantee unique alignment in repetitive mazes. |
| D016 | Preserve submap provenance and rebuild affected fused tiles after pose-graph corrections. | Historical occupancy cannot be corrected by moving only the current robot pose. |
| D017 | Use SQLite metadata/indexes, compressed binary observation chunks, atomic checkpoints, and JSONL compatibility. | Provides efficient durable maps and reproducible replay without synchronous per-message JSON flushing. |
| D018 | Expose numeric map queries to control and cached revisioned render products to viewers. | Navigation requires occupancy data and should not depend on image rendering. |
| D019 | Implement a centralized coordinator behind a replaceable interface; distributed coordination is a future deployment. | Reservation/partition semantics can be validated before introducing decentralized authority. |
| D020 | Keep disconnected robots as conservative dynamic occupancy; expire shared-space authority explicitly. | A lost connection is not evidence that a physical robot has vacated a corridor. |
| D021 | Standalone teleop controls one robot through an exclusive lease and stops on focus/client loss. | Manual control must coexist with all other data services. |
| D022 | Start camera recovery with independent JPEG requests at 1–2 fps and one host fanout worker. | Complete-frame retry and latest-frame caching simplify recovery and limit robot load. |
| D023 | Camera capture lifecycle and buffer ownership are independent of fleet connectivity; measure capture workload and heat separately from delivery rate. | Slow HTTP delivery does not necessarily stop continuous sensor capture. |
| D024 | Phase 0 extraction is behavior-preserving and fully serial; shared contracts/composition have one owner afterward. | Parallel changes to current monoliths would otherwise collide or silently redefine interfaces. |
| D025 | One active/review card per lane; all dependencies must be done on main before branch creation. | Independent worktrees alone do not prevent overlapping logical work or premature integration. |
| D026 | Canonical ROADMAP/DECISIONS/coordination scripts are integrator-owned; task-local handoffs and decision inboxes are disjoint. | Append-only edits to one shared file can still conflict across agents. |
| D027 | Preserve legacy USB and negotiated v1 compatibility during migration. | Existing rig tools and golden tests remain a useful behavior baseline. |
| D028 | Physical validation cards authorize tooling/procedures only, with human outcomes pending. | Passing tests or builds cannot validate hardware, radio conditions, or thermal behavior. |
| D029 | Pose-graph solver choice is deferred to T14c and approved dependency requests. | The original plan specified capability, not an evidence-backed solver or framework migration. |

## External design references

- [REP-105 frame conventions](https://github.com/ros-infrastructure/rep/blob/master/rep-0105.rst)
- [ESP-IDF 4.4.7 ESP32-S3 Wi-Fi guide](https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32s3/api-guides/wifi.html)
- [Espressif camera driver and buffer-mode documentation](https://github.com/espressif/esp32-camera)

The reviewed installed framework is Arduino ESP32 2.0.17 / ESP-IDF 4.4.7. Use installed/pinned APIs, not assumptions from newer framework examples.

## Agent configuration additions — 2026-09-30

| ID | Decision | Rationale |
|---|---|---|
| D030 | Assign the complete serial foundation to one designated agent, including original tasks 1–3, protocol contract, and boundary gate. | Preserves extraction context while each card remains separately reviewed and merged. |
| D031 | Configure four spawned workers maximum and depth one; task_worker uses gpt-6-astra with high reasoning and workspace-write, with no delegation. | Implements the requested bounded parallelism without letting worker count bypass lane exclusivity. |
| D032 | Permit worker-created worktrees from explicit main only under integrator-serialized assignment, or resume helper-created worktrees. | Supports the requested worker startup while preventing duplicate assignments and accidental branching from another task. |

## Autonomous integration authorization — 2026-09-30

| ID | Decision | Rationale |
|---|---|---|
| D033 | Use one task_worker session per foundation card, never concurrently, then dependency-ready workers in distinct lanes; the user designated the integrator to merge without intermediate human review. | Latest user instruction supersedes D030's persistent-agent identity requirement while retaining serial foundation ownership and per-card verification. |
| D034 | Return failed submissions once for correction, then block on a second failed review; collect human questions in QUESTIONS.md and proceed with other runnable cards. | Makes the user's autonomous stopping and retry policy recoverable from the repository. |

## T01a accepted decisions — 2026-09-30

Source: task/T01a `51c11bdd67b8f689ecd4f1ab9c44de899b5d0715`, proposals T01a-D1/D2.

- D035: Record deployment facts with provenance and explicit unknown revisions; local build success does not prove deployed hardware state.
- D036: Preserve historical validation records and distinguish planned source destinations from implemented interfaces; this retains evidence without promising nonexistent APIs.

- D037 (REQ-T02a-1, author request `5c226be`): Grant serial T02a ownership of `platformio.ini` for control source discovery only. The explicit production filter excludes the new translation unit; a narrow build-filter edit preserves behavior and avoids including implementation files through main.cpp. Existing bench filters remain unchanged. No post-gate ownership changes.

## T02a accepted decisions — 2026-09-30

Source: `9fac72b3e6437305c26d2073d7212fa9dfad8199`, T02a-D1/D2/D3.

- D038: Keep motor state private in `control/motors.cpp` with explicit callbacks/read APIs and unchanged FleetSpeedConfig; this removes main.cpp ownership without changing side ordering or lock scope.
- D039: Preserve split mutex/LED/hardware startup and existing mode/fault quirks during extraction; characterization uses the separately compiled production module with fake hardware, not physical validation.

## T02b accepted decisions — 2026-09-30

Source: `c34cc99d276628f32abf7e44252f62d265251226`, proposals T02b-D1–D4.

- D040: Keep sensor lifecycle/acquisition in a separate service with explicit application callbacks, unchanged drivers and legacy header shims; this preserves current loop/task scheduling while establishing a sensor-owned area.
- D041: Existing mutable configuration/primary-sensor handles are synchronous USB compatibility adapters only; future snapshot and concurrency contracts must not treat them as thread-safe. Fake-device tests verify envelopes, topology, acquisition and recovery without claiming hardware validation.

- D042 (integrator boundary audit after T02b): Assign shared foundation characterization tests to the contracts lane after T02g, initially T21d. Later intentional policy changes may require explicit legacy/new test modes; a single owner prevents concurrent edits or silent regression-test removal.

## T02c accepted decisions — 2026-09-30

Source: `974db09aed7ed2e55d096341ed8326a80d313c19`, T02c-D1–D4.

- D043: Retain legacy network/camera/codec header shims over unchanged implementations in owned directories; keep USB framing/command/LED compatibility together and application startup/loop ordering in app/runtime. This enables separate future lane changes while preserving existing byte and callback behavior.
- D044: Preserve camera initialization success gating during extraction; independent begin/server-start hooks are available for a later explicit lifecycle policy change. Native adapter checks exercise real production adapters against fake services and host COBS expectations.

## T02d accepted decisions — 2026-09-30

Source: `b35f97f88c7956fe5bbff28fa125875f9d1f8ca0`, T02d-D1–D3.

- D045: Separate link-owned registry/session fields and TCP lifecycle from application domains using explicit inline TransportHooks; retain authentication, admission, timeout and teardown ordering during extraction.
- D046: Keep a staged legacy Session adapter with preserved positional/keyword constructor and writable FleetServer aliases; T02e/T02f separate remaining domain state before the Phase 0 gate.

## T02e accepted decisions — 2026-09-30

Source: `86d879ea412656b723ed2a6815981dd72f8b0a8a`, T02e-D1–D4.

- D047: Separate configuration, estimation, guidance and mission control with identity-preserving legacy imports and domain-owned state behind the Session compatibility facade; this makes policy ownership explicit without changing algorithms.
- D048: Give mission code named effects and narrowly read inputs; a read-only live PoseReader preserves the original pose object's behavior across awaited sensor delivery and origin replacement. Detached snapshots remain appropriate for other inputs.
- D049: Control owns reconnect intent, start/disconnect, ACK and STATE mission policies; mapping and recording remain explicit staged composition callbacks for T02f. Extraction preserves existing reset, sensor shutdown and automatic-resume behavior.

## T02f accepted decisions — 2026-09-30

Source: `6abbdcbf11b85e149fe82a1ba022ca22a5316b6c`, T02f-D1–D4.

- D050: Place mapping, synchronous JSONL recording, simulation, clients and launcher in their owner packages, retaining legacy imports and repository-relative defaults. This preserves operation and capture formats while giving future tasks distinct implementations.
- D051: MappingState owns map/trajectory/ToF fields; runtime sequences its narrow pose/frame/reset/carryover methods with estimator and control effects. This preserves partial-failure ordering without exposing the broad Session to mapping.
- D052: Embedded web/Tk clients use a frozen in-process ClientAPI with detached snapshots and read-only map methods; persistent API, authentication and asynchronous rendering remain later behavior cards. Mocked Tk and real loopback tests verify software lifecycle only.

- D053 (REQ-T03a-1, author request `5cd1959119bb913e9607c51f0cb1bee46e9c0451`): Grant serial T03a narrow ownership of host/requirements-fleet.txt to pin jsonschema==4.26.0 for maintained Draft 2020-12 validation and offline local references, replacing a proposed custom subset evaluator. This reduces schema drift; schema meta-validation and no-fetch tests are required. [Official validation API](https://python-jsonschema.readthedocs.io/en/stable/validate/). Broader packaging remains T21c and post-gate dependency ownership remains contracts.

## T03a accepted decisions — 2026-09-30

Source: `9930bfe0b874df379598628d3594448065fa1a09`, proposals T03a-D1–D4.

- D054: Use four closed configuration documents, policy-only hardware → robot → experiment resolution, complete radio replacement and whole-array replacement. This preserves immutable build constraints and prevents stale static-IP/BSSID fields from surviving overrides.
- D055: Validate offline with the pinned Draft 2020-12 validator plus explicit semantic checks, and hash resolved RRV2-PYJSON-1 bytes. Receivers hash exact transmitted bytes, avoiding assumptions about cross-language float serialization; provenance participates in the digest.
- D056: Keep the schema dormant until the loading/activation cards; examples explicitly lack physical validation. Activation requires stopped-state checks, durable atomic selection and acknowledged hashes; schema validity alone never authorizes motion.

- D057 (T21a boundary audit): Split missing gate scaffolding into serial foundation T02h firmware lifecycle, T02i host config/lifecycle, and T02j protocol-policy binding before T02g. Their inert defaults preserve behavior; explicit owner-local hooks prevent future lanes from requiring concurrent runtime/network edits. The final gate remains the sole release condition for parallel work.

## T21a accepted decisions — 2026-09-30

Source: `db8b1c4f25bfb45036771d35993d35451a92c058`, proposals T21a-D1–D5.

- D058: Keep legacy codecs unchanged and add dormant strict Python/C++ envelope and offer codecs. Explicit v2 opt-in and fixed cross-language/malformed vectors protect compatibility without activating new links.
- D059: Negotiate through an authenticated v1 capability path while stopped, with deferred legacy effects, a total transport-scale timeout and no automatic downgrade after an attempted upgrade. Separate boot, session, authority, config and acquisition identities; private credentials never reach exposed diagnostic events.
- D060: Use immutable bounded owner interfaces, explicit sensor slot mapping and typed diagnostic source/reason fields. Support is distinct from readiness and physical validation; camera/diagnostic local operation does not depend on wire negotiation.
- D061: Gate acceptance requires reachable owner-local factories, config/lifecycle inputs, session-policy and typed feature/sample dispatch. T02h/T02i/T02j implement inert legacy-compatible adapters before T02g; documentation alone cannot satisfy the gate.

## T02h accepted decisions — 2026-09-30

Source: `3e0de5375c58a2b607f51f1409b4e0efc03c2dc0`, proposals T02h-D1–D3.

- D062: Put camera startup policy in camera::boot while returning the original sensor-detection result and retaining app logging. T19a can change recovery inside its own module; failed HTTP startup retains its legacy semantics for now.
- D063: Add inert estimation/navigation lifecycle calls after existing setup/acquisition and include their directories in inherited production discovery. Native real-source and caller-fake tests verify compatibility; no new algorithms, tasks or physical validation are implied.

- D064 (REQ-T02i-1, request2542d56831f9e0fc26469c799b8f34a62c8c78fa): Grant serial T02i the exact host/rrv2/protocol/types.py file for common immutable Revision/Result/JSON primitives, plus a namespace-only update to contracts/interfaces/types.md. These language-neutral contracts currently have no Python implementation; one shared namespace prevents incompatible domain copies. This is inert scaffolding, with no negotiation or configuration loading activation. Post-gate ownership remains contracts.

## T02i accepted decisions — 2026-09-30

Source: `a13a7d3b2a38ad62d6e3f9a36b1ea2c7ae41ec72`, proposals T02i-D1–D4 (shared namespace prerequisite D064).

- D065: Bind one deeply immutable validated config snapshot to estimator, mapper and control before initialization. Prepare all owners before non-failing pointer-swap commits, with synchronous stopped/session checks; this preserves constructor behavior and prevents mixed configuration without claiming durable device activation.
- D066: Optional owner-local services receive frozen narrow ports, bounded inline subscriptions and detached/redacted reads; unsupported commands cannot bypass control. Inert defaults add no subscribers, queues, threads or endpoints.
- D067: Close optional services in reverse order before awaited recorder shutdown, including partial-start cleanup. Default recorder aclose delegates immediately to legacy close; asynchronous persistence remains its later owner card.

- D068 (REQ-T02j-1/2, requesta6a3e0108a98dbe36d3acd412072aa5e63a2c4a5): Narrow T02j to shared two-language values and split host/native policy executors into serial T02k/T02l before T02g. The 900–1400-line combined scope exceeds a coherent session; every original caller-reachability and compatibility criterion remains required cumulatively.
- D069 (REQ-T02j-1): Common values extend Python protocol/types.py and native protocol/types.h; feature values use protocol/features modules. Clarify STATE as Sample.kind with sensor0 in its separate stream and exact legacy STATE payload, consistent with existing gate routing; no new physical sensor or live behavior is implied.

- D070 (REQ-T02j-3, request71de67099e0dc343f05409727ce3eb3b727a4c3e): Fix Sample stream labels to state/imu/tof:0/tof:1/tof:2 with matching sensor slots. Distinct per-sensor acquisition counters otherwise collide in observation/replay keys; this clarification changes no wire layout or running behavior.

## T02j accepted decisions — 2026-09-30

Source: `e28c9fef4150d5d16e0fd7d235ce9653daa8717f`, proposals T02j-D3–D5; prerequisite resolutions D068–D070.

- D071: Share bounded immutable host values and fixed-width native tagged values across protocol feature owners, with explicit pre-session BootIdentity. Keep vocabulary inert and validate metadata consistency without inventing acquisition time, configuration readiness or authority.
- D072: Limit reply/action publication to eight values and4096 full encoded bytes, including envelope/metadata, with no partial publication on validation failure. Exponent-scaled covariance checks and paired exact-oracle cases preserve extreme finite/singular behavior.
- D073: Native record copies retain borrowed pointees; returned views require caller or owner-retained backing through immediate synchronous copy/encoding, and bounded owned copies before deferral, queueing or drain. Gate contract and T02l acceptance explicitly require this lifetime; redacted native errors use bounded UTF-8 detail without allocation.

## T02k accepted decisions — 2026-09-30

Source: `2fbd496b10e3027ea363327adda44892a317dde8`, proposals T02k-D1–D4.

- D074: Protocol owns selected framing and transition decisions; transport authenticates and executes bounded ordered actions with drain barriers. Pending negotiation reads retain partial bytes across policy ticks; inert v1 defaults preserve existing deadlines and wire behavior.
- D075: Hold controller creation and successful WELCOME/CONFIG effects without changing Session dataclass shape. Private handshake evidence permits fresh stopped telemetry while ordinary motion readiness stays gated; resume applies held effects once.
- D076: Route immutable typed values through narrow domain callbacks and preserve health robot/boot/session and source-clock correlation. Captured-session outbound callbacks fence after asynchronous encoding immediately before writes; invalid results stop/close and stale work is never retargeted.
- D077: Move the legacy transport characterization's read injection to the selected reader seam while retaining its inputs, timeout/order/state assertions. Real-reader tests add fragmentation, negotiation, identity and cleanup coverage; no behavioral assertion was waived.

- D078 (REQ-T02l-1, requestc028726): Split native policy and deep-owned storage from actual partial-write/application binding into serial T02l → T02m → T02g. Two independent ownership/executor proofs exceed the combined 600–780-line review surface; every original caller criterion remains required before the gate.
- D079 (REQ-T02l-1): Define shared native PolicyConfig as an optional by-value protocol projection (robot, revision/hash, readiness, connect budget) with an inert read_config hook. It is not a full parsed configuration or activation proof; this avoids inventing a private domain snapshot or retaining a host JSON tree in firmware.

## T02l accepted decisions — 2026-09-30

Source: `f682cf5a2017c647767fa2c60a3df493201208a0`, proposals T02l-D2–D4; prerequisite split/projection decisions D078–D079.

- D080: Native policy context copies validated protocol configuration input by value, requires matching robot and nonzero active revision/hash, and distinguishes local boot identity from selected wire version. Missing config uses a labelled policy budget, never invented readiness or changed legacy timing.
- D081: Own native deferred actions/replies in fixed noncopyable containers with aligned metadata and independent payload arenas. Two-pass admission enforces eight items/4096 encoded bytes and atomic self-alias rejection; copying only active records avoids indeterminate slots, and release erases private payloads. Static object and per-helper stack budgets are separate from wire size.
- D082: Preserve zero/wrong identity and unknown-op legacy command inputs for CommandGuard's original STOP/error-ACK path. Private credential sealing changes only reserved token bytes; the inert policy activates no version or feature. T02m retains actual network/application and partial-drain proof obligations.

## Accepted T02m decisions (source b2da376e0ef211670ceb268f0fd937160d24ec9a)

- D083 (T02m-D1): The native network owner copies bounded actions into static backing, drains all prior bytes before version/resume barriers, and assigns one outgoing sequence/time stream before protocol encoding; partial writes cannot expose reused producer memory or split sequence ownership.
- D084 (T02m-D2): Application-bound typed owners receive exact acquisition metadata and session-correlated completions; local boot identity survives TCP reconnects independently of wire version, and missing metadata is a counted drop rather than fabricated evidence.
- D085 (T02m-D3): Explicit policy mode preserves the legacy 2000 ms WELCOME timeout while negotiated mode owns its bounded deadline; ticks remain reachable during drain, terminal failure clears work, and empty ticks cannot resume it early. Motor-changing callbacks invalidate stopped evidence.
- D086 (T02m-D4): Gate proof compiles actual native callers with both default and replacement policies, sanitizer/stack/static-allocation checks and poisoned producer storage; simulation and builds establish software behavior only.

## T02g final gate amendments (audit24b05ec)

- D087 (REQ-T02g-2): Add the missing numeric map-query route as a bounded inert adapter during the serial gate; typed values are protocol-owned, behavior is mapping-owned, and runtime-scoped current inputs plus reset/replacement fencing prevent cross-server/global state. Default queries remain unsupported until T15c.
- D088 (REQ-T02g-3): Require T11b sensor snapshot publication before T13a local grids; owner-first ordering avoids premature consumers or mutable driver access without implementing acquisition behavior at the gate.

- D089 (latest user steering): Stop scaffolding/prerequisite card splits; implement minimum complete acceptance within existing cards, preserve optional follow-ups in QUESTIONS.md, persist integration helpers after T02g, and prioritize network/camera/teleop with necessary dependencies before remaining mapping/navigation work.

## Accepted T02g decisions (source2a25354493fcf654b68d4799d79881fc37263b64)

- D090 (T02g-D1): Check complete domain trees with static, isolated-import and actual factory/caller tests; a few representative imports cannot protect new/lazy modules or prevent reverse dependencies. D042's concrete behavior-test migration watchlist is retained in PHASE0-REPORT.
- D091 (T02g-D4/D5, implementing D087): Bind one inert, typed numeric query port per FleetServer, preserving old RuntimePorts construction and MapReader payloads; bounded immutable results are validated and reset/session/map/config changes invalidate them before publication. Default unsupported behavior activates no map algorithms or workers.
- D092 (T02g-D7): Give mapping its own retained-key inventory (max16, explicit FULL/CLOSED) and current input lookup, including immutable connectivity metadata; retained offline maps stay accessible while mapping owns readiness and multi-source revision consistency.

- D093 (user-directed helper persistence): Promote the three active integration helpers to portable scripts/agent tools with exact-command/commit/main/ownership guards that survive Python optimization; archive already-applied plan migrations as non-runnable text. Disposable repository tests verify merge/refusal behavior without using product builds as fixtures.

- D094 (REQ-T06a-1 and D042 camera migration): Amend existing contracts T03b with exactly the network SDK and camera lifecycle shared characterization files. Additive fake interfaces and explicit lifecycle capability expectations let compatibility land independently, preserve meaningful assertions, and avoid new scaffolding cards.

## Accepted T03b decisions (source a00195b62dd97b1b221809a07dabca31d191dfca; merge 5cd0f24029b7e2b97daa4d58dd94d00b2c68d52c)

- D095 (T03b-D1): A strict versioned fleet loader index names at most16 relative hardware/robot/experiment triples, reaching existing load_profiles and Session bindings without changing the four physical document schemas.
- D096 (T03b-D2): Keep exact canonical source bytes and immutable snapshots with a resolver-scoped transactional revision catalog; failed fleet admission publishes no partial provenance. Reuse a loader across reloads to enforce revision immutability.
- D097 (T03b-D3): Disk configurations remain staged/read-only with epoch zero; source evidence cannot establish physical readiness or device activation. ToF slots follow fixed variant-specific A/B/C identities and evidence keys are namespaced.
- D098 (T03b-D4): Legacy migration yields an explicitly incomplete immutable draft and missing-calibration diagnostics, preserving camera discovery routing through the existing Profile adapter without inventing physical parameters.
- D099 (T03b-D5; REQ-T06a-1/REQ-T19a-1): Add shared SDK and version-selected camera characterization adapters before feature activation. All old assertions remain meaningful; recovery version1 has exact additional startup/route expectations, and network diagnostics source is linked when present.

- D100 (T06a early integration review): Assign bounded retained-diagnostic delivery to existing T09a queue acceptance; local ring creation alone is not operator visibility. Existing redacted LOG can preserve historical identity explicitly without misusing a current-session HEALTH envelope or adding a scaffolding card.

## Accepted T19a decisions (source0a6631de7c04aaf75722f9cc70691e2da4142fb6; merge29d9eac18f2a87b5f9df1b9790f82170c66492ee)

- D101 (T19a-D1): Recover the camera on capture demand after30s, extending to5min after three consecutive start/heap failures; reset retains minimum spacing. Sensor recovery never initializes from the fleet loop.
- D102 (T19a-D2): Start control/stream HTTP independently of sensor detection through camera::boot, preserve detection return semantics, and retry only missing servers at bounded intervals. Explicit lifecycle version1 selects the previously accepted exact startup characterization.
- D103 (T19a-D3): Internal frame borrowing guards reset/off and returns frames on send errors; legacy health fields are individually atomic. Coherent generation-stamped public leases and bounded off/drain remain T19b, not claimed here.

- D104 (REQ-T19b-1/2): Camera leases may exist without fleet authentication: require local acquisition ID and driver capture time, make fleet Stamp explicitly optional, and never fabricate identity/config metadata. Existing T04a owns the narrow camera contract/shared fake clarification; T19b gets only additive prior-camera test/docs adapters. Preserve prior idle timing, while explicit off/pause queues bounded drain. No new scaffold card or global Stamp weakening.

## Accepted T06a decisions (source264d2a1a13bc7267ca7ddcd9f7b4e168f8f972bc; merge9c0ceac14519f30a43c5ef52cad74f8645e7e6e0)

- D105 (T06a-D1): Bound the detached numeric event ring and single-producer SDK ingress at16 entries each. The network loop assigns monotonic event IDs, reports retention intervals and separate callback drops, and uses no allocation or blocking callback work.
- D106 (T06a-D2): Reuse stable boot identity, capture session/time at SDK callback delivery, and preserve last-valid RSSI age with explicit SDK source/code and allowlisted symbols. No credentials, raw packet data or arbitrary SDK text enter the ring.
- D107 (T06a-D3): Attribute connect/WELCOME/send-stall and authentication/framing/policy failures while preserving all original recovery decisions/deadlines. Local-only observation is explicit; existing T09a delivers retained operator records under D100.

- D108 (REQ-T06b-1): Host link diagnostics use explicitly named host-local immutable records and host monotonic time/connection/reset epochs, including legacy boot-unknown identity. Existing T04a clarifies the one shared document; device Event/Metric definitions and wire IDs remain unchanged.

## Accepted T04a decisions (source15570c3d931d565f5baea765dab55524ed0b23cc; mergec61cfa44bbbc30faf0f6de800c99ed9439949797)

- D109 (T04a-D1/D2): Bound configuration payload codecs to exact layouts and current identity; private seal/authentication callbacks retain credentials. Consistent active hashes/epochs and durable-active results prevent receipt from claiming persistence.
- D110 (T04a-D3/D4): Use a bounded non-evicting per-boot transaction ledger with fail-closed exhaustion; T04b chooses its concrete capacity and proves execution/persistence. Reconnect retires incomplete staging, and completed retries cannot report an obsolete active revision. Legacy CONFIG bytes remain unchanged.
- D111 (T04a-D5; REQ-T19b-2): Standalone camera leases require truthful local capture observation IDs and checked driver timestamps while fleet Stamp stays absent until valid binding. Typed capture output remains unchanged on failure; shared SDK fake additions preserve every existing assertion.
- D112 (T04a-D6; REQ-T06b-1): Separate immutable host-local connection/reset epochs and numeric observations from shared device records. Bound retention, ACK/write tracking and explicit lifecycle-owned probes; legacy host measurements never fabricate device boot/time or redefine wire metric IDs.

- D113 (REQ-T21b-1, request983ca9f): Add inert per-instance host factory and native configure-callback selection through existing T06b network ownership first; T21b then binds explicit protocol options through the exact runtime/server.py grant. Default v1 remains unchanged and each branch must pass independently; no test-only global policy selection or mutually dependent merges.

## Accepted T19b decisions (2026-10-01; source4f8d6a80c807c12e56ea2d70ad4b6de54efe1920; merge7710515a16958a26f5d77dc6af48d405d4b29116)

- D114 (T19b-D1): One driver-backed frame slot serves public and HTTP consumers, with nonreused lease IDs, separate observation IDs and sensor generations. Stale/double returns cannot release a replacement frame; no application JPEG copy or pending capture queue is added.
- D115 (T19b-D2): Explicit off/pause coalesces into a two-second drain deadline. Timeout reports failure without reclaiming borrowed memory; eventual owner release enables shutdown, while idle timing remains since frame return.
- D116 (T19b-D3): Publish coherent camera health through fixed atomic32 words and at most three read attempts. Failed/generation0/busy is an unavailable sentinel, never a sensor-off observation or lifecycle mutation.
- D117 (T19b-D4): Validate bounded JPEG framing/dimensions and checked driver timestamps; reject and return late frames once. SDK calls are not preempted, framing checks are not full JPEG decoding, and compilation/simulation do not prove thermal or physical recovery.

- D118 (REQ-T21b-2, requestf5641dc): Provide explicit compiled app opt-in with fixed caller-owned negotiation state; default mode0 retains the exact legacy call, while modes1/2 advertise only implemented negotiation/camera facts and zero unimplemented owner feature bits. Require real opt-in board builds as well as the default matrix.
- D119 (REQ-T20a-1/2, request1569f13): Grant only additive SDK fake API support through existing camera/contracts owners before adaptive delivery activation. Preserve all prior behavior assertions and default PSRAM buffer count; optional single-buffer evaluation carries no thermal claim.

## Accepted T06b decisions (2026-10-01; source0762535a185ff93da8e2bceb1a5f82cffc1307fe; merge8a99a48e133a320b4dc53edb0e3a33a9af69dc9a)

- D120 (T06b-D1): Capture host receipt time/connection/reset identity before awaited handlers, but admit RX/gap/latency measurements only after policy/payload acceptance. Rejected unknown ACKs remain observable without becoming accepted packets; no device boot or clock is fabricated.
- D121 (T06b-D2): Bound the whole diagnostic store with concrete item/byte charges and explicit tracking/retention loss. One lifecycle-owned probe serves all peers; pending-write gauges remain truthful across resets, while ambiguous reused command sequences stay uncorrelated until reconnect.
- D122 (T06b-D3; REQ-T21b-1): Provide generic per-instance host policy factories and startup-only native configuration callbacks using existing types, with unchanged defaults. Rejected native configuration starts no radio/socket/OTA work; T21b consumes these independently verified hooks.

- D123 (REQ-T21b-3, request43e82dd): Expose only immutable current-session successful-negotiation identity to runtime, independent of diagnostic retention. Grant T21b the exact transport file after completed T06b; explicit dependency serializes all network writers. Safe v2 deferral release discards legacy continuations and remains disarmed.
- D124 (REQ-T04b-1, request11b9575): Extend the existing runtime activation callback with an explicitly supplied active snapshot/current identity while preserving the no-argument legacy path. Validate stopped/current/reentrancy constraints before atomic domain preparation/publication; control retains authenticated transaction/result correlation responsibility.

- D125 (REQ-T20a-3, request4f71430): Execute the actual embedded camera page in Node.js for bounded polling/abort/recovery fault tests. Declare locally validated v26.5.0 as a test prerequisite in AGENTS and assign pinned clean-environment/CI provisioning to T21c; it adds no product runtime dependency and missing tools never silently skip coverage.

- D126 (REQ-T21b-4, request99f5b0b): Align the foundation ownership characterization with the exact approved T21b transport query exception, requiring its completed T06b prerequisite. All other lane/shim rejection remains enforced; this grants no broader transport ownership.

- D127 (REQ-T04b-2, request ed491d4): Make configuration reachable through an absent-by-default control feature declaration and current-identity/raw STATE routing. Raw stopped evidence is separate from calibrated estimation; fence awaited dispatch against session replacement, retain zero default feature support until its owner lands, and avoid requiring an active config to obtain the evidence needed to activate one.

- D128 (REQ-T21b-5, request01f033c): Migrate the selected-policy characterization to explicit active identity and control-first raw STATE routing while preserving its existing drain, identity, legacy and detached-estimate checks. This is the precise test adaptation for D127, not permission to weaken unrelated behavior assertions.

## Accepted T21b decisions (source 435ef2d3b73f571f0a11feac2862cfa57af2313e; merge c32478e195de7fb4cda435ebf146d08635930c08)

- D129 (T21b-D1/D2): Keep default v1 policy unchanged and select negotiated behavior per instance. Native opt-in uses fixed caller-owned state bound once; the default wrapper stays at most96 bytes, with no hidden shared state or allocation.
- D130 (T21b-D3/D5): Keep the final device ACK inside the total negotiation/drain budget. Successful host confirmation releases only its deferral barrier, discards held legacy effects and stays disarmed; current negotiated identity is independent of diagnostic retention.
- D131 (T21b-D4/D7/D9): Shared camera SDK additions and exact ownership/selected-policy fixture migrations preserve prior lifecycle, default, identity, drain and legacy-resume assertions. Separate real caller tests prove the changed opt-in path.
- D132 (T21b-D6): Publish an explicitly correlated active snapshot through atomic owner preparation under current/stopped/reentrancy checks. Preserve no-argument compatibility, and never require legacy ready to publish while disarmed.
- D133 (T21b-D8): Only a compiled control owner may declare implemented configuration support; absent declaration leaves opt-in feature masks zero. Raw STATE reaches control before estimation with before/after-await session fences and explicit result semantics; it does not imply calibrated geometry or authority.

- D134 (REQ-T07a-1, request310aaa1): Keep new transport deadline behavior in network ownership, with exact legacy/new timing characterizations. Existing T21c provides only shared native fixture compatibility first; T07a owns its earlier diagnostic harness migration. Network defaults separate5s connect/handshake/send progress from10s peer silence and short motor leases; unprojected JSON timing fields are not silently treated as active.
- D135 (T21c packaging preflight): Grant exact config/schema.py resource discovery and developer instructions so a wheel validates authoritative bundled schemas outside a checkout. Preserve validation semantics and canonical schema source; packaging cannot depend on repository-relative paths at runtime.

## Accepted T20a decisions (source662ffe6219bd9eea5498a3a3cf8ceb34b004db07; merge54efcba622266b510d8931ffdb13ef689e1374c9)

- D136 (T20a delivery proposal): Deliver one independent bounded JPEG with truthful local acquisition metadata, one stale-buffer retry and no application frame backlog. Adapt from2fps to1 after sustained pressure; restore only after healthy requests.
- D137 (T20a delivery proposal): Keep borrowed metadata/body storage alive through SDK send. Completed late sends count delivered plus lateness; absolute checks cannot preempt SDK calls. Optional single-buffer/on-demand modes are evaluation settings, with unchanged default PSRAM buffering and no thermal claim.
- D138 (T20a cooldown correction): After four short retries, probe every30 seconds until recovery or explicit pause. Bound counters and one timer/request, retain the last complete decoded frame, and cover five-minute outages with actual page tests. Whole-device reboot freshness remains Q007; do not invent boot identity.

## Accepted T04b decisions (source63e9283109111976b57fb4fad5f3fa5e6af98bf5; mergea024aeb86b7a9ea1f810769933aa11d626dd8aae)

- D139 (T04b-D1/D5/D7): Activate through the existing typed runtime callback after correlated durable RESULT and fresh matching raw STATE. Truthful zero-revision preactivation STATE breaks the stopped-evidence dependency cycle without implying calibrated estimation; actual native/host callers now negotiate implemented bits0|1.
- D140 (T04b-D2/D3): Admit4608 exact canonical bytes,32 non-evicting transaction identities per boot and48KiB total native owner storage. Installed20KiBNVS free-entry checks and six-max-update capacity modeling replace assumptions based on wire maximum; excess or exhausted storage fails closed.
- D141 (T04b-D4): Persist exact-byte dual slots and a checksummed atomic selector under the stopped motor barrier, reconcile durable selection before success and recover only verified selected/fallback content. Invalid storage inhibits motion; STOP retires staging without erasing committed configuration. Physical flash behavior remains pending evidence.
- D142 (T04b-D6): Bound host correlation to16 peers,32 retained IDs per peer and8MiB logical charge. Support explicit COMMIT retry, expiry and abort; admit correlated operation failures without disconnecting transport. Completed revision evidence outranks a late local drain failure.
- D143 (T04b-D7): Fence current captured owners across awaited sends and repeated wire identities. Reset cancels activation proof while preserving acquisition history; once raw evidence is observed, expired/reset evidence cannot fall back to legacy freshness. Configuration eligibility never grants authority; negotiated motion remains disarmed until T05a.

- D144 (REQ-T20b-1, request0f13df69): Pass a captured immutable registry association into the HTTP capture collaborator; URL and local camera counters cannot establish robot/boot identity. Define separate host health observations with host monotonic time and explicit unknowns, preserving native camera health. Existing T21c owns the exact document clarification; T20b proves real caller fencing after it lands.

## Accepted T12a decisions (source0b2b50620d6e19e2c1cdd75b42e810689d077136; merge9d30201e43322241e6c7a59084b1041480ff0e3a)

- D145 (T12a-D1): Derive bounded immutable geometry from the bound ConfigSnapshot, separating full sensor quaternion/translation/FOV/grid/range projection from occupancy accumulation. Unknown or absent wire slots never receive nominal centre geometry.
- D146 (T12a-D2): Retain explicitly labelled legacy-unverified no-snapshot replay/adapters for existing compatibility. New configured geometry requires complete calibration and cannot fall back after missing/invalid configuration. Retirement is optional Q010, not a new prerequisite.
- D147 (T12a-D3): Prepare replacement geometry/map/path before atomic configuration publication; staged snapshots remain non-live. Reset preserves bound geometry and reconnect carries maps only for matching active robot/revision/epoch, preventing old rays under a new hash.
- D148 (T12a-D4): The current planar mapper treats base z=0 as the floor, uses calibrated sensor height/rotation, and rejects hits on/below that plane from origins above it. Software projection does not establish terrain, chassis tilt or physical calibration evidence.

- D149 (REQ-T05a-1, requestadd3fe3): Existing T21d provides actual assigned-sequence correlation before writer handoff, structural inert Grant values and authority-to-HEALTH capability dependencies. Assignment is not delivery/authority; preserve frozen wire bytes and default/mask3 behavior. Reuse the existing control feature declaration, with host modes and conservative mode-less remote device grant. Exact host transport exception is serialized by T07b's new T21d dependency; firmware T07a can proceed concurrently.
- D150 (REQ-T05a-2): Grant only additive prior configuration test source-link maintenance when the real arbiter is separately compiled; preserve all configured legacy-motion inhibition assertions and keep new behavior tests in T05a ownership.

- D151 (T21c integration correction1): Extend the exact shared ownership characterization to the approved T21d receipt exception only, checking prior owner completion and T07b serialization. Retain all original negative cases and add specific failure cases; a planned provider need not already be done to validate its ownership metadata. The integrator's new grant caused the one failed test; no product assertion is waived.

## Accepted T21c decisions (source682187134b131278ce6ad28b0cd726fffda9a546; merge4cbb85125a25d3e9c6b50d90708d63ead4655d7a)

- D152 (T21c-D1): Package the existing extracted host plus compatibility wire/launch modules with Hatchling 1.29.0; constrain Python to 3.12 and lock runtime, UI, analysis, test and firmware selections with uv 0.11.3. UI is an explicit empty pip group because Tk 8.6+ belongs to the Python/OS installation. Generated hashed requirements remain compatibility entry points. Keep current imports and canonical JSON runtime while making clean installs repeatable.
- D153 (T21c-D2): Build-time force-inclusion copies the five authoritative schemas unchanged into wheel resources, and includes originals in the sdist. Source/editable validation keeps repository discovery; installed validation uses importlib.resources. Installed capture defaults use the working directory; source defaults remain repository-relative. Wheels must validate offline and write captures without relying on an adjacent checkout or writing into site-packages.
- D154 (T21c-D3): CI pins Python 3.12.13, uv 0.11.3, Node 26.5.0, PlatformIO 6.2.0 and action commit identities; runs all host/loopback tests and all twelve firmware environments with dummy credentials. Keep espressif32 7.0.1 and the reviewed Arduino 2.0.17 artifact, pin SparkFun 1.0.3 exactly. No incidental framework upgrade; Node is a test prerequisite rather than product dependency. Local compilation/simulation is not physical validation, and hosted CI execution remains future until pushed by an authorized user.
- D155 (T21c-D4): REQ-T07a-1 compatibility uses absent RRV2_NETWORK_DEADLINES_VERSION for exact legacy 1500/2000 ms cutoffs, marker1 for 5000 ms send no-progress and fixture-configured 4567 ms independent handshake, and compile-time rejection of unknown markers. Retain every other legacy/negotiated assertion including the 4567 ms deferred policy deadline. Provider passes independently before network behavior lands; no protocol or firmware behavior changes in this card.
- D156 (T21c-D5): REQ-T20b-1 passes immutable Identity or LegacyIdentity into host capture as registry association, explicitly not HTTP authentication; a separate bounded HostCameraHealth uses only host monotonic times, saturating counters and explicit unknowns. Current registry/address generations fence replacement/disconnect even when wire session IDs repeat. Independent HTTP metadata cannot truthfully supply fleet identity or native camera state.
- D157 (T21c-D6): Integration correction1 recognizes only T21d/contracts/host/rrv2/transport/server.py as the approved receipt-provider exception, with T21d→T21c, completed network T06b, and T07b→T21d serialization. T21c/T21d may remain planned/reviewed when validating metadata. Main43b38c6 introduced this exact future grant after the author baseline; generic other-lane/shim rejection and the prior T21b exception remain intact. Twenty-three synthetic cases cover planned/reviewed acceptance and missing, wrong, duplicated or broader grants/dependencies.

- D158 (REQ-T12b-1, requesta127725): Existing T21d supplies inert shared Record/ResetBarrier, optional captured-session JSONL recording and fail-closed configured reset guard. Structural barrier is not stopped evidence; trusted control issues/verifies it, estimation consumes it atomically. Unknown initial/reset snapshots remain None. Preserve unconfigured legacy behavior; typed reconnect explicitly discontinuous without a new carry hook. T12b depends on T21d. This supersedes only earlier owner-local barrier representation, not control ownership of proof.

## Accepted T07a decisions (source4b477d1c912325e481f43e08f2a7349da9b3f21a; mergeb4c244e2979a8910111a8d7478812f9acf6df378)

- D159 (T07a-D1): Firmware uses separate bounded connect, handshake, send-progress and peer-silence timers: network defaults 5000/5000/5000/10000 ms. Connect snapshots the valid matching PolicyConfig.connect_timeout_ms at the attempt; handshake independently snapshots that projection at TCP success. Invalid available projections fail closed. A legacy phase remains alive at its exact millisecond edge and expires one millisecond later; negotiated policy retains its existing exclusive monotonic deadline. Check expiry before readable data, connection readiness or a drained negotiation can advance the phase. Three-second network delays must not resemble motor authority. The existing protocol negotiation remains authoritative and bounded.
- D160 (T07a-D2): Only positive socket send progress renews the send deadline; queue append, coalescing, writable readiness, zero writes and EAGAIN do not. Only complete authenticated current-identity newly sequenced frames renew peer activity; legacy guard rejection, partial/malformed packets and replay do not. An authenticated v2 domain rejection still proves a responsive transport peer and does not grant domain authority. Outbound telemetry and TCP keepalive never renew peer activity or motor leases. Separate transport observation from owner admission, motion freshness and lease expiration without privately parsing v2 payloads.
- D161 (T07a-D3): Supplementary TCP keepalive enables SO_KEEPALIVE and available lwIP seconds-based TCP_KEEPIDLE=5, TCP_KEEPINTVL=2, TCP_KEEPCNT=3; option failures are diagnosed but application deadlines remain authoritative. All millisecond intervals are bounded below half the uint32 clock range and subtraction is wrap safe. A new appended peer_timeout diagnostic preserves existing detail values. Kernel probing assists connection cleanup but cannot prove application activity or motion authority.
- D162 (T07a-D4): JSON write_timeout_ms and transport_idle_ms are not projected into native PolicyConfig, so T07a does not claim they control native send or peer timers. The active connect_timeout_ms is honored. Optional follow-up for the existing contracts owner: define a versioned native projection and validation semantics for independently configurable send-progress and peer-silence intervals, with whole-profile snapshot behavior. Avoid silently treating a 1000 ms JSON write timeout as peer death or changing frozen shared schemas within a firmware network task.

## Accepted T21d decisions (sourced5e070fb05fdb19be7b192d24bd1a564ca72ffcd; merge65a9718cbc29fd110d01ffa2d062f8aed0f48138)

- D163 (T21d-D1): Add the optional synchronous assigned RequestMeta callback after actual policy sealing and before writer handoff; callback rejection consumes the sequence without writing. Correlation must use real wire IDs and precede an early HEALTH response; receipt is never a delivery or authority grant. Captured session fences apply before/after registration.
- D164 (T21d-D2): Cancelled sends after transport sequence reservation fail-close the captured connection, including cancellation during asynchronous sealing before assignment. Policy sealing may not yet have advanced its private sequence, so rollback/reuse or leaving a permanently stale live connection is unsafe. Before reservation cancellation is inert; replacement remains untouched. Delayed assigned drain failure closes only its old writer.
- D165 (T21d-D3): Structural Grant requires an active Revision; authority bit2 requires HEALTH in addition to stamp/config. Existing grant response uses HEALTH; mask7 cannot truthfully offer authority. Optional peer mask7 selects mask3, required authority fails. Native/Python fixture migrations retain frozen bytes, mode0 and configuration-only behavior. Existing control feature declaration may expand to mask15 only after T05a implements its owner behavior.
- D166 (T21d-D4): ResetBarrier is an inert ID/revision record; trusted control validation proves issued/current/stopped state, and estimator consumes only after successful atomic commit. No invented Estimate exists before observations or after reset. Absent proof fails NOT_READY; runtime legacy reset rejects active configured origins before map/odom/query mutation while preserving unconfigured/staged cancellation. T05a/T12b own actual issuer/algorithm.
- D167 (T21d-D5): Bind optional immutable Record sinks to captured session owners and preserve complete original identity/Stamp/revision/reset fields in JSONL, payload/hash hex. Wrong/replaced/disconnected identity cannot append. Existing synchronous successful write/flush is not fsync durability or a nonblocking worker. Owner redaction is required; no reconnect carry/time continuity hook is introduced.
- D168 (T21d-D6): Preserve shared foundation legacy assertions and explicitly migrate only authority dependency masks; add synthetic native declarations 0/3/15 across modes0/1/2. Actual opted-in caller reachability is demonstrated without advertising unimplemented production authority or changing app wiring. Existing reconnect/PWM/duplicate and staged configuration reset policies remain characterized.
- D169 (T21d-D7): Supply native protocol::ResetBarrier alongside Python, with the same nonzero U64 ID and fixed-width Revision including unconfigured zero values. Existing control begin/finish-reset and local-grid reset contracts share one vocabulary; no native owner should invent a private barrier or infer stopped proof. Cross-language minimum/maximum/zero vectors cover the structural boundary.
- D170 (T21d-D8): Scope D2 cancellation fail-close strictly to callers opting into assigned receipts; preserve omitted-callback cancellation behavior. This provider adds correlation semantics without changing existing callers. A broader legacy cancellation cleanup, if desired, belongs to later transport policy work (optional T07b consideration). Both paths are characterized under a suspended async seal.

## Accepted T20b decisions (source087f6aa7d7c1502bb1c59d143818e85efde0f9db; merge57b8afdbc8010752dfa600d03867133bca566287)

- D171 (T20b-D1): Pass known immutable registry identity explicitly into the HTTP capture collaborator; require contract clarification before implementation. URL and standalone camera headers do not establish robot/session/boot identity. Returned identity is host association only, never authentication of HTTP contents. Retire/fence old address generations before publication, retain truthful LegacyIdentity when boot is unknown.
- D172 (T20b-D2): Keep host camera health separate from native physical state, and activate the runtime worker/viewer only through explicit validated camera-owned options. Existing RuntimePorts lifecycle and current registry snapshot suffice without shared wiring; loopback-only viewer and inert defaults preserve legacy startup. Host health cannot infer powered/detected/thermal state from HTTP.
- D173 (T20b-D3): Independent primitives use one deadline and declared-length body read, bounded baseline JPEG framing/dimension checks, and one cache plus one latest-only slot per admitted subscriber. Reject incomplete responses before publication, keep dependency footprint unchanged, and count whole-frame replacement without capture work or history queues. Structural validation is not entropy decoding; a viewer must decode before display.
- D174 (T20b-D4): Activate through validated camera-owned environment/options and existing RuntimePorts only; serve a bounded read-only loopback viewer and capture only on subscriber demand. Avoid shared composition edits or unsolicited HTTP work; current registry IP replaces legacy profile URL while LegacyIdentity retains unknown boot.
- D175 (T20b-D5): Every inline registry replacement allocates a nonreused host generation, including equal timestamps/IDs/addresses. Cancel and retire in the same per-robot loop; invalidate over-cap/unreadable registry evidence. Receipt time is not a generation token. Old disconnects/completions must not override current associations, and cancel-before-first-turn must not strand the worker.
- D176 (T20b-D6): Use completion-based 1fps default, at most2fps configured, one deadline/body, and independent1/2/4/8/30-second retries; latest-only consumers and saturating loss/capture counters. Multiple viewers cannot multiply robot capture work. No indefinite retry queues, partial-image publication or clock/thermal inference. Bounded lifetime inventory rejects new IDs when full instead of evicting live ownership.
- D177 (T20b-D7): Decode before display, retain last good image across failures, and continue bounded30-second probes through five-minute outages. Use a separate random viewer-instance ID solely for host restart cursor recovery. Page epochs fence pause/selection callbacks; a host process lifetime is not a device boot identity. Q007 remains explicit for standalone device metadata.
- D178 (T20b-D8): Keep HTTP serving/page assets in the camera domain and the explicit browser launcher in clients.camera. The first full author gate correctly rejected domain-to-client imports; local layering was corrected while retaining both shared headless/import assertions unchanged. Automatic roster selection also clears the previous robot cursor.

## Accepted T21e decisions (source16f95aeb43e00d83393af982eb0e9dbf368852c1; merge3d981c638629e078f7f6c67fc04f7b86ea6c5270)

- D179 (T21e-D1): Add a separate fake-time FaultLink for complete immutable public Frame envelopes, with private seeded RNG per direction, FIFO delay/jitter/whole-frame bandwidth, loss, directional half-open swallowing and one delayed exact ACK replay. Charge replay copies atomically against fixed frame/byte caps; fail closed on exhaustion/time overflow and retain no unbounded trace. Reusable deterministic application faults must not claim to reproduce TCP packet retransmission or physical radio behavior.
- D180 (T21e-D2): Keep the baseline SimRobot untouched. Provide a separate stopped-only ProtocolPeer that starts with exact v1 HELLO and optionally negotiates only implemented acquisition-stamp bit0. Use public codecs/offer selection; never advertise persistence, authority or motion. Explicit synthetic boot remains stable across fresh sessions and per-boot acquisition counters persist. Bounded reconnect scripts start no I/O. Negotiated fault testing must not fabricate configuration/authority or change the existing kinematic simulator.
- D181 (T21e-D3): Loopback-only FaultProxy is inert until explicit start, caps persistent connections16 and directional queues, validates envelope bounds before body reads, uses independent pumps and bounded connect/drain waits, and awaits all owned cleanup. One lifecycle lock serializes startup with shutdown; concurrent close callers join one cleanup task. Stop accepting, close clients, then await listener closure; shield cleanup from the EOF/cancel race. Fake-time guarantees belong to FaultLink; OS loopback timing is not deterministic. Tests reproduced pending-start/close and accepted-callback scheduling edges rather than assuming task cancellation closes streams.

- D182 (REQ-T07b-1/-2, requestbb308a2): Reuse accepted contracts T21d for supplemental M1 with preserved original dependency baseline and independent new gates; keep T07b blocked/quiescent. Approve capability-gated transport-only heartbeat (v2bit9/legacyHELLO bit5, canonical poststartup WELCOME) and exact generous deadline fixture migration, never infer authority/readiness/freshness from liveness. Legacy consumer remains network-owned; unsupported old peers are never probed.
- D183 (REQ-T07b-3): Add T05a as T07b dependency for a control-owned operation-timeout fault without declaring peer death; short motion validity remains. Quiesce T05a before amending its acceptance. No pending timestamp/STATE fabrication or transport-owned control mutation.

## Accepted T20c decisions (sourceba43099110e7f310d29ff6b3ae1f413d5d83722e; merge3806e4bf0d49decdd58e7275bb5f5e234c47d66d)

- D184 (T20c-D1): Qualify client-side interrupted HTTP observation separately from driver recovery: alternate closing after the first response byte and after a bounded part of a declared JPEG body, then require a complete strictly newer JPEG within a finite probe budget. A missed injection is not exercised, exhausted probes fail within that window, and failed baseline prevents a full HTTP pass. A partial-body frame ID is a freshness floor but never a boot/authentication assertion. Fake EOF confirmation proves client cleanup and accurate reporting; it cannot prove when a physical SDK returned a frame or why a sensor failed.
- D185 (T20c-D2): Keep physical qualification pending in every automated artifact. Sustain1/2fps request pacing without overlap/catch-up; record host monotonic/UTC times, capture metadata and explicitly labelled process lifetime RSS high-water. External CSV/matrix evidence must supply temperature, current, voltage and device free/minimum heap; never derive them from JPEG success or host RSS. All96 matrix cases start with null measurement/build/setting evidence. Existing capture/health HTTP exposes no numeric physical/heap telemetry, and alternate size/quality/buffer settings require human-applied evidence rather than silent tool configuration.
- D186 (T20c-D3): Tooling is inert on import, uses only explicit GET capture requests, refuses non-loopback by default and requires a human-selected physical mode for external numeric addresses. JSONL is streamed/flushed, exclusive-create prevents evidence overwrite, finite request/retry budgets bound work, and error/cancellation always retires the socket. Fast pacing bypass is loopback-only. Repeated fake interruptions must be automatable without operating robots, changing network settings, fabricating identity or hiding incomplete reports.

- D187 (REQ-T05a-3, request3f95df1): Existing T21d M1 supplies native policy-owned selected_features metadata on FeatureRequest, overwritten after dispatch admission. It lets STOP replies select HEALTH without guessing from a prior grant. Default-zero direct context, frozen wire bytes and callback signature remain; selected capability proves no authority or stopped state. T05a remains blocked until independently accepted provider and real owner subset tests.

- D188 (REQ-T12b-2, request5c2757c): Runtime treats only estimator/mapping Sample NOT_READY as nonfatal receipt, preserving domain rejection and no fabricated estimate/projection success; control errors/fences remain unchanged. Existing T21d M1 owns that provider and the exact version-aware six inert-snapshot assertions, serialized after accepted T04b and before retained T05a/T12b resume. A missing pose/history is not a dead transport.

## Accepted T21d M1 decisions (source1d1fe08f7c391b7f68f84fdbbcb703a08dbe508a; mergeef55489b4c1b3e677031f4752ea5b5318df9b4ff)

- D189 (T21d-M1-D1): Independent v2 keepalive bit9 and reserved legacy HELLO bit5 use capability-gated canonical post-startup WELCOME, without new payload/opcode. Native v2 ACKs without control/STOP/authority; native legacy advertisement and consumption remain T07b. First WELCOME and capability-off behavior remain unchanged.
- D190 (T21d-M1-D2): Heartbeat construction reserves one pending5s correlation and eight retired ACK sequences, returns credential placeholders for the normal single encode/seal path, and starts no timer. Late ACKs cannot restart welcome/config or clear newer correlation; cancellation never reuses sequences. Captured generation fencing and cadence remain transport responsibilities.
- D191 (T21d-M1-D3): Old hosts remain subject to native10s idle expiry because they do not send new heartbeat. Shared deadline fixtures accept exact absent/0 legacy versus version1 generous values and reject unknown versions; no sustained old-host interoperability or motion-timeout relaxation is claimed.
- D192 (T21d-M1-D4): Append default-zero native-only selected_features to FeatureRequest; admitted policy dispatch overwrites a bounded copy from its selected mask. STOP before any grant gets ACK only for masks0/3 and may add correlated HEALTH for15. Context proves no authority/stopped state; wire bytes, RequestMeta and callback signatures remain unchanged, with no native binary-layout ABI claim.
- D193 (T21d-M1-D5): Only estimator/mapping Sample NOT_READY becomes nonfatal runtime receipt. Missing initial pose/history does not prove a dead peer. No Estimate, projection success or readiness is fabricated; control errors, malformed/stale/failed results and captured-session fences retain their existing semantics.
- D194 (T21d-M1-D6): The exact six activation snapshot assertions distinguish absent/0 inert None from lifecycle version1 current frozen first-anchor STATE Estimate. Require matching identity/revision/acquisition, zero pose/velocity and nonzero origin; reject unknown versions. Preserve all transaction/motion/source-link assertions and independently test both fixture branches.
- D195 (T21d-M1-D7): Migrate exactly two older direct-routing expected NOT_READY receipts to Ok(None), preserving actual domain errors, callback order and all control/fence assertions. The new actual-transport failure matrix verifies that only the approved Sample absence cases keep the link alive.

## Accepted T16a decisions (source 8100528645f638e16a6ade6416ede19fa60ee798; merge 40d5d549d89c23729672fdbd9262582b883a9a16)

- D196 (T16a-D1): Use immutable contract-shaped navigation Goal/Zone values and an explicit bounded single-owner catalog. Existing Estimate/Readiness/MapQueryPort remain shared; navigation owns no transport, mutable map or automatic runtime activation.
- D197 (T16a-D2): Persist latest revisions for at most 64 non-evicting goal IDs, 32 zones and 128 KiB JSON. Equal retries are idempotent, changed equal revisions conflict and older revisions are stale. Atomic replace plus file/directory fsync; ambiguous post-replace failure fences until reopen. Selection and localization never autoresume; explicit synchronous persistence belongs outside network callbacks.
- D198 (T16a-D3/D6): Active calibrated matching configuration, ready current Estimate and fresh receipt are necessary but insufficient. Require an explicit conservative acquisition-age provider including boot-scoped conversion uncertainty and transport delay; absence stays NOT_READY. This supersedes the initial inference from Stamp uncertainty. Admit only the exact robot/odometry-epoch frame until an approved public transform provider exists; no guessed identity transform or alignment.
- D199 (T16a-D4): Check conservative footprint, margin and covariance-inflated bounding regions for pose, goal tolerance and all critical zones. Critical priority is deterministic but cannot waive vetoes; unknown endpoints default deny, explicit allow is possible, critical zones always deny unknown. Bound readiness work to 34 regions/65536 cells, each at most 256x256. Admission is not a route, reservation or physical safety proof.
- D200 (T16a-D5): Keep explicit immutable readiness policy options navigation-owned, honor configured footprint/margin/STATE freshness and cap freshness at 350 ms. Fake map and timing collaborators remain local tests; existing runtime is not claimed ready. No shared schema redesign is needed for this card.
- D201 (T16a-D7): Compare acquisition IDs only within fixed STATE/IMU replay slots, and separately require advancing boot-scoped acquired_us for publication. Retained exact replay is idempotent without republication; equal cross-stream time is conservatively stale. Unknown time invalidates readiness; a new odometry epoch fences prior origins even before usable timing. This corrects the reviewed global-counter ordering defect without importing unmerged estimator code.

## Accepted T12b decisions (source 58657f0f29b5fc269480f914b9b01a845563ad10; merge ac49b7959a3ee301be389913c4217303d47ab7df)

- D202 (T12b-D1/D5): Preserve original device acquisition and host receipt fields through public Sample/Estimate/Record values. Typed time never derives from header uptime; the explicit legacy adapter extends only serialization millis using half-range ordering and remains uncertain. Snapshot is unavailable before the first STATE.
- D203 (T12b-D2): Reset/activation needs a current unused structural barrier plus a trusted synchronous control proof. Preallocate, validate and commit atomically; absence or malformed/failed/awaitable proof rejects without changing prior pose, anchors, configuration or consumed IDs. A new origin has no fabricated Estimate until fresh observation.
- D204 (T12b-D3/D4/D6): Use explicit boot/connection discontinuity and process-monotonic U64 odometry epochs with a recorded UUID namespace; no reconnect carry hook or cross-host/capture continuity inference. Bound source identities64, replay observations128/64KiB and consumed barriers128. Exhaustion rejects; exact source/stream/acquisition loss intervals remain recorded.
- D205 (T12b-D7): Valid local STATE/IMU anchors can become relatively ready while survey/world alignment remains unknown. Acquisition loss, a STATE interval over500ms or implausible encoder displacement reanchors without integrating that displacement and remains uncertain. Mapping refuses further projection across unknown displacement until a distinct origin; map corrections never feed odometry increments.
- D206 (T12b-D7): Retain at most128 acquisition-time poses and interpolate only within matching identity/revision/epoch and250ms spans. Never extrapolate, clamp endpoints or bridge gaps. REP-105-style parent-from-child frame values retain explicit unknown world_from_map and immutable calibrated sensor transforms.
- D207 (T12b-D8/D10): Consume accepted M1 nonfatal Sample NOT_READY receipt without relabeling domain errors. Initial IMU, missing/out-of-history ToF and later valid observations share one real connection. Local relative readiness is not clock alignment, bounded acquisition age, world alignment, control readiness or authorization; Q012 remains required before navigation activation.
- D208 (T12b-D9): Changed configuration and successful reset preallocate replacement geometry/state, then clear typed frames/history/generation/observations/alignment loss atomically. Retain a single retired-epoch floor so clearing metadata cannot reopen stale frame publication. Same-object configuration is a no-op; failed preflight preserves every prior pointer and trajectory.
- D209 (T12b-D3/D5): Record immutable owner observations through the accepted captured-session sink, preserving original stamps/revisions and explicit namespace/loss/unknown-motion fields. Current JSONL result reflects synchronous write/flush only; no fsync, asynchronous storage or physical validation claim.

- D210 (REQ-T05a-4, request00945f8): Reuse existing T21d M2 for exact old/new ACK-timeout characterization selected by the real ControlState fault-field declaration. Preserve timing/STOP/reason assertions and independently test both outcomes; no production marker or behavior change. T05a waits accepted provider rather than restoring the explicitly removed disconnect behavior.

- D211 (accepted T21d-M2-D1; source 3e2d4cbadfe24eb585515205a79be27e72683df4, merge 244f8fb31bce00596f2bbeba49317b8f993035f0): Select the exact ACK-timeout characterization from the actual ControlState dataclass acknowledgment_fault declaration, never its instance value. Absence retains the original closed-link/reason assertion; present bool/False/no-factory requires open writer, true latch and faulted control/session/goal with the same reason. Seventeen independent branch/declaration cases prevent a permissive fallback. Product behavior, cadence, freshness/ACK thresholds and one-STOP assertions remain unchanged.

## Accepted T05a decisions (source 8311cd65e00f56c7696eaafd574693335ec31bb2; merge 62da0a362c659894ece1cb040adff2671308f698)

- D212 (T05a-D2/D8): Keep explicit host manual/waypoint/explore/calibration owner state; takeover pauses intent and requires stopped proof then a new grant. Frozen mode-less wire grants remain native remote/manual. No implicit resume; local autonomy/safety remain later owner work.
- D213 (T05a-D5): Serialize native authority, targets, expiry and reset proof under the existing motor mutex with complete nullable hooks bound before configuration recovery. Missing/incomplete binding fails closed; committed configuration inhibits legacy/raw/single-wheel motion. No private test fallback.
- D214 (T05a-D6): Use non-reused native grant epochs, one owner and leases/freshness capped at350ms and any stricter active configuration. Clear eight-STATE eligibility on STOP/config/reset/new acquisition. Renewal never extends an existing target lease; faults invalidate authority.
- D215 (T05a-D1/D7): Bound host authority to16 captured peers and one pending operation each. Only actual assigned RequestMeta-correlated current control HEALTH proves grants/renewals; ACK/drain/liveness does not. Conservative expiry begins at assignment.
- D216 (T05a-D9): Native stopped proof checks actual targets/outputs under lock; host proof needs correlated stopped HEALTH followed by fresh matching zero-output raw STATE. Non-reused barriers are current and single-use. This is software evidence, not physical stopping validation.
- D217 (T05a-D4/D10): Advertise control mask15 only with the implemented authority/motion/HEALTH dispatch. Preserve mode0 and explicit legacy compatibility. Configured motion uses drive_speed without uncalibrated PWM fallback; prior source-link fixtures change additively only.
- D218 (T05a-D11): Local350ms authority timeout invalidates authority without internally cancelling an assigned transport send. Bound16 retained sends and16 coalesced priority STOPs globally, one each per peer. Explicit caller cancellation preserves provider fail-close; captured generation fences delayed callbacks.
- D219 (T05a-D12; REQ-T07b-3): Legacy ACK age>1.5s faults/pauses the captured generation once with one bounded halt, inhibits further movement, and does not close the link. Late ACK retires only its operation; no readiness/config/resume/timestamp/lease refresh. Transport owns peer expiry.
- D220 (T05a-D13/D14/D15): Admitted selected_features gates optional native STOP HEALTH: masks0/3 ACK only,15 correlated HEALTH even before grant. Ordinary host STOP is available before active configuration/owner binding; ACK proves acknowledgment only. Reset/takeover requires distinct bounded stopped-proof correlation, never promotion of an ordinary pending STOP.
- D221 (T05a-D16): Typed halt/stop local TIMEOUT returns a control fault without the generic connection-close adapter. Captured handle identity prevents old halt from mutating a replacement, including reused wire IDs. No motion freshness or lease extension.


- D222 (REQ-T07b-4/-5, request9aac6513): Serialize legacy runtime before sequence reservation through a public transport slot; keep peer liveness separate from sticky unknown localization after a forward legacy encoder gap. Existing T21d M3 supplies composition, T12b M1 supplies estimator and exact temporary control-quality consumers. Preserve strict invalid-data checks, raw telemetry and motion bounds; no error-message matching or fabricated pose.
- D223 (REQ-T05b-1/-2, request85f12c8b): Use exact independently tested old/new shared fixture expectations and truthful bool/TTL demand aggregation. T07b owns a detached active-session Identity plus non-reused native generation query; T05b consumes only after acceptance. T05a→T12b→T07b→T05b serializes temporary ownership with no new cards.

- D224 (T21d M3 scope clarification, existing runtime/server.py ownership): Unknown-displacement visibility includes the public snapshot record: only exact owner legacy_motion_unknown=True emits pose=None, goal_error_m=None and odometry_status='unknown-displacement'. Absent/false preserves exact existing shape. This is the existing quality-provider scope, not a new navigation/UI behavior or path grant; an old pose must not appear as current valid localization.

- D225 (REQ-T21d-M3-2, checkpoint5b9f27b7): Migrate the exact ownership characterization for the authoritative three-file T12b control-quality exception, requiring its explicit serialized provider/successor chain and independent negative cases. The old test rejected valid new planning metadata; no generic cross-lane permission or product failure is waived.


## Accepted T21d M3 decisions (source7617822a9909c3077ac690cb15ba0a33518792cc; mergea368dc59bf6d1c9ab6f3a6becaaf1251169cd076)

- D226 (M3-D1): Enter public command_slot before actual legacy sequence reservation, retaining it through pending/record/frame/write. The compatibility provider is inert; bounded captured-session serialization remains T07b. Never reconstruct already recorded sequences after asynchronous sealing.
- D227 (M3-D2): Select exactly three shared control migrations from the real asynchronous set_demand declaration. Absent retains exact legacy assertions; malformed presence fails. Independent tests enforce per-profile defaults, bounded missing-center rejection and atomic moving/in-flight reset rejection; explicit config overrides and unrelated assertions remain.
- D228 (M3-D3): Aggregate up to8 host consumers into existing SENSORS bool/U16 TTL with unrelated fields zero; on1..5000ms/off0, no invented consumer/rate encoding. Owner admission handles rate/TTL; native local/remote/USB contributions remain independent. Current-session generation query is network-owned; SDK false/unchanged fakes and native/Python bytes are independently verified.
- D229 (M3-D4): Optional synchronous legacy observation/quality/inheritance ports separate raw telemetry receipt from localization. Only declared NOT_READY with exact unknown=True is nonfatal; malformed/other errors remain failures. Carry negative quality before reconnect intent; no ready masking or fabricated pose/time. T12b supplies sticky detection and control gating.
- D230 (M3-D5): Prepare both legacy reset owners before mutation; reject partial/async commit shapes and recheck captured session plus required stopped evidence after preparation. Trusted commits are synchronous/non-failing/non-reentrant; no rollback promise for violating commits. Absent ports and active configured reset guard retain prior semantics; broader moving reset policy remains T05b.
- D231 (M3-D6): Unknown-only records/snapshots expose pose=None and unknown-displacement status, with snapshot goal_error_m=None. Preserve exact absent/false shape; last-known pose must not masquerade as current localized data.
- D232 (M3-D7): Permit only exact T12b mapping-card mission.py/handles.py/state.py grants with unique done-control T05a and the explicit T05a→T12b→T07b→T05b chain. Twenty-five synthetic cases reject broad/extra/shim/missing/duplicate/wrong-lane or substring dependencies. No generic ownership exception.

## Accepted T12b M1 decisions (source690848bb1458daa49c1152ec908d95bed8309740; merge22d8a4f2d123b02367b34d87701017e7bb45a6f1)

- D233 (T12b-M1-D1): Only calibrated legacy encoder observations with valid forward uint32 half-range intervals above2s recover as unknown displacement. Validate plausible counts before reanchoring, freeze pose/step counters and discard yaw continuity. Direct Odometry.update remains strict; typed500ms and uncalibrated/no-encoder timestamp behavior are unchanged.
- D234 (T12b-M1-D2): Carry sticky negative localization across reconnect. Preallocate estimator/map reset replacements together under current/fresh/stopped evidence; reset stays unknown until an actual advancing encoder anchor. Fresh telemetry/configuration/IMU alone cannot restore localization; direct MappingState.reset retains its historical in-place trajectory clearing.
- D235 (T12b-M1-D3): Gate pose-dependent admissions, loops and delayed continuations with explicit quality and captured control/token generations. One best-effort STOP faults active pose motion and clears auto-resume intent while raw telemetry and transport stay available. Initial None is a real captured token, distinct from omitted argument; group operations retain every selected generation across earlier awaits.
- D236 (T12b-M1-D4): Localization hold does not suppress independent ACK expiry or issue a second STOP. Captured timeout cleanup cannot target a replacement. A scheduled wrapper retains its original token while preserving the two-argument resume adapter and stateless motion validation; actual entrypoints perform current-generation checks. All reviewed races have real-runtime regressions.

- D237 (REQ-T07b-6, checkpointc541b09a): Reuse T21d M4 for the exact two shared expectation migrations required by accepted whole-command serialization and5s writes. Preserve absent/0 legacy behavior and independently test strict version1/invalid declarations; never restore old200ms or concurrent-before-drain behavior in product code. No global wait relaxation or unrelated fixture change.

## Accepted T21d M4 decisions (source08c87c9c9e2ee468dc1f9b613394d03185c99194; mergef96dbea4d0f596c4474b4e77d0cf59d8f7725c52)

- D238 (T21d-M4-D1): Select only the two requested shared expectations with exact integer HOST_DEADLINES_VERSION absent/0 versus1; malformed declarations fail. Independent synthetic cases exercise both branches and reject premature receipt/write/reservation, incorrect identity/sequence, finished contenders and early/unbounded closure or startup-barrier release. No unmerged implementation dependency or production marker change.
- D239 (T21d-M4-D2): Serialized blocked drain exposes exactly one assignment/frame/transport sequence; all operations remain pending until release, then three consecutive real wire sequences/identities complete under a bound. Stalled upgrade stays open/disarmed/deferred at3s and closes after5s within7s without drain release. Global waits, negotiation/motion limits and production code are unchanged; T07b supplies and tests actual behavior.

- D240 (REQ-T07b-7, checkpoint23f71ace): Assign exact shared HELLO and legacy ACK expectations to existing T21d M5. Strict native KEEPALIVE version absent/0 versus1 preserves old masks and adds only accepted bit5; strict host deadline version selects bounded whole-command/10s idle expectations. Do not suppress implemented capability or weaken motion bounds for old fixtures. Provider must independently test both branches before consumer resumes.

## Accepted T21d M5 decisions (sourcef95199f9e1867664ea51e63c902df0c26005fe79; merge72270ec9bd961fec08e4cd2f2bb974c5296afa93)

- D241 (T21d-M5-D1): Exact native HELLO assertions use a test-only local header selecting absent/0 old mask versus1 plus shared KEEPALIVE_CAPABILITY. Local inclusion preserves copied-prefix harnesses; independent compile cases reject unknown markers and preserve upgrade/camera bits. Actual advertisement remains T07b.
- D242 (T21d-M5-D2): The one legacy ACK fixture selects existing strict HOST_DEADLINES_VERSION. Version1 requires unreserved STOP during blocked CONFIG, one STOP after release, unchanged original timestamp, exact late-ACK retirement and sticky fault/no resume. Local idle checks require3s survival and10–12s closure. Original three-frame assertion is before disconnect; later safety STOP remains valid. No global timing or production change.

- D243 (T08a pre-assignment compatibility audit): Grant only existing network diagnostics/liveness harness retry assertions to their serial network successor. Seeded retry behavior replaces historical exact2s expectations while retaining all diagnostic, identity, STOP and deadline checks. Shared foundation timing assumptions remain contracts-owned and require concrete failure before amendment; no speculative SDK/provider change.

## Accepted T07b decisions (source58b38f7c05c34a110f9131718f55bee1d31478ed; mergef62119dbe6be09b6838ff113b89fc8aef98b8b87)

- D244 (T07b-D9/D12): Host HELLO/write defaults5s, idle10s, heartbeat1s; validated config may tighten bounds. Whole-command wait and operation budgets remain distinct; initial public-context negotiation deadline survives drain and gates later actions. Fragmented reads survive1s polls. Motion/STATE freshness and estimator gap limits remain unchanged.
- D245 (T07b-D10/D15): Per-captured-session whole-command admission bounds owner/waiters to8 and precedes reservation, pending records and sealing. Separate preparation releases on first handoff so received HEALTH/receipts can progress while drain holds the slot. Reader pins prevent slot replacement; nested callbacks with later preconstructed sends return BUSY before reservation under bounded callback time, preserving inline action order. Terminal deliveries can await replies. No private sequence rollback or unbounded queue.
- D246 (T07b-D11/D14): Immutable receipt freshness is separate for link, STATE, IMU and three ToF sensors, captured by identity/generation. Validated authenticated receipt establishes link proof before reply drain; owner/stream/diagnostic admission stays after successful dispatch. Malformed/replayed/replaced traffic cannot refresh proof. Public56-byte typed prefix and stream reset on v2 adoption prevent fabricated sensor/boot provenance. Receipt never proves acquisition age or localization.
- D247 (T07b-D9/D16): Capability-selected heartbeat has one scheduled task plus shared bounded pending/retired correlation, no catch-up backlog, unsupported probes or motion/demand renewal. Native legacy canonical post-WELCOME heartbeat advertises truthful bit5 and marker1; initial WELCOME remains unchanged. Old hosts may still reach native10s silence expiry. Public current-session query exposes only detached active-v2 identity/nonzero nonreused boot-process generation; false leaves outputs unchanged and exhaustion fails closed.
- D248 (T07b-D12): Captured timeout diagnostics preserve reason3 through total negotiation and write expiry; EOF5 and write failure8 remain distinct, redacted and fenced from replacement. Diagnostic ring fetching belongs to T09a. Optional omitted-receipt cancellation cleanup Q011 remains deferred with compatibility preserved.

- D249 (REQ-T08a-1/-2, checkpointd7ceb341): Existing contracts M6 adds only the pinned SDK public disconnect fake, required to test cancel-before-new-radio-attempt without credential erase/radio-off. Serial network owner gains only reconnect identity setup/assertions in its prior native query test; adjacent session IDs change while nonadjacent repeated wire IDs still require independent generations. No new card, protocol change or weakened safety/heartbeat assertion.

- D250 (REQ-T05b-3, checkpointc25d7f74): Grant the serialized control successor exactly two prior localization-test reset branches plus strict old/new declaration checks. Pending motion preflight must reject reset atomically; release rejects the old continuation before later stopped reset/new anchor restores localization. Preserve all other sticky-quality, generation, recovery and no-motion assertions. T12b is done and a transitive prerequisite; no concurrent mapping owner or new card.

- D251 (T21d-M6-D1, source34718377ccf2b2f4fb8b075857e5895cbf9cf10b, merge5d1d9bd5e52043e348e1bd978ffa8bbda16ac36f): Add an inert shared public WiFi disconnect(bool=false,bool=false) fake only. Tests pin exact return/member signature, default and false/false calls, unchanged legacy fake state/callbacks, and owner-local failure instrumentation. Real cancellation/order/no-erase/no-radio-off proof belongs T08a; no physical behavior is inferred from compilation.

## Accepted T08a decisions (source4e7aaabb7621407fbd47eff2bf1b3188f03d2437; merge7fd046923766c6e2c631ed15ecd417fb46bc1172)

- D252 (T08a-D1/D4/D5): One application-owned recurring radio schedule, fixed10s association/IP window containing the pinned SDK one-time bootstrap; events never extend it. Equal jitter spans half through full ceilings1,2,4,8,16,30s, then caps30s; draw once per failure with wrap-safe deadlines. Physical SDK timing remains unvalidated.
- D253 (T08a-D2/D5/D6): Cancel false/false at radio expiry and before next application begin; failed cancellation never starts a new attempt. TCP-only failures never manipulate radio. IP recovery resets only radio backoff and permits immediate TCP retry; authenticated completed session alone resets TCP exponent. Retire generation/STOP/close before replacement; repeated disconnected STOP never postpones retry.
- D254 (T08a-D3/D7): Boot identity stays process-scoped; reconnect session IDs are nonzero and differ from the immediately previous one even with random collision/wrap. Nonadjacent repeated wire identity still has a newer nonreused connection generation. Seeded separate-process tests prove implementation behavior, not physical entropy uniqueness.
- D255 (T08a-D8): Retain redacted radio timeout/cancel-failure events with source1/reason3 or8 and original boot identity; extend only owned Detail validation and preserve invalid-enum rejection. Operator replay remains T09a.

## Accepted T05b decisions (source93fd7bfa75d24b01327ca053478adf95a1765e7a; merge168c5a76813e5de9042e0f4376ee00f9c73ef58f)

- D256 (T05b-D3/D4/D8/D10): Separate mission and independent acquisition demand. Host bounds8 finite consumers per16 captured peers, one projection/expiry task; native bounds8 local consumers plus one active-v2 identity/generation remote aggregate, independent of USB/legacy inputs and motor STOP. No bus work in admission or new scheduling/thread-safety claim.
- D257 (T05b-D9): Host TTL is a local monotonic deadline; native relative TTL begins at admission, capped5000ms. Reject expired queued on requests at assignment; local expiry projects off. Legacy has no wire TTL. Successful submission is not admission/physical sampling, and failed off delivery cannot imply synchronized expiry.
- D258 (T05b-D11 supersedes D5/D10 host-rate proposal): Desired/staged/active control config is not applied acquisition-rate evidence. Nonzero host minimum rates return NOT_READY; native local requests validate live owner rate. Zero-minimum collection remains available without throughput claims. Empty aggregate preserves1s ToF idle debounce/250ms IMU idle period.
- D259 (T05b-D12): Keep expiry reconciliation in one captured task through transient admission/send failure with50ms→1s capped retry. Preserve explicit uncertainty at bounded memory/rate, clear on successful submission, retire empty books and fence replacement/close. New short leases reset old backoff so expiry is not lost.
- D260 (T05b-D1/D6/D7/D13): Reject moving/exploring, pending motion/config/STOP and in-flight motion preflight before origin mutation. Pending independent WELCOME/SENSORS alone is not motion; configured reset proof remains mandatory. STOP invalidates delayed admission tokens; failed reset cannot invalidate config first. Exact serialized localization test migration preserves all other quality/race proofs.
- D261 (T05b-D2/D7/D13): Resolve default exploration layout per robot; explicit caller override stays shared intentionally. Keep demand API in an explicit header so legacy sensor-service consumers acquire no hardware timer dependency. Actual takeover/ACK-only rejection tests retain independent mapping demand without manufacturing stopped proof.

- D262 (REQ-T08b-1, checkpointfd8c318b): Existing T21d M7 provides exact candidate-safe runtime hooks, optional immutable owner notifications, retained-generation cleanup query and strict reconnect fixture migration. Minimum recovery creates fresh owners and preserves negative gap evidence; boot agreement alone grants no positive continuity. Network T08b must complete predecessor owner cleanup exactly once before atomic successor publication, preventing same-wire-ID authority retirement races. Retirement is irreversible; failure afterward closes candidate and keeps bounded unfinished cleanup reserved, never resurrects or publishes around it.

## Accepted T11a decisions (source85fa1ac4f2d55629377597daf820921d0a37ec3e; merge8ea72e1f9e009ab9ea57a566e10dc997b78a3fe6)

- D263 (T11a-D1): Pure fixed-storage exploration accepts reduced ranges, sensor ages, pose, monotonic microseconds and explicit cliff verdict, returning desired velocity only. Acquisition, calibration, authority and motor activation remain separate owners; host Explorer is unchanged.
- D264 (T11a-D2): Portable xorshift32 with explicit nonzero seed0 substitute supplies bounded deterministic restart/replay. Host oracle injects identical draws; this is neither Python default RNG equivalence nor security/entropy evidence.
- D265 (T11a-D3): Preserve host valid-input transitions and limits, including4s reverse,8s boxed-in turn and2s no-floor stop. Invalid/nonfinite/backward-clock/stale inputs latch stopped until explicit restart. No-target4000mm is an algorithm convention, never proof of free space; physical floor reliability remains unvalidated.
- D266 (T11a-D4): Compile the actual kernel in all firmware variants and execute native sanitizer/replay tests without production activation. T11b/T11c must supply coherent acquisition evidence and authority/safety supervision before any motor integration.

## Accepted T21d M7 decisions (sourceaa60d3ca5dc12f9bec950b0de257cf432d88e0c5; mergea98967ebd51fae8b85f3c8acb2ac0785b33b1828)

- D267 (T21d-M7-D1): Freeze exact bounded1024-byte recovery evidence with explicit legacy/v2 identity and monotonic host generation/receipt. Check available predecessor full public identity; unpublished/historical evidence remains network-attested. Same boot, uptime and receipt prove no positive motion/localization continuity.
- D268 (T21d-M7-D2): Optional candidate preparation creates fresh distinct owners with no active configuration/intent and inherits only actual sticky negative-gap evidence. Legacy preparation remains untouched until consumer migration. Capture estimator before synchronous typed notifications, fence callbacks by current identity/generation, and never replay partial delivery; absent ports explicitly mean no consumer.
- D269 (T21d-M7-D3): Public retained-generation query works for legitimate disconnected/closing/failed cleanup without granting liveness/authentication. Offline publication is fenced after owner await and once per generation. Network consumer still must complete irreversible once-only predecessor cleanup before successor publication; no provider-only race claim.
- D270 (T21d-M7-D4): Strict absent/0 versus1 reconnect fixture preserves legacy carry/resume until actual network declaration selects fresh state/no automatic drive. Independent malformed-selector/carry/redrive tests preserve all unrelated shared assertions and timing.

- D271 (REQ-T11b-1/-2, checkpointee09b245): Existing contracts M8 supplies bounded optional USB owner dispatch and truthful native snapshot documentation. Offline local acquisition/generation is distinct from optional verified wire Stamp/calibration; no fabricated control-hash proof. Preserve exact legacy fallback only before actual worker declaration, never after bound failure; four outstanding commands reserve completion capacity and ACK only applied readback. Actual bus/task/snapshot implementation remains T11b.
- D272 (REQ-T11b-3): Grant only prior same-lane native demand fixture/strict adapter branches to serialized T11b after completed T05b. Advance real worker and apply7Hz through completed owner command instead of treating mutable reporting mirror as applied rate. Keep every bound/expiry/generation/debounce and unrelated host/authority/reset assertion.

- D273 (T21d M8 ABI review): Correlate four outstanding USB completions with nonreused U64 accepted-order ordinals, one boot-lifetime bind, exact admission advancement and exhaustion/divergence fail-close. Count no duplicate/malformed/unadmitted reply as another command success; no wrap/rebind/direct-driver fallback. Bounded FIFO storage avoids both ambiguity for repeated verbs and unbounded history.
- D274 (T21d M8 LED review): Worker capture records confirmed drive/transition from tiny synchronized cache before requesting bounded deferred blink. Main alone performs physical writes/logging; repeated pending requests may coalesce explicitly. Never claim requested state applied or one physical toggle per sample; preserve exact unbound legacy behavior.

- D275 (REQ-T08b-2, source75a161f/checkpointc690460): Correct accepted M7's optional-map alias check in existing M8 exact runtime/provider-test scope. Two absent maps are not shared mutable ownership; require all actual owner adapters and present maps to remain distinct. Real default-profile regression supplements the earlier calibrated-only coverage, preserving missing calibration/readiness rather than fabricating maps.

- D276 (M8 frame-byte review): Add a three-output acquisition LED capture overload for coherent state, transition and commanded duty; retain the old two-output ABI. Ranging byte14 reports commanded duty even while off, so cache it separately from confirmed applied duty under one tiny lock. Delayed serialization must preserve the captured triple rather than read mutable loop configuration.

## Accepted T21d M8 decisions (sourceae63fe22ee2f57e7afc08dd88df45433591c1fbb; merge230ec364523f0816a40a5f973f86c886813d03d3)

- D277 (M8-D1): A boot-lifetime USB adapter reserves four FIFO completion slots with nonreused U64 ordinals; malformed or divergent replies fail closed without driver fallback. Admission is not applied success.
- D278 (M8-D2/D7): Worker LED capture atomically records confirmed drive/transition and distinct commanded duty, then requests a coalesced main-loop blink. Preserve the two-output ABI and acquisition-time bytes; no driver/send under the tiny cache lock.
- D279 (M8-D3): Ordinal exhaustion rejects new admissions while draining the already-reserved final completion; never reuse identity or discard valid final work.
- D280 (M8-D4): Strict legacy/worker fixture branches advance actual parked task stacks explicitly, preserving byte/power/demand assertions and forbidding forced bus-owner replacement while a call remains live. Synthetic fixture proof is separate from actual consumer proof.
- D281 (M8-D5): Absent optional maps do not alias mutable owners. Continue rejecting shared present maps and every required-owner alias; no change to candidate replacement policy.
- D282 (M8-D6): Native snapshots use four detached slots and bounded caller backing with truthful local acquisition IDs, driver observation time and applied generation. Optional Stamp/calibration requires genuine proof; unavailable typed configuration remains NOT_READY under Q013.

- D283 (REQ-T11b-4): Complete only the existing public IMURST SDK fake collaborators through T21d M9; additive observable hold calls and configured INT readback preserve legacy fixtures without claiming real reset, task ownership or acquisition proof.

- D284 (T21d-M9-D1, merged8d67cc4452aea4a7cc3f5a6125f855c092fe93d): Add only observable existing IMU hold/intLevel fake symbols with main-loop and task signature/call tests. They leave samples, time, tasks, queues and bus state unchanged; actual reset/readback and worker ownership remain consumer evidence.

## Accepted T08b decisions (source40a324038fccbe0533e0b5b18d84a2c70ee32337; mergef1b5f9ccc81b54c2dace6ce38005150a70032abc)

- D285 (T08b-D5): An active-v2 replacement must finish an isolated public-policy stopped handshake within5s, before owner effects. One candidate per robot and a global eight-handler/retirement budget bound work; v1 active duplicates stay rejected and initial preparation stays compatible. Shared-token membership is not unique device identity.
- D286 (T08b-D6): Retirement immediately fences old work, joins receive callbacks and maintenance, performs one captured owner cleanup, then joins the old finalizer before publishing. A5s candidate timeout does not cancel uncooperative cleanup; retain its slot until settled and never resurrect retired authority.
- D287 (T08b-D6/D9): Only the captured cleanup task may issue the existing raw canonical best-effort STOP, without an assigned callback. Recheck exact input/encoded identity, sequence, credentials and zero control fields after asynchronous encoding; preserve a safe canonical selected-v2 conversion, rejecting other sends.
- D288 (T08b-D7/D9): Nonzero host U64 generations never wrap. Historical boot requires completed active_identity, not offer/select. Recovery retains HELLO receipt, link liveness retains the final accepted packet receipt, and350ms stopped proof uses original STATE receipt, never delayed callback completion.
- D289 (T08b-D2/D5): Reconnects construct fresh owners with no positive pose/map/configuration/mission/manual carry or automatic redrive. Preserve actual sticky negative displacement quality; same boot or uptime ordering is not continuity proof.

- D290 (REQ-T11b-5): Only a successful primary A acquisition consumes the LED transition and requests blink. Auxiliary B/C frames observe synchronized commanded duty without those side effects; preserve their zero state/transition fields and retained acquisition-time duty byte.

- D291 (T21d-M10-D1, merge8fd0d4411345293d59f20d7f38c4263f7ae026d1): Auxiliary LED duty observation reads only the synchronized commanded-duty cache; primary A retains coherent capture and transition/blink effects. Preserve acquisition-time bytes and OFF+DUTY255 semantics. Actual provider bound/unbound/concurrent tests do not substitute for sensor consumer or hardware evidence.

- D292 (REQ-T09a-1): Characterize control-first completion ordering through a strict actual queue-version selector; a telemetry frame may follow the reservation result, but exact copied result/ACK bytes, identity, correlation, control order and contiguous sequence remain mandatory. Legacy final-position behavior stays explicit; existing contracts M11 owns only the fixture/test change.

- D293 (T21d-M11-D1, mergef1858adf1be860215305c5fddcc2db520ec3f9ef): Strict exact0/1 queue declaration selects legacy final-position or new-window unique command/result assertions. Keep copied bytes, correlation, control order, full contiguous sequence and current v2 identity; trailing STATE matches captured fixture values and LOG is redacted UTF-8<=1024. Tests compile the actual shared assertion helper, not an unfinished queue or duplicated oracle.

## Accepted T11b decisions (source159a0c02da29117ee8ba2339b7d7d8a27b33c4d4; merge9983387c18b075d7ca2a87643ece4198fd1da29c)

- D294 (T11b-P8): One persistent I2C acquisition task owns ToF/WT901 work; BNO retains its SPI owner. Loop pumps alone send USB/network/log output. Four copied command/result reservations and coalesced deferred recovery bound work; no forced replacement of a live bus owner.
- D295 (T11b-P9): Actual driver observations carry nonreused U64 IDs and checked observation time. Configuration/recovery retires snapshots and pending loop IMU; independent SPI observations must be strictly later than the boundary. Rejected RVs cannot mutate accepted ring/latest values. Optional fleet Stamp/calibrated Revision remain absent and typed configure NOT_READY pending Q013.
- D296 (T11b-P10): Four detached latest slots use bounded caller backing and a bounded publication try-lock, preserving output on failure. Static publication/command limits are20KiB/4KiB; coalescing counts publication loss, not reader delivery. Linker budgets and simulated timing do not prove live heap, physical timing or thermal safety.
- D297 (T11b-P11): Preserve existing asynchronous BNO IMURST/WT901 no-op semantics without treating ACK as physical reset proof. Explicit both-zero historical collaborators forward unverified legacy telemetry only; partial, duplicate, backward and pre-boundary actual metadata cannot become acquisition proof.
- D298 (T11b-P12): TAG labels all ranging streams while hardware fields retain per-driver applied readback. Minimum-rate admission uses conservative successful driver readback, never the reporting mirror. Reject CR/LF before USB-owner admission so invalid framing causes no hidden mutation.

- D299 (REQ-T09a-2): Existing contracts M12 changes only heartbeat response-window fixture semantics under the strict actual queue declaration. Keep authentication, zero control effects, exact ACK bytes/identity/correlation and contiguous sequence; bounded redacted diagnostic LOG may follow prioritized control. No product policy workaround.
- D300 (REQ-T09a-3): Grant only serialized prior-network queue/progress fixture scenarios to T09a: latest-only complete records change occupancy/drop expectations; pin real positive send progress before expecting immutable backlog. Preserve all original liveness deadlines, identity and STOP evidence.

- D301 (REQ-T13a-1): Existing T11b M1 supplies validated detached native geometry/settings and one bounded asynchronous sensor application proof. All authority/parser access remains loop-owned; actual driver readback alone occurs on acquisition worker. Recheck stopped/current-config/generation before calibrated publication; no hash-only proof or lock across I2C.
- D302 (REQ-T13a-2): Native offline estimation may use actual boot identity/local acquisition metadata distinct from shared wire Stamp, which remains unchanged. Existing contracts owner will document this and migrate only the actual lifecycle fixture with strict old/new declaration and bounded unavailable-provider behavior.

- D303 (T13a/T11b M1 finalizer clarification): Applied calibrated sensor settings can be proved while the real stopped barrier is held, without activating mapping or granting motion. configure leaves that barrier unconsumed; the estimator calls existing finishReset once before its prepared no-fail grid commit. Avoid an unnecessary second commit API or consumed-barrier query; failures must retire the operation through legitimate control cleanup.

- D304 (T21d-M12-D1, merge475eabe5d2574ca5ee2e7a48595a20d811c798d5): Validate one exact current-identity heartbeat ACK within the newly emitted frame window under strict queue version1, allowing only bounded redacted UTF-8 LOG afterward. Preserve legacy final-position assertions and all authentication/zero-control-effect checks. Actual shared helper negatives isolate ordering, correlation, identity, length and sequence failures.

- D305 (REQ-T11b-6): Contracts M13 supplies only unavailable control fake ports and a narrow conflicting fake-pointer rename, including the two dependent historical control-fixture references. Explicit test-only external-control selection requires actual harness definitions; no production fallback or fabricated calibrated proof.
- D306 (REQ-T13a-2 API freeze): Native estimation exposes bool snapshot(GridSnapshot&) with caller-owned signed-byte cells/capacity, max65536cell bytes plus metadata. Unconfigured lifecycle checks must fail unchanged with sufficient backing as well as zero capacity; a strict implementation declaration preserves legacy inert characterization.

- D307 (T09a-D1/D4, merge8fae71ba0dbf85343039732610fe18af4b24a5ab): A fixed8192-byte arena and64 records reserve4130 bytes/32 slots for control. Coalesce only complete unsent STATE/IMU/ToF-per-stream; rejected replacement preserves the original. Pin active frame bytes across EAGAIN/partial writes, select sequence only at transmission, and fail closed on exhausted control/reservation mismatch. This bounds memory while preserving wire order/correlation.
- D308 (T09a-D2/D4, merge8fae71ba0dbf85343039732610fe18af4b24a5ab): Deliver numeric redacted RRD1 through existing LOG with original boot/session/event/loss identity and unsigned metric11–13 semantics. One pending replay admission per250ms, one opportunity per four noncontrol selections and completed-socket cursor bound service; reconnect can replay identifiable duplicates. Socket completion is not durable receipt; urgent control retains priority.
- D309 (T09a-D3/D6/D7, merge8fae71ba0dbf85343039732610fe18af4b24a5ab): Exact queue-dependent fixture migrations preserve authenticated heartbeat/completion identities, zero control effects, drop evidence and5000ms/5001ms progress edges. Independently2369 tests/all12/+2opt-ins pass; fixed queue/replay allocation17876 bytes and maximum current staticRAM175376/327680 are build evidence only. Strict STATE priority provides no sensor-stream fairness or physical throughput claim.

- D310 (T21d-M13-D1, mergec2fce47794092a5a0cf29d8e1f3b4d46a47e7e97): Native grid metadata retains actual boot-local provenance separately from valid connected wire Stamp. Freeze bool snapshot(GridSnapshot&) with detached caller-owned signed cells, maximum65536cell bytes, complete false-unchanged behavior and bounded configured geometry/age/reset semantics. Readiness requires real provider evidence; grid activation has exactly one existing stopped-barrier finalizer.
- D311 (T21d-M13-D2/D4, mergec2fce47794092a5a0cf29d8e1f3b4d46a47e7e97): Strict actual-header literal0/1 lifecycle selection preserves legacy behavior and tests implemented service/grid with unavailable read ports, forbidden-effect traps and sufficient backing. Compile public type completeness before safe test-only fallback values; compare demand facade ABI/layout with the real header. These fixtures prove no configured/physical success.
- D312 (T21d-M13-D3/REQ1, mergec2fce47794092a5a0cf29d8e1f3b4d46a47e7e97): Rename only conflicting SDK fake-pointer references and supply four unchanged-output unavailable control ports, with explicit external mode requiring real harness symbols. Exact one-line residual IMU fixture migration retains all assertions. Independently2433tests/all12 pass before sensor/grid consumers resume.

- D313 (REQ-T09b-1): Preserve default fleet capacity4 while enabling exact integer1–16, and pass actual command_op before transport reservation through initially inert optional signatures. STOP priority must reserve space within8 issued correlations without evicting issued work or interrupting active bytes.
- D314 (REQ-T09b-1/-2): Keep safety/latest observations and control/estimation admission inline; defer only bounded immutable consumer work with original time/pose and generation/reset fences. A narrow mapping-owned admission/application split preserves compatibility and prevents delayed integration from rewriting current safety state. Cooperative backpressure is not arbitrary synchronous CPU/disk isolation. Existing contracts M14 receives an exact serialized provider exception, not general mapping ownership.

- D315 (T21d-M14-D1, merge55fa8a2e03225c7c95f98334643c9a59d166300f): Preserve default4 while accepting exact integer fleet/CLI capacities1–16; pass actual command_op through both pre-reservation transport ports. Provider signatures are inert; actual admission/STOP reserve remains T09b.
- D316 (T21d-M14-D2, merge55fa8a2e03225c7c95f98334643c9a59d166300f): Optional consumer values are closed immutable canonical bytes<=65536, with2048-byte metadata charge retained through completion and weak bounded delivery guards. Public per-consumer keys, mapping FIFO, delayed arming and network-owned retirement/context bounds permit independent queues without cross-domain imports. Retained generation alone is not delivery permission.
- D317 (T21d-M14-D3, merge55fa8a2e03225c7c95f98334643c9a59d166300f): Validate legacy ToF shape before latest/safety publication; optional deferred integration carries original real<=250ms bracket pose/time/turn evidence and sealed nonreused owner context. Reject stale/reordered/tampered/collected geometry without retaining old maps or falling back to legacy. Synchronous compatibility remains unchanged; typed mapping and disk isolation are explicitly pending Q015/T13b/T15a.
- D318 (T21d-M14-D4/REQ2, merge55fa8a2e03225c7c95f98334643c9a59d166300f): Exact ownership exception and two opcode-aware historical test fakes preserve prior boundary/cancellation/sequence/recorder assertions. Independent2580tests/all12/ownership15 pass after byte-identical rebase; no product workaround, physical claim or submitted-failure waiver.

- D319 (T11b-M1-P1/P6, mergeec1227bca1a780e4f81e675d4f968e23f71fc34c): Project detached bounded binary64 geometry/settings only from the actual validated digest-matched canonical configuration on the control loop. Applied calibration covers this geometry and driver-readback ToF resolution/rate, not all JSON/IMU policy or fabricated fleet identity.
- D320 (T11b-M1-P2/P3/P5, mergeec1227bca1a780e4f81e675d4f968e23f71fc34c): One copied asynchronous application leaves successful stopped authority held for the estimator’s single finishReset before prepared grid commit. Five-second pending deadline, current config/generation and USB/recovery fences reject late proof; cleanup consumes only the original legitimate token without preempting a live driver. Cached success survives legitimate finalization but rechecks active revision.
- D321 (T11b-M1-P7, mergeec1227bca1a780e4f81e675d4f968e23f71fc34c): Actual control/parser/arbiter/motor/sensor integration, sanitizer races and independent2632tests/all12/+2opt-ins verify software application evidence. LocalConfig<=768/Application<=1024 and linker budgets are bounded allocation evidence, never physical calibration, stack high-water or grid readiness.

- D322 (REQ-T09b-3/-4): Preserve historical synchronous owner-routing/absent-port assertions by explicitly disabling the optional public delivery port in four exact test setups. Actual queued HEALTH coalescing still delivers both critical control events inline; separate real adapter tests cover it. Migrate only the old ordinary writer count to7 with one reserved STOP slot, keeping total8 and cancellation/replacement evidence. No product fallback or weakened fence.

- D323 (T21d-M15-D1, merge5f0368bb758cdc787540411832ef6850cff5e675): Explicitly omit the optional consumer port in four historical synchronous characterization setups, preserving every control/identity/recording/unknown-quality assertion and the later present-port branch. Independent2632tests/all12/ownership6 pass; actual asynchronous queue behavior retains separate owner tests.

- D324 (REQ-T13a-3): Add a bounded cross-task check of the full actually committed configuration Revision via existing control publication, unavailable through tentative commit/rollback. Publish only final Engine active state, never a candidate; snapshot linearizes at its successful public check and retains explicit revision. Existing T21d M16 owns this exact serialized provider exception so readers need no parser access, new protocol fields or authority issuer.

- D325 (REQ-T21d-M16-1, target inspection): Use one aligned32-bit CAS attempt and release store for the new committed-revision query, exact shared sensor snapshot guards, and later T13a owned publication guard. Xtensa lowers byte atomic_flag to retry loops, so one source-level call alone does not establish bounded contention behavior. Preserve ownership/memory ordering; no broad atomic or driver rewrite, no physical timing proof.

- D326 (T09b-D1/D5/D7/D11, merge c8b0125dd63e0a32817f1e0b34c40f89ea1d3526): Reserve one of eight writer and ACK positions for STOP, classified before sequence reservation. Priority overtakes only unreserved ordinary work; active bytes, already prepared policy sequences and issued correlations retain order and identity. Configurable fleet capacity is exact integer 1–16, default four.
- D327 (T09b-D3/D4/D6/D8/D9/D12, merge c8b0125dd63e0a32817f1e0b34c40f89ea1d3526): Bound optional consumer work by 25 contexts per connection, eight entries and 128KiB per context, charging 2048 bytes plus payload through completion. Preserve each subscriber FIFO and one mapping FIFO, original receipts, delayed callback arming and current-generation/retirement fences; release dropped callback references with their charges.
- D328 (T09b-D2/D10/D13, merge c8b0125dd63e0a32817f1e0b34c40f89ea1d3526): Optional STATE/HEALTH coalescing leaves critical control evidence inline. Independent 2696 host tests, twelve firmware builds and ownership pass. These cooperative queues do not prove isolation from blocking mapping CPU or storage I/O; required remaining execution isolation stays with T13b/T15a under Q015.

- D329 (T21d M16 final publication, merge 980697edc5b51a9a3c30227001ce88e9af50253a): Cache only final Engine active revision at MotorPublication.leave after durable commit, recovery or rollback; hold its independent lock through tentative work. A complete revision query is a read linearization point, never ongoing motion permission. Successful rollback restores actual old proof; ambiguous rollback fails unavailable.
- D330 (T21d M16 target synchronization, merge 980697edc5b51a9a3c30227001ce88e9af50253a): One aligned U32 strong CAS attempt and release store bounds control-query and four sensor guard acquisition paths on actual Plus/CAM objects. Cache48B and sensor lock increase12B are explicitly budgeted; source-derived sanitizer/interleaving tests and independent2713/all12/+2 pass. Compiler evidence does not prove physical stack high-water or library timing.

- D331 (REQ-T10a-1/-2): Reuse the existing loop-owned PolicyConfig hook for a bounded optional detached radio projection from actually committed canonical Values, preserving C++11 old brace-call compatibility. Requested settings are distinct from SDK success/readback and physical RF evidence. Shared owner supplies public SDK fakes; the network owner emits them in its own existing harnesses after acceptance, avoiding overlapping fixture ownership or a reverse dependency.

- D332 (T13a-P1/P2/P5/P9/P10, merge 5a4397ad1d1a7c6809654b3b4824d1114aa7aead): Keep bounded signed-byte rolling occupancy, unknown cells, original per-stream boot/revision/generation/acquisition metadata and explicit whole-window aging. Fully validate bounded ToF bodies and ray batches before mutation; native binary64 geometry/encoder results match the existing host oracles.
- D333 (T13a-P3/P4/P11/P15, merge 5a4397ad1d1a7c6809654b3b4824d1114aa7aead): Activate the real configured grid through validated geometry, driver-applied sensor proof, one stopped reset finalizer and a prepared non-failing swap. Require post-reset encoder anchors, fresh required ToF and odometry, current generation and complete committed revision before detached ready reads. Gaps require a genuine reset; disconnect alone does not invent boot discontinuity or motion permission.
- D334 (T13a-P12/P13/P16, merge 5a4397ad1d1a7c6809654b3b4824d1114aa7aead): Use explicit24x24/.1m local representation and charge native State26208+guard4+alignment7+stack reserve6144=32363B against32KiB. Derived5e-6 matrix tolerance matches canonical quaternion admission. Independent2818/all12/+2/ownership8 pass; actual one-CAS target guard and memory symbols are verified, while physical/library stack margin remains Q016.
- D335 (post-T13a scheduling): T13b's required Q015 processing isolation is part of completing network resilience, so it may use an otherwise idle worker while radio and safety prerequisites advance. Active M17 has exactly eleven assigned provider paths and excludes every mapping path from historical T21d Owns. The integrator may use serialized direct startup with these explicit effective scopes; T11c remains held until M17 releases control source.

- D336 (REQ-T21d-M17-1): Budget the required copied radio projection explicitly: naturally aligned Radio32/Policy96/Context168, with old detached-context bound160 raised only to168. Reference constructors preserve existing512-byte callback budget (actual480); no hidden pointers, packed doubles, removed fields or other relaxed assertions. Final independent gates remain required.
