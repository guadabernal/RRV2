# T13b – Create per-robot submaps and outage buffers

Status: deferred | Lane: mapping | Branch: task/T13b
Depends on: T13a
Original task: 13

Owns (may edit):
- `host/rrv2/mapping/**`
- `src/estimation/**`
- `include/estimation/**`
- `host/tests/mapping/test_submaps.py`
- `docs/plan/tasks/T13b-create-per-robot-submaps-and-outage-buffers.md`
- `docs/plan/decisions/T13b/DECISIONS.md`

Reads (context only):
- `contracts/interfaces/`
- `host/rrv2/mapping/`
- `src/estimation/`
- `host/rrv2/storage/`
- `docs/plan/SOURCE-MAP.md` once T01a lands; historical symbols move during Phase 0.
- `docs/plan/DECISIONS.md`
- `docs/plan/INTEGRATION.md`
- `docs/plan/BOUNDARIES.md` (Phase 0 interface checklist).

Must not edit:
- AGENTS.md
- docs/plan/ROADMAP.md
- docs/plan/DECISIONS.md
- docs/plan/INTEGRATION.md
- scripts/agent/**
- other task cards and decision files
- include/robot_local.h
- configs/fleet.local.json
- contracts/**
- include/protocol/**
- include/fleet_wire.h
- host/rrv2/protocol/**
- host/fleet_protocol.py
- host/rrv2/config/**
- host/tests/fixtures/**
- host/tests/test_fleet.py
- platformio.ini
- src/main.cpp
- src/app/**
- host/fleet_server.py
- host/rrv2/runtime/**
- Anything not explicitly listed in Owns, including parents' `__init__.py` files outside the owned subtree.

Goal: Replace the fixed world array with bounded submaps and observation identities. Add bounded outage buffering at the estimator boundary and explicit gap records when retention is exceeded.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original LiveMap has a fixed extent, 600 poses and 8000 path points; map continuity is tied to a live Session. There is no durable per-robot submap identity.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Complete Q015 owner isolation: bounded typed/legacy mapping ingestion preserves original identity/time/config/reset fences and immediate safety/state observations while stalled mapping processing cannot block ACK/control or another robot ingress. Test the actual runtime binding and bounded queue/worker shutdown; cooperative scheduling of an arbitrary synchronous heavy callback alone is not isolation. Request exact runtime/shared provider changes through contracts rather than editing outside Owns.
- Test travel beyond 6 m, submap rollover, buffer exhaustion, fresh-data priority, and ordered replay after reconnect.
- Every submap records robot/boot identity, config revision, frame, resolution, and sequence interval.
- Do not promise unbounded offline recording or alter the transport queues.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T13b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T13b-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T13b` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.

## Serialized integrator assignment

Created task/T13b from main 0ed64c5ef18b861b752ea1e49f020bcd539755c3. Accepted T13a satisfies dependency. Required Q015 mapping-processing isolation supports network resilience priority; M17 is concurrent only in its eleven exact provider paths, with empty effective ownership intersection (BOUNDARIES/D335). Historical T21d mapping grants do not apply to M17. Work only original T13b Owns, request any runtime/shared changes; no unmerged provider use or new task splits. Complete all original submap/outage/isolation acceptance, not just a worker scaffold.

## Request checkpoint — Q015 actual runtime binding

### REQ-T13b-1 — bounded mapping-owner runtime admission and retirement

- Status: unresolved; affected runtime-bound implementation is blocked. Target: existing contracts owner; integrator assigns exact maintenance scope, no new card.
- Required paths: `host/rrv2/runtime/server.py`, `contracts/interfaces/mapping.md`, `contracts/interfaces/estimation.md`, and new `host/tests/contracts/test_mapping_processing_provider.py`. No transport queue, Session descriptor, storage, protocol codec or historical test changes are requested.
- Evidence: actual `_receive_feature` calls typed `MappingState.receive_feature` inline; `_receive_tof` admits detached legacy work but `_ConsumerDelivery` still invokes synchronous heavy `apply_frame` on the event loop. `_create_session` binds only a synchronous record sink, while `_disconnect`/`_closed` do not retire/join mapping owners. Legacy `observe_pose` and `admit_frame` do not receive original packet sequence or captured connection identity. Queue FULL/BUSY from typed mapping would currently escape the NOT_READY-only receipt translation and close a healthy peer. Cooperative consumer scheduling is not Q015 CPU isolation.
- Proposed complete optional public port on the existing mapping owner (all present and callable, or all absent):
  - `bind_runtime(identity: Identity | LegacyIdentity, generation: int, current: Callable[[], bool]) -> Result[None]` is synchronous bounded admission. `generation` is the actual nonreused transport connection generation. The callback is owner-loop-only and captures the exact Session/mapping owner/identity/generation; no Session, callback, socket, mutable config or mutable map crosses to the processing worker. Rebinding the same identity/generation is idempotent; an actual identity transition invalidates earlier results. Initial legacy association is never promoted to a known boot before real v2 confirmation.
  - `retire_runtime() -> None` is synchronous, idempotent, immediately revokes live publication/admission, and preserves already committed historical data without claiming readiness. `async close_runtime() -> None` performs mapping-owned bounded worker shutdown/reaping; no detached unbounded cleanup tasks. The owner defines its fixed shutdown bound and fails closed if cleanup cannot finish; runtime does not claim a still-running worker was joined.
  - `observe_legacy_pose(uptime_ms, calibrated, encoders, pose, *, identity, generation, wire_sequence, received_ns) -> Result[None]` preserves the existing immediate bounded pose/history observation with explicit original receipt metadata. Pose values are detached during admission; wrapping wire sequence is not an acquisition ID, serialized uptime is not driver acquisition proof, and legacy boot remains unknown.
  - `admit_legacy_frame(decoded, uptime_ms, now, anchored, *, identity, generation, wire_sequence, received_ns) -> Result[None]` performs bounded validation/latest-safety admission and queues detached work directly in the mapping-owned bounded processor. No heavy decode/projection/scan matching/ray integration runs in this callback. Keep old `admit_frame`/`apply_frame` and direct synchronous adapters intact for owners without this complete port.
  - Typed `receive_feature(Sample, Estimate | None)` retains its existing signature; after binding it becomes bounded owner admission with the original immutable Sample/Estimate, full revision and odometry/reset provenance. No new Stamp or acquisition time is synthesized.
- Runtime behavior: bind from existing public `transport.freshness(s)` evidence immediately before actual owner admission, recheck captured identity/generation/current owner, and renew only on actual association change. Do not bind only at `_registered`: first v2 admission can follow an initial LegacyIdentity publication. Keep raw STATE/control admission and original estimator behavior ahead of optional mapping work. Keep immediate safety-visible ToF receipt regardless of later processing loss. For the explicitly bound mapping path only, NOT_READY/BUSY/FULL are nonfatal domain receipts with counted loss; do not weaken estimator/control errors, malformed callback results, invalid packets or stale session fences. Old absent-port paths preserve current behavior; partial/malformed declarations fail explicitly, not via TypeError fallback.
- Retirement ordering: capture mapping owner before any disconnect/replacement await; synchronously retire it before awaited cleanup; await that exact owner's close without looking up its successor. Close all bound owners on normal shutdown and partial startup failure, including never-started/already-retired workers. Keep the tracked owner inventory bounded by actual admitted robot/retirement slots; late callbacks cannot publish through a successor or fresh connection with reused wire IDs. Config/reset fences remain mapping-owned and must invalidate queued work before prepared state is committed.
- Provider acceptance: actual FleetServer loopback typed and legacy routes with a synthetic explicitly declared owner prove exact identity/generation/sequence/receipt preservation, initial v2 confirmation transition, bounded overload receipt without lost raw control/state, unchanged absent-port behavior and strict partial-port rejection. Exercise same-wire-ID replacement, disconnect during callbacks, config/reset, startup failure, shutdown and cancellation; exact captured owner is retired/closed once and old results cannot publish. These provider tests establish composition, not true CPU isolation. T13b must additionally test its actual process/worker under stalled CPU work while ACK/control/another robot continue, bounded item/byte queues, failures, process cleanup and all submap/outage criteria.
- Dependency impact: resume affected consumer only after accepted provider resolution SHA is recorded here. No scope waiver; full T13b acceptance remains pending.

### REQ-T13b-2 — configured retention budget and actual historical replay carrier

- Status: unresolved. Target: existing contracts maintenance owner with integrator-approved exact temporary control/network/app grants (or serialized existing owners). No new task, generic messaging framework or transport queue capacity/scheduler redesign.
- Root scope clarification: original acceptance requires actual observations acquired during an outage to be deliverable after reconnect. Owner-local detached batches alone are insufficient. Preserve original provenance; never make offline records into fresh connected Samples.
- Concrete gaps: `LocalConfig` omits existing validated `policy.memory.observation_buffer_bytes`; only `local_grid_bytes` is projected in `src/control/config_validation.cpp`. Fleet-v2 already reserves feature5 for bounded observation replay, but there is no carrier/type/route. `FeatureEvent::sample` requires a connected Stamp and current identity; native `fleetEmitFeature` rejects old identities and routes normal measurements to live state. Normal typed replay on the host enters control/estimation and acquisition freshness checks. `fleetSendLog` has no Submit receipt, and frozen UTF-8 LOG<=1024 cannot carry complete ToF bodies (up to3190 bytes). Existing policies can already select feature5 despite no carrier, so feature5 alone cannot safely advertise this new payload.
- Exact requested production paths:
  - `include/control/configuration.h`, `src/control/config_validation.cpp`: append default-zero `uint32_t observation_buffer_bytes` to detached LocalConfig, copy the actual validated active-document field, include it in field equality and existing size/bounds tests. No schema or budget default change; no private JSON access by estimation. Full-revision/cache/unchanged-on-failure semantics remain intact.
  - `include/protocol/contracts.h`, `include/protocol/features.h`, `include/protocol/feature_wire.h`, `include/protocol/session.h`, `include/protocol/device_policy.h`: strict shared value, envelope/feature codec, copied backing and conservative negotiated dispatch.
  - `host/rrv2/protocol/contracts.py`, `host/rrv2/protocol/features.py`, `host/rrv2/protocol/feature_wire.py`, `host/rrv2/protocol/negotiation.py`: equivalent frozen values/codecs/policy. No alteration to shared Stamp validity or existing live Sample interpretation.
  - `include/network/tx_queue.h`, `src/network/fleet_network.cpp`: classify only the new replay kind as the existing low-priority best-effort class, preserve all capacities/reserved-control limits/partial-write rules and scheduler, return nonfatal FULL/BUSY on replay pressure, and copy before returning Submit. Extend existing current-envelope event checks; do not treat original inner identity as current connection authority. `include/network/fleet_network.h` only if its existing emitter declaration needs corresponding documented semantics; no new network-owned observation buffer.
  - `src/app/runtime.cpp`: optional implemented-owner feature advertisement and startup-only callback binding described below. No application polling loop or acquisition behavior change.
  - `host/rrv2/runtime/server.py`: route decoded replay only to the captured mapping owner, never control, live estimation, latest safety fields or fresh-observation counters. Capture original transport identity/generation and retain replacement/shutdown fences from REQ1.
- Exact requested contract paths: `contracts/protocol/fleet-v2.md`, `contracts/interfaces/types.md`, `contracts/interfaces/transport.md`, `contracts/interfaces/estimation.md`, `contracts/interfaces/mapping.md`, `contracts/interfaces/control.md`. New independently passing provider tests: `host/tests/contracts/test_observation_replay_provider.py` and REQ1's `host/tests/contracts/test_mapping_processing_provider.py`. One concrete additional shared collaborator path is requested: `host/tests/foundation/test_firmware_adapters.py`, only its existing HARNESS estimation/network collaborator declarations and strict optional-declaration checks. That harness includes the real estimation service header and links actual app/runtime.cpp, but defines only estimation::begin/service and lacks fleetCurrentSession; enabling the real new binding necessarily adds two unresolved symbols. Supply exact guarded `estimation::bindReplayEmitter(...)` and `bool fleetCurrentSession(protocol::Identity&,uint64_t&)` fake definitions. The latter returns false with unchanged outputs; the former validates the actual two function pointers and binding count without calling a driver/network function. Preserve every existing USB byte/bounds/power/ordering assertion and source list. Independent synthetic absent/0/1/malformed declaration tests prove both compatibility branches. No other historical fixture permission is inferred; additional needs must be named before editing.
- Minimal carrier proposal for the shared owner to freeze:
  - v2-only kind13 `OBSERVATION_REPLAY`, one complete record per payload<=4096, no fragmentation. Add carrier capability bit10 requiring existing bits5|1|0. Emit only after actual authenticated active negotiation selects it; bit5-only old peers, legacy peers and absent owners never receive kind13. Unknown optional/required feature handling remains conservative. No implicit default protocol upgrade.
  - One closed tagged record family: `ReplayObservation` or `ReplayGap`; shared `FeatureKind::replay` / frozen Python equivalents. Outer envelope carries current transport identity/sequence/serialization time only. Inner observation carries original robot/boot, stream/sensor, nonzero acquisition ID and acquired_us, full original Revision, generation and odom epoch, original serialization/wire sequence when actually available, complete bounded body bytes and optional original connected Stamp/provenance (absence is explicit). A finite captured pose/frame/status is included only when actual owner history brackets the observation; otherwise retain explicit unknown/unprojected status. Never manufacture a connected Stamp, driver timestamp, original wire sequence, calibrated pose, world alignment or boot for legacy input. The codec must fit the maximum actual full ToF body plus metadata in4096; reject overflow before writing, not truncate/fragment.
  - Gap records identify the original boot/stream/revision domain and exact dropped interval/count available from the bounded owner ledger; they are historical loss evidence, not fresh samples. Provider freezes numeric/byte/frame-ID limits, discriminants, optional flags, reserved zeros and exact lengths with cross-language golden/negative vectors. The mapping owner retains bounded interval metadata and may not conceal lost detail or silently claim unlimited history.
  - Native replay is current-boot RAM retention only; no cross-reboot persistence is claimed. Original old-session/offline metadata stays inside its original same-robot/boot scope; the current outer session only authorizes delivery. No replay-based motion, authority, readiness renewal, STATE anchor or acquisition freshness. Receiving valid network bytes may update link activity, which is explicitly distinct from live sensor freshness.
  - Existing `fleetEmitFeature(const FeatureEvent&) -> Submit` handles the new event. Success is copied queue admission, never ACK/durable/delivery proof. T13b retains its bounded ring after admission; a per-current-connection cursor permits ordered retry on reconnect without erasing records on socket failure. Successful admission advances only the current delivery-generation cursor, so the same record is not reoffered each loop; it does not remove the retained record. A new captured connection generation restarts ordered replay over retained records, and host deduplication suppresses repeated integration. Rejects do not advance that cursor. An inner historical session differing from the current outer session is expected after reconnect and is not itself a rejection reason; original robot/boot/config/frame validity remains explicit. Ordinary live/control traffic uses existing higher queue priorities; replay cannot evict fresh measurements or use reserved control capacity. No diagnostic replay cursor alias or fabricated send completion.
  - Optional application binding, advertised only by an implemented estimation owner: `estimation::bindReplayEmitter(protocol::Submit (*)(const protocol::FeatureEvent&), bool (*)(protocol::Identity&, uint64_t&))`, called with existing `fleetEmitFeature` and `fleetCurrentSession`. T13b owns its eventual declaration/implementation in estimation headers/source. Exact integer declaration `RRV2_ESTIMATION_REPLAY_API == 1` (absent/0 stays unchanged) gates binding and supported bits5|10; dependencies must still be satisfied by real selected features. This is callback composition, not a new calibration issuer or autonomous network access from a worker. Shared provider tests use explicit old/new synthetic owners, not unmerged T13b imports or production fallbacks.
  - Host `MappingState.receive_replay(record) -> Result[None]` is a new optional bounded admission port. Runtime validates current authenticated outer identity and negotiated carrier, then delivers the exact immutable original record to this captured owner. Mapping-only NOT_READY/BUSY/FULL are nonfatal counted domain loss after explicit binding, never fabricated integration success. No call to estimation.receive_feature/control.receive_feature, no latest live ToF/STATE mutation, and no original Stamp.received_ns overwrite with replay arrival. Separate current receipt metadata is allowed. Absent owner is explicit UNSUPPORTED; malformed/forged/oversized frames remain rejected.
- Contract clarification also required for host legacy submaps: preserve explicit `LegacyIdentity` with unknown boot/revision/acquisition fields where unavailable, plus original wrapping wire sequence and host-local nonreused source scope. Do not invent boot0 as a real boot or use a new connected Stamp. Configured/typed submaps retain their real original full Revision, boot, odometry frame, resolution and observation interval. This extends the planned Submap value's provenance representation only; no T14 solver or T15 durable replay implementation is requested.
- Provider acceptance: cross-language complete ToF/STATE records, offline boot-local and old-session records, exact gaps, optional provenance and malformed/overflow/aliasing failure-output checks; actual selected/absent/old-bit5/bit10 dependency policy paths; app old/new owner binding and compiled feature advertisement; actual emitter/queue copies, fresh/control priority, full-queue nonfatal result, immutable partial frame, reconnect/reused IDs and no cursor alias. Actual host runtime routes replay to mapping alone, proving original timestamps/IDs/revision unchanged and raw control/state freshness unaffected; replaced or closed callbacks cannot publish. Projection tests use actual canonical active config, default and alternate budget, rejection/rollback/full Revision and detached equality. T13b separately supplies real retention/exhaustion/drop intervals, ordered reconnect replay, dedup, submaps, worker isolation and full integration tests.
- Dependency impact: both required provider changes must land independently with resolution SHAs before affected native/runtime consumer work. Integrator must serialize temporary control projection ownership against T11c and network ownership against active network work; M17 remains disjoint from this request-only branch. No T13b acceptance is waived.

## Handoff — required provider checkpoint

- Done: Read current AGENTS/ROADMAP/card, mapping/estimation/storage/protocol/runtime context and coordination decisions/boundaries. Traced actual typed and legacy mapping ingress, worker lifecycle absence, captured transport identity/generation, active LocalConfig projection, fleet-v2 carrier gap, native bounded queue and application feature composition. Recorded REQ1 and REQ2 before implementation. Root explicitly requires actual over-wire outage replay and approved a distinct bounded v2 carrier with conservative capability rather than binary LOG.
- Next: Integrator prioritizes T11c and serializes any replay-provider control projection edits, routes exact existing-owner maintenance after M17, resolves request SHAs and explicitly resumes this retained card. Then implement complete owner-local submaps, bounded native retained observations/gaps, actual isolated host processing and runtime/replay consumption; prove travel>6m, rollover/exhaustion, fresh priority, ordered dedup replay, fences and bounded process shutdown. No independent kernel/worker implementation has started.
- Gotchas: Actual Session construction may initialize MappingState through __new__, so lazy/public activation must not assume a dataclass constructor ran. Initial v2 association begins as LegacyIdentity until confirmation. Existing direct adapters and safety/state handling must remain meaningful. Full ToF cannot fit LOG. Selected feature5 alone is not proof a peer understands a new carrier. Submit is admission only; historical arrival cannot confer live freshness or overwrite original provenance. Q015 mapping CPU isolation is required; synchronous recorder I/O isolation remains T15a. Physical timing, memory highwater and real outage/radio behavior remain unmeasured.
- Branch state: base main `0ed64c5ef18b861b752ea1e49f020bcd539755c3`; assigned startup `057870aa985863ed36bf44ec226cbcc8e1173272`; no implementation commit. Only this card and T13b decision inbox are intended changes. Both requests unresolved; branch blocked, not review. Full host/firmware gates not run for this documentation-only request checkpoint and are still mandatory after implementation. No environment copied, hardware operated, private header inspected or outside path edited. Coordination/ownership outcomes are appended below before commit.

- Check results: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'` — 30 passed (44.455s); `scripts/agent/check-ownership.sh T13b` — PASS, two owned documentation paths against base `0ed64c5ef18b861b752ea1e49f020bcd539755c3`; `git diff --check` — passed. Plan validator belongs to integrator synchronized metadata and was not run against the intentionally branch-local blocked status. No author processes remain after this checkpoint.

### Integrator replay queue review

Actual fleet_tx::Queue reserves kControlBytes4130 within kBytes8192, leaving4062 wire bytes for non-control admission. A replay envelope costs34 bytes, so freeze a valid maximum record that actually fits this existing cap (payload at most4028, including all metadata); maximum real ToF3190 plus bounded provenance can fit without fragmentation. Do not claim every arbitrary4096-byte record is enqueueable. Existing diagnostic replay_to also has special eviction/fairness/completion semantics: observation replay must use its distinct low-priority kind and per-owner cursor, never masquerade as diagnostic replay or evict fresh measurements. This is concrete provider acceptance clarification, no consumer permission or capacity change.

### Additional native carrier scope requirement

Replay REQ2 exact native provider paths must additionally include include/protocol/policy_options.h: current dependencies() array and both validation/selection loops cover bits0..9 only, and kImplementedFeatures derives KNOWN_FEATURES. Bit10 carrier dependency/pruning must be updated/tested there, not just contracts.h/device_policy. Root observed this read-only during M18 gate; no source/grant change yet.

### Read-only replay admission preflight after M19

Worker06 confirms requested files plus policy_options.h suffice; no demonstrated extra host transport/session/storage path. A maximum4028-byte payload consumes all4062 non-control wire bytes. Existing LOG-like low-priority classification alone cannot preserve fresh admission: pending replay must permit new-kind-only eviction or bounded reservation within the already requested tx_queue.h scope. Freeze/test the minimum rule, retain active partial-frame immutability, capacities and ordinary scheduling, and never report evicted/admitted records as delivered. Update both native/Python kind bounds, bit10 dependencies, native OwnedReplies backing/copy/alias checks. Runtime replay remains mapping-only; existing activity kinds2/3/7 continue to fence live freshness. Exact captured lifecycle cleanup must retain failed/cancelled slots until actually settled, never claim a process joined from a callback result. No product/grant change in this preflight; REQ1/REQ2 still await accepted provider.

### Exact replay queue and borrowed-value design constraints

Read-only network-owner preflight recommends kind13 use the existing low-priority class with replay_to=0; incoming replay never coalesces/evicts rows. Capacity-needed fresh STATE/ToF/IMU or control should stage oldest complete pending kind13 victims first, then the unchanged existing fallback; commit victims only if admission succeeds. Active selected frames (even before first successful byte) are immutable/non-evictable. Keep diagnostic cursor/fairness independent. New-kind FULL is nonfatal without recursive pressure logging; successful copied Submit is only admission, never delivery or source-retention removal. Sustained fresh traffic need not guarantee replay fairness.

Current FeatureEvent/FeatureRequest are unions: largest member still affects every event array. Existing sizeof FeatureEvent<=256/FeatureReplyBuffer<=2200, helper stack<=512 and native network<=1536 limits remain. Prefer bounded borrowed replay view plus current delivery identity, with scalar metadata copied into aligned per-slot OwnedReplies/OwnedDisposition Backing and body/IDs into existing4096-byte arena; validate aliases before clearing anything. Never retain caller metadata pointers or add4028-byte automatic buffers. Measure metadata-union growth across all eight slots and both backing owners; no silent resource assertion relaxation. Existing payload/TX/active-frame capacities suffice.

Provider tests must include4028 accepted/4029 rejected atomically, full pending replay followed by fresh/control, full fresh/diagnostic queue rejecting replay unchanged, failed latest-STATE replacement unchanged, selected replay EAGAIN/partial plus fresh/STOP ordering and byte immutability, no diagnostic replay_to alias, mutated caller body/metadata after each copied admission, invalid/alias outputs unchanged, and actual target memory/stack/all-build evidence. Immutable active replay can briefly precede control while it drains; do not claim zero head-of-line blocking. These are required design constraints for the existing request, not implementation or broad ownership permission.

### Replay historical fixture scope preflight

Worker06 read-only audit identifies exact future compatibility edits: host/tests/contracts/test_wire_contracts.py:77 uses kind13 as an invalid-kind sentinel (move only that sentinel to still-unknown14; new provider tests cover13). Existing requested host/tests/foundation/test_firmware_adapters.py HARNESS requires guarded bindReplayEmitter and false/unchanged fleetCurrentSession collaborators. Additionally host/tests/control/test_config_activation.py NATIVE_CONFIGURATION_CALLER compiles actual app/runtime and needs only guarded bindReplayEmitter fake with exact pointer assertions; its real network.cpp already supplies fleetCurrentSession, so never duplicate it. host/tests/contracts/test_transport_heartbeat.py:128 uses bit10 as unknown-required: preserve that intent with still-unknown11 if amended. Bit10-alone invalidmask1024 remains invalid through missing dependencies and needs no rewrite. Old explicit LocalConfig output fields remain valid; new budget equality/projection proof belongs new provider tests.

No inherent link failure was found in foundation/test_firmware_lifecycle_seams.py, which exercises actual estimator rather than app; it need not be granted merely for feature keywords. Do not stub actual estimator bind implementation. Retain all existing USB/power/order assertions and size limits: LocalConfig<=768, FeatureEvent<=256, FeatureReplyBuffer<=2200, NegotiatedState<=12288, headerhelpers<=512/network<=1536 stack. Current transport captured cleanup hook already joins before replacement; runtime owns bounded failed mapping inventory and shutdown retry, with no demonstrated transport/server.py grant. These are preflight findings for an exact subsequent amendment, not current implementation permission.

## User-directed deferral — teleop stopping point

Deferred by the user until a later run. Do not start or resume this card during the T11c → T18a → T18b delivery. Dependencies, acceptance and requests remain unchanged; this is not a completion or technical failure.
