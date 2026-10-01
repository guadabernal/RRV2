# T11b – Isolate acquisition timing from networking

Status: in-progress | Lane: control | Branch: task/T11b
Depends on: T11a
Original task: 11

Owns (may edit):
- `host/tests/control/test_sensor_policy.py`
- `src/sensors/**`
- `include/sensors/**`
- `host/tests/control/test_acquisition_scheduling.py`
- `host/tests/control/acquisition_harness.cpp`
- `docs/plan/tasks/T11b-isolate-acquisition-timing-from-networking.md`
- `docs/plan/decisions/T11b/DECISIONS.md`

Reads (context only):
- `include/sensors/service.h`
- `contracts/interfaces/sensors.md`
- `src/sensors/`
- `contracts/interfaces/`
- `STATUS.md`
- `src/app/runtime.cpp`
- `src/sensors/service.cpp`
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

Goal: Move acquisition and recovery to a bus-owned worker with bounded snapshots for control and transport. Preserve sensor configuration bytes while making capture timing and freshness explicit.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- STATUS.md records ToF reads consuming about 0.7 s of loop time per second and STATE near 16 Hz. Original main-loop reads and sensor power calls share mutable driver state with bring-up.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Publish sensors::snapshot(SensorSnapshot&) -> bool as specified in sensors.md at the acquisition boundary, with bounded caller-owned immutable sample backing, explicit capacity in the snapshot/storage contract, coherent config revision/acquisition stamps and no partial output on insufficient capacity. Add native consumer tests for capacity failure, stale/wrapped acquisition IDs, multiple independent snapshot readers and single I2C ownership; T13a may depend on this interface only after this card is done.
- Inject delayed I2C calls and recovery failures; assert control/network consumers never block on driver locks.
- Test one owner per bus, ordered config updates, sample timestamp semantics, and queue limits.
- Keep real timing/bus stability claims pending hardware validation.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T11b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

### REQ-T11b-1 — native snapshot identity, capacity and applied configuration

- Target owner: existing contracts owner, integrator-approved supplemental work; exact path `contracts/interfaces/sensors.md`. No protocol value, wire format or configuration schema expansion requested.
- Reason: the declared snapshot requires a full `Stamp` even when acquisition starts before an authenticated fleet connection. `protocol::Stamp` cannot truthfully represent that state. Native `ConfigSnapshot` is not an implemented sensor configuration projection: `control::configuration::Snapshot` holds motor/control settings and canonical bytes, while USB mutates driver settings separately. Copying the active control revision or mutable USB mirror would falsely claim applied sensor calibration. The document also leaves actual native backing capacities unspecified.
- Proposed native contract (types remain sensor-owned): `SensorSnapshot` has caller-provided `uint8_t *storage` plus `size_t capacity`, fixed metadata arrays of four samples and four health records, counts, a nonzero owner-local `uint64_t configuration_generation`, and optional applied `protocol::Revision`. Each `SensorSample` identifies kind/slot, nonzero local `uint64_t acquisition_id`, checked `uint64_t acquired_us`, optional trustworthy `protocol::Stamp`, and a view into that caller's storage. At most three ToFs and one IMU; at most 4096 bytes each, 16384 bytes aggregate caller capacity is sufficient. STATE remains control-owned, not a fifth acquisition slot. Health keys include kind as well as slot, so IMU 0 is distinct from ToF 0. Existing complete ranging/IMU payload bytes and quality/targets remain intact.
- Local acquisition IDs are scoped to the running acquisition owner/boot and stream, increment only for admitted acquisitions, never reset by configuration/recovery and never wrap/reuse. They are not fabricated fleet boot/session identity. Exhaustion fails closed. `acquired_us` is the checked monotonic driver observation/completion time, not delayed drain/serialization time or a hardware exposure claim. Wire sequence wrapping cannot alias stale metadata to a new acquisition. Optional fleet stamp requires an actual captured binding; unavailable identity/revision stays explicitly absent. This does not weaken `protocol::Stamp`, invent device UTC, or permit stale data to gain the newest session identity.
- Snapshot readers receive detached caller-owned bytes/metadata, with no driver lock and bounded publication synchronization. Insufficient capacity, unavailable coherent publication or invalid arguments return false with metadata and backing untouched. Fixed latest-per-stream storage coalesces with bounded/saturating loss counters. Successful output contains one complete configuration generation; old-generation samples are retired at the configuration boundary. Multiple readers cannot mutate one another or driver buffers.
- Driver-applied legacy settings/readback produce a local configuration generation, not a canonical calibration/hash proof. USB `configuration()` becomes a main-loop compatibility mirror updated from completed owner results; it is never read by the worker as a mutable shared configuration object. Typed `configure(ConfigSnapshot, ResetBarrier)` must fail closed until an actual validated sensor projection and control-issued stopped authority are supplied; a structural barrier or active control hash alone is insufficient. This card can provide truthful legacy acquisition without claiming configured mapping readiness. Please clarify this distinction explicitly rather than expand the schema for an unimplemented calibration path.
- Provider acceptance: document exact native storage/failure/lifetime rules and offline versus configured semantics; preserve host/wire Sample and Stamp contracts. T11b consumer acceptance will exercise capacity/unchanged output, independent readers, delayed serialization, configuration boundaries, stale/wrapped IDs and absent proof. No claim that a fake SDK proves physical timing.
- Dependency impact: blocks the public snapshot implementation and downstream T13a consumption until provider lands. Resolution: **pending**.

### REQ-T11b-2 — optional USB owner dispatch and compatible actual-source fixtures

- Target owner: existing contracts owner. Exact production paths `include/protocol/usb.h`, `src/protocol/usb.cpp`, `src/app/runtime.cpp`; exact shared tests `host/tests/foundation/test_firmware_adapters.py`, `host/tests/foundation/test_sensor_extraction.py`; contract clarification in `contracts/interfaces/sensors.md` from REQ1. No network/control implementation changes requested.
- Evidence: USB `cmdSharp`, `cmdOrder`, `cmdMode`, `cmdInteg`, `cmdFreq`, `cmdRes` call `primary()`/`danceStop()`/`danceStart()` directly. `START`, `STOP`, `TAG` mutate acquisition settings; `IMURST` directly changes the IMU reset state. Moving service acquisition to a worker while retaining these paths would create concurrent driver owners. `captureFrameLed` currently mutates the same USB LED/config state at the A-read boundary and can log/send on failure; simply invoking it from the worker would introduce another unsafe cross-task side effect.
- Proposed additive public dispatch seam: `usb::SensorCommandAdapter` with nonblocking `submit(const char *verb, const char *args)->protocol::Result` and `takeReply(SensorCommandReply&)->bool`, installed by `usb::bindSensorCommands(...)` before polling. `SensorCommandReply` contains a fixed NUL-terminated 256-byte text array and explicit success flag. Inputs borrow only for submit; accepted commands copy the existing at-most-96-byte line, including TAG case, before returning. A queue of four total outstanding commands/replies is sufficient; admission must reserve completion capacity so accepted results cannot be lost. Queue full/busy/closed yields a bounded ERR with no direct-driver fallback and no success count. One reply drain pass per poll handles at most four completed replies. Reply success increments existing `cmdSeq` exactly once via the existing ACK path; errors never increment it. No ACK on mere admission.
- When bound, route exactly SHARP/ORDER/MODE/INTEG/FREQ/RES/TAG/START/STOP/IMURST to that adapter before legacy direct handling, including malformed arguments so the owner validates against applied state in order. Keep unbound baseline byte-for-byte behavior. The owner preserves existing command validation, clamping, setter/restart/readback order, exact success/error text and TAG/START/STOP semantics. A failed apply/restart never produces success or a claimed new coherent revision. CFG/BANNER continue reporting the last completed loop-owned mirror, not uncommitted requested settings. IMU diagnostics read a coherent cached value and do not perform bus I/O.
- App composition binds `sensors::submitUsbCommand` and `sensors::takeUsbReply` only when the real sensor public header declares `RRV2_SENSOR_COMMAND_QUEUE_API == 1`. The declaration denotes implemented production queue support, not a test-only startup suppressor. Old main without that declaration remains unbound. Once selected, failure/busy/timeout never switches to direct driver calls. Existing app lifecycle functions remain callable as nonblocking pumps; firmware/network/USB sends remain on the main loop.
- LED boundary: preserve capture-before-blink ordering and frame fields. Expose a bounded worker-safe LED capture/cache operation without Serial/network logging or driver/I2C access; serialize only its tiny LED state with main-loop LED commands, defer failure logging/mirror publication to the loop, and never hold that synchronization across sends. Do not quietly move the meaning of capture fields to delayed telemetry serialization. This is part of the existing `captureFrameLed` path, not a new LED feature.
- Shared fixture migration: use the actual public queue/worker declaration to select explicit old and new service expectations. Preserve all existing payload byte fixtures, topology, command/clamp/readback/ACK, demand and power-debounce assertions. New worker fixtures explicitly advance a deterministic task owner before asserting completed hardware effects; old absent-declaration branch retains synchronous expectations. Replace only the worker-mode `recovery`/`upload_timeout` expectation that forcibly deletes a potentially busy task and reconstructs its bus: a stuck owner must fail closed without concurrent reinitialization/second owner, while completed failed operations can recover on the same owner. Keep the old branch's exact assertions. Add strict synthetic present/absent declaration tests, not permissive feature fallbacks.
- Provider acceptance on baseline: actual USB/app synthetic adapter tests prove copied input, four-outstanding bound, deferred/readback ACK, failed/full submission, no direct driver fallback after binding, non-sensor commands unchanged, bounded reply draining and legacy unbound behavior. SDK adapters may add deterministic task/queue/critical-section/clock support without changing production lists or hiding driver calls. T11b will test actual owner integration, delayed bus calls, config ordering and snapshots using those public seams. Provider must pass independently before consumer implementation resumes.
- Dependency impact: blocks worker activation because current USB is a second bus owner; no new card requested. Resolution: **pending**.

### REQ-T11b-3 — narrow prior same-lane native demand fixture adaptation

- Target owner: integrator-approved serialized T11b grant, or the same shared provider if preferred. Exact path `host/tests/control/test_sensor_policy.py`, only `demand_sensor_binary` and its four native local/bounds/remote/power scenarios, plus narrow strict adapter-selection assertions. T05b is accepted; no active overlapping author.
- Reason: this fixture imports the shared sensor SDK harness and calls `serviceSensorPower()` expecting immediate physical effects. It also writes `configuration().freq_hz` as applied-rate evidence. With worker ownership, the former is a nonblocking request and the latter is only a reporting mirror; these are precisely the intended scheduling/configuration changes, not permission to weaken independent demand safety.
- Proposed migration: use the real public worker declaration for explicit old/new branches. In worker mode advance deterministic owner work before physical power assertions and apply the test's 7Hz configuration through the real bounded configuration command and completed readback instead of mutating a mirror. Retain every eight-entry bound, min-rate rejection, expiry, negative clock, remote current-session generation/disconnect, independent local demand and one-second idle debounce assertion. Absent declaration retains the existing legacy body exactly. No host demand/retry/takeover/reset tests or unrelated native app caller changes.
- Acceptance: both synthetic declaration branches must be strict; actual worker tests still prove accepted demand survives motion/remote retirement and uses the actual applied rate. Shared provider fixtures from REQ2 must be available first. Resolution: **pending**.

## Handoff Notes

- Done: Read AGENTS/ROADMAP/card, sensor/type/control contracts, runtime/USB/service/IMU paths, source map, decisions and integration. Traced concrete USB driver ownership, offline identity, applied-revision and legacy fixture gaps. Installed this worktree's isolated Python 3.12 environment using `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups` (passed; `/tmp/rrv2-t11b-setup.log`). No production implementation or tests changed.
- Next: Integrator routes REQ1/REQ2 through existing contracts maintenance and resolves exact REQ3 ownership. Remain blocked/quiescent until provider lands on main and resolution SHAs are recorded; resume this same card, implement bounded acquisition worker/snapshots, then full acceptance, full host suite/all12/actual opt-in/coordination/ownership checks. No new prerequisite card.
- Gotchas: No fabricated fleet boot/session or calibrated revision; USB mirror is not driver-applied proof. No worker sends through loop-owned network/USB, no direct USB driver fallback in worker mode, and no task-kill/reinit overlap if an I2C call is still live. Preserve accepted independent-demand/reset/authority behavior. Explorer remains unactivated; safety integration is T11c. Physical timing/bus stability remains unvalidated.
- Branch state: `task/T11b` at `/Users/gbernal/dev/RRV2-T11b`, base main `ffccc113ca844c1de89a5d5e556461e38d25f3f8`, startup `8e23819dbac75485d95a24be6d531954e9032d20`; last implementation commit: none. Request-only checkpoint changes this card and its decision inbox. Full host/build acceptance not run or claimed for this blocked investigation. Checkpoint coordination/ownership/diff results are recorded below; final checkpoint SHA is reported in the author handoff.
- Checkpoint checks: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'` passed all 30 in 26.870s (`/tmp/rrv2-t11b-request-coordination.log`); `scripts/agent/check-ownership.sh T11b` passed for two owned documentation paths; `git diff --check` passed. Plan validator is reserved for the integrator's synchronized main. No test/build processes remain. This is a blocked request checkpoint, not a review/acceptance submission; author explicitly QUIESCENT after committing and reporting the SHA.

## Integrator request routing and exact amendment

REQ-T11b-1/-2 assigned existing T21d M8; provider resolution pending accepted merge. Approved minimum is truthful offline/local acquisition and optional proven wire identity/revision; never copy control's active hash or USB reporting mirror as applied acquisition/calibration proof. Typed configure remains NOT_READY until actual validated projection and stopped proof exist; T13a must reject missing required calibration/readiness, not invent it. Four-slot16384-byte aggregate is an upper-bound caller allocation, never timer-stack storage. Failure leaves metadata/backing untouched.

REQ-T11b-3 exact serialized grant approved on main: only demand_sensor_binary/four native scenarios and strict adapter-selection tests within host/tests/control/test_sensor_policy.py. T05b is done; T11b is its transitive same-lane successor. Preserve all host/demand/authority/reset behavior and native bound/expiry/generation/debounce assertions. Resume this migration only after M8 provider acceptance; old absent declaration unchanged. This ownership amendment is approval, not physical or applied-rate evidence.

USB adapter remains unbound/exact legacy until actual sensor declaration1; malformed/unsupported declaration rejects. Bound submission/reply must be nonblocking and bounded, no fallback to drivers. Provider tests prove adapter behavior with explicit synthetic owner, not unimplemented actual queue. T11b must prove actual copied input/reserved completion slots/config ordering. Validate reply termination/bounds and do not count unadmitted/duplicate/malformed replies as command success. LED synchronization covers only tiny state, never send/driver calls; defer failures to main and preserve capture-before-blink meaning.

### M8 correlation and LED clarification

Approved provider ABI adds a bounded U64 accepted-submission ordinal to SensorCommandReply; four expected FIFO entries reject unsolicited/duplicate/malformed/out-of-order completions without counting another command successful. Both adapter/owner start1 at one boot-lifetime binding, increment only exact accepted submissions, never reset/rebind/wrap; exhaustion or possible admission divergence fails closed with no legacy driver fallback. Callbacks are synchronous/nonreentrant and copy borrowed input. Follow final documented header signature after M8 acceptance; this approval does not supply actual sensor queue behavior.

Bound LED capture samples a tiny synchronized cache of confirmed physical drive/transition and requests a bounded deferred blink. Main performs the actual toggle and error logging; worker performs no LEDC/I2C/Serial/network call and lock never spans those operations. Capture fields remain acquisition-time confirmed state, never deferred requested state. Delayed/coalesced requests are explicit, not one physical toggle per acquisition or physical timing proof. Unbound legacy behavior remains exact.

### M8 coherent frame-duty clarification

Ranging byte14 is commanded LED duty even when the LED is off; the old two-output capture callback cannot supply it without reading the mutable reporting mirror. Approved additive public usb::captureFrameLed(state,transition,commandedDuty) overload atomically captures all three under the same tiny cache lock, while retaining the exact two-output ABI. Commanded duty is distinct from confirmed applied duty (OFF plus DUTY255 reports command255/applied0). T11b uses the coherent public capture at acquisition and preserves those values in retained sample bytes, never rereads duty during delayed serialization. M8 supplies actual overload tests and native fixture support within its existing scope.

## Integrator M8 provider resolution and resumption

Accepted provider main merge `230ec364523f0816a40a5f973f86c886813d03d3` (T21d M8), independently2158 host tests/all12/2optin/ownership11. REQ-T11b-1/-2 provider resolved. REQ-T11b-3 exact same-lane fixture grant is present on this main: demand_sensor_binary/four native scenarios/strict selection only. Implement actual bounded acquisition owner, copied commands/reserved results, coherent snapshot publication and captured LED duty using the accepted interfaces. Preserve offline truth and Q013 NOT_READY where calibrated projection/stopped proof is absent. All consumer acceptance/gates remain required. Retained author was explicitly QUIESCENT during this amendment. Resume only after integrator rebase of existing task tree onto acceptance main; no new startup or outside-path grant.

## REQ-T11b-4 — complete the existing IMURST SDK collaborators

- Target owner: existing contracts maintenance owner (integrator requested provider route; no T11b shared-fixture grant). Exact path `host/tests/foundation/test_sensor_extraction.py`, `HARNESS` namespace `imu`; narrow link/call regression in `host/tests/contracts/test_acquisition_provider.py` if needed by provider acceptance. No production interface or ownership change.
- Required additive definitions: `void imu::hold(int level)` and `int imu::intLevel()`. Both already exist in the public `include/sensors/imu_bno085.h` and real drivers, and M8 explicitly routes IMURST to the sensor command owner. Shared `HARNESS` currently defines the other IMU methods but omits these two, so actual service compilation now links unsuccessfully. `test_firmware_adapters.py` has separate definitions; those do not participate in `compile_native` for actual sensors.
- Proposed fake semantics: record the supplied hold level (0, 1 or -1 for LOW/HIGH/RUN) as an observable fake call; return a deterministic configured INT level from `intLevel` (default1/HIGH). Neither performs physical reset/GPIO, restarts or kills a task, or fabricates sample/timestamp data. Do not enforce worker-only calling in the generic fake because absent-declaration legacy USB remains a legitimate main-loop caller. Actual T11b tests prove worker ownership after activation.
- Provider acceptance: compile/link the existing actual sensor fixture on accepted main unchanged; add independent public-signature/call tests exercising hold0/hold1/hold-1 and the returned INT observation. Preserve every existing payload/topology/demand/power/recovery/IMU assertion and source list. No unmerged T11b source required for the provider gate; symbols are existing public APIs. Actual consumer IMURST command/readback/owner behavior remains T11b acceptance.
- Evidence: exact focused command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/foundation/test_sensor_extraction.py` produced4passed/22setup linker errors3.91s, solely missing `imu::hold(int)` / `imu::intLevel()` (`/tmp/T11b-first-sensor.log`). No shared edit or production weak-symbol/test-only fallback used.
- Dependency impact: stops affected actual sensor integration validation and final gates until independently accepted provider merge is recorded here. Resolution: **pending**. Continue this same card after provider, no new card.

## Resumed implementation checkpoint (unfinished; not review)

- Done: Re-read accepted main card/contract/M8 ABI and fixtures; refreshed isolated locked Python3.12 environment successfully (`/tmp/T11b-resume-setup.log`). Drafted fixed detached snapshot metadata/backing API, a persistent acquisition task with worker-owned driver/configuration state, loop-only reporting mirror and transmission pumps, bounded four-entry copied command/reserved completion storage and correlated FIFO replies, and worker-side finite-demand deadline observation. The legacy command parsing/clamp/readback implementation is retained in sensor-owned commands.inc. Began actual-source harness probes for snapshot/capacity/commands/queue/contention/ID bounds. All draft paths are owned; no hardware/secrets/network-interface edits.
- Next: Resolve REQ4 through shared owner, then resume full implementation and tests. Remaining work includes truthful actual BNO/WT901 driver acquisition timestamps and coherent USB IMU diagnostics, validated readback/failure atomicity and generation retirement, recovery/power/error/exhaustion/queue audits, precise coalescing health semantics, memory budget/diagnostic build preservation, exact granted native demand fixture migration, and actual delayed-driver/multiple-reader/config/LED/TTL tests. No claim that the current draft satisfies those requirements. Run focused actual tests after provider, fix owned behavior failures, then full host/all12/Plusmode1/CAMmode2/coordination/ownership before review.
- Gotchas: Latest draft adds acquired_us to the IMU sample value but real drivers do not populate it yet, so snapshot IMU proof remains absent. Main still owns the public demand table/query; worker receives only copied finite deadlines, never queries loop-owned network state. Snapshot/command storage is bounded and uses try-publication synchronization, but contention/failure/exhaustion behavior needs the pending tests. Legacy diagnostics and diagnostic PIN_PATTERN behavior require completion before acceptance. Preserve Q013 NOT_READY; never replace missing proof with control hash or USB mirror. No source review/final acceptance requested for this checkpoint.
- Checks: Shared focused run4passed/22missing-symbol setup errors recorded above. Initial owned draft harness run15setup errors0.40s (`/tmp/T11b-owned-first.log`) exposed ambiguous unqualified acquire calls between fixture wrapper and production namespace; calls now explicitly qualify the wrapper. A temporary owned collaborator supplied the two missing methods solely during that draft compile probe; removed from the committed fixture so the provider omission remains visible and is not bypassed. No rerun/fullhost/build result claimed. Coordination/ownership/diff checkpoint outcomes follow below.
- Branch state: `/Users/gbernal/dev/RRV2-T11b`, `task/T11b`; rebased main base `f3445ca626f20b273292ef817bdd91e92bc4ea03`, resume `0a1bed2f2c058a614600caa1c1908375e56626bc`; this checkpoint is the first draft implementation commit. Card remains blocked, not review. All intended draft files will be committed with this handoff; exact SHA reported to integrator after commit. No other worktree touched; author explicitly QUIESCENT after final report, no further commands until reassigned.
- Checkpoint verification: coordination unittest30 passed18.820s (`/tmp/T11b-wip-coordination.log`); ownership passed9 paths against authoritative main; `git diff --check` passed. All author test/setup processes exited. This proves checkpoint hygiene only, not unfinished acquisition behavior or full acceptance.

## Integrator REQ4 routing

REQ-T11b-4 at checkpoint328945508090437dae6b577c5f88950217a3c219 is assigned to existing T21d M9. Only additive public IMU hold/intLevel fake support and narrow independent signature/call tests; no consumer production imported. T11b remains blocked/quiescent with draft preserved until accepted provider resolution and rebase. No submitted gate failure quota used.

## Integrator REQ-T11b-4 resolution and resumption

Provider resolved at main merge `d8d67cc4452aea4a7cc3f5a6125f855c092fe93d` (T21d M9), independently2160host/all12/ownership4. Existing public IMURST fake methods now link and expose exact observable calls/configured INT without effects. Resume retained WIP328945508090437dae6b577c5f88950217a3c219 after integrator rebase; all incomplete actual worker/snapshot/driver/timing/demand/configuration checks listed above remain required. No ownership expansion, new task or physical proof.


## REQ-T11b-5 — side-effect-free auxiliary-frame LED duty observation

- Target owner: existing contracts maintenance, as directed by integrator. Exact paths `include/protocol/usb.h`, `src/protocol/usb.cpp`, `contracts/interfaces/sensors.md`, `host/tests/foundation/test_sensor_extraction.py` (existing USB fake namespace), and narrow actual-provider regressions in `host/tests/contracts/test_acquisition_provider.py`. No T11b permission to edit those paths is requested or assumed.
- Evidence: the current public two/three-output `captureFrameLed` consumes the transition and requests a deferred blink when bound. Historically only a successful primary A read invokes this side-effecting capture; B/C frames have state/transition zero but carry current commanded duty. The draft incorrectly invokes capture for B/C and discards its state/transition, consuming A's transition and requesting blink on auxiliary-only reads. Neither reading the mutable USB reporting mirror across tasks nor reusing an old A capture supplies truthful acquisition-time B/C duty.
- Minimal proposed public interface: `uint8_t usb::commandedLedDuty()` returns the cached commanded duty under the same tiny LED cache synchronization. It is worker-safe and side-effect-free: never consumes pending transition, requests/clears blink, mutates the reporting mirror, calls LEDC/I2C/Serial/network, or waits on a driver. No schema or existing capture signature change. Exact unbound legacy capture/command behavior remains unchanged; the accessor observes the synchronized cache rather than racing `cfg`. If initialization must publish the cache, preserve existing default255 and command update semantics without creating a new physical effect.
- Consumer intent after accepted provider: successful A acquisition keeps the coherent three-output capture; B/C use the new read-only duty observation at their own acquisition boundary and retain zero state/transition bytes. Delayed serialization retains the captured byte. Only A requests blink, even when A is not ready or its read fails while B/C succeed.
- Provider acceptance: actual USB bound and unbound tests verify default/changed duty, repeated read-only observations leave transition and deferred blink state untouched, OFF plus DUTY255 still reports255, and subsequent A capture sees the original transition and independently requests its normal blink. Include an auxiliary-only observation followed by A capture and a later duty change; no reads cause hardware/log/send effects. Add the public fake definition to the existing sensor HARNESS with deterministic commanded duty matching its existing three-output capture; preserve all legacy bytes/bounds/power assertions and production source lists. Provider must pass independently on main without importing this unfinished consumer.
- Dependency impact: blocks correct acquisition LED integration and final acceptance; no new card or ownership expansion. Resolution: **pending**. Integrator requested an explicit committed WIP/quiescent checkpoint for the existing provider route.

## M9 resumed WIP checkpoint and REQ5 handoff (not review)

- Done: Refreshed the isolated locked Python3.12 project environment (`UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups`, `/tmp/T11b-M9-setup.log`). M9's actual fake now links the owner. Added draft driver-origin acquisition IDs/timestamps and coherent cached IMU diagnostics in both BNO/WT901 implementations, stricter complete configuration readback, per-ToF applied header settings, recovery idle restoration and PIN_PATTERN owner branch. Fixed the owned exhaustion test to inspect only populated sample metadata. None of these unfinished additions claims complete acceptance or hardware proof.
- Next: Land REQ5 provider, record resolution and let integrator rebase this retained tree; resume the same card. Replace B/C side-effecting capture with accepted read-only duty accessor and add actual A-only/blink/transition/delayed-byte regressions. Complete all prior pending driver, delayed-I2C, reader contention, queue/configuration/failure/generation, demand/TTL, recovery/power, diagnostic and memory-budget audits/tests. In particular, global configuration/recovery publication must reject BNO samples acquired before its boundary even if they remained queued on the independent SPI owner; add an acquisition-time fence and actual queued-old-IMU test, never relabel old observations into a new generation. No new provider is needed for this owned issue.
- Gotchas: Current draft still contains the identified B/C LED capture bug and pending IMU generation fence; it is preserved as explicitly unfinished source, not proposed review. Further owned audits include terminal configuration-generation handling/cache consistency, task-creation failure retry/allocation bounds, health failure transitions, precise coalescing counters and stopped recovery errors. Granted demand fixture migration is still unimplemented. Real driver metadata/cache changes and PIN_PATTERN are not yet compiled through the production matrix. Optional fleet Stamp/applied calibration remain absent and typed configure remains NOT_READY (Q013). Never infer hardware timing or active control configuration proof.
- Checks: First resumed focused run (`host/tests/control/test_acquisition_scheduling.py host/tests/foundation/test_sensor_extraction.py`, otherwise exact pytest flags) produced40passed/1failed4.98s, `/tmp/T11b-resume-focused.log`; the owned test erroneously iterated all four slots rather than `sample_count`. Corrected focused rerun passed41 in4.67s, `/tmp/T11b-focused2.log`. That run preceded the latest driver/readback/PIN_PATTERN draft edits; checkpoint rerun evidence is appended below. No full-host/all12/opt-in result is claimed for this checkpoint. All final gates remain required after implementation completion.
- Branch state: existing `/Users/gbernal/dev/RRV2-T11b`, `task/T11b`, base main `755385bb3c5a651d6c7bd170c6471eda5802cf74`, resume `46d2de1fac173fa81e16a5e69905fd1f025f7f9c`, prior implementation `328945508090437dae6b577c5f88950217a3c219`. Commit all intended owned changes with this checkpoint; exact final SHA will be sent to integrator. REQ1–4 resolved by recorded accepted providers/grant; only REQ5 unresolved. Author will explicitly QUIESCE after checkpoint checks/commit, with no running processes and no further commands until reassigned.

- Exact checkpoint verification: latest focused actual-owner/shared sensor run passed41 in4.85s (`/tmp/T11b-REQ5-focused.log`); coordination unittest30 passed19.709s (`/tmp/T11b-REQ5-coordination.log`); ownership passed11 paths against authoritative main and `git diff --check` passed. Both launched test processes exited successfully. No full host/build/driver-specific acceptance inferred from those checks. All intended files are committed; no author process remains at final quiescent handoff.

## Integrator REQ5 routing

REQ-T11b-5 from quiescent checkpoint `4add8bc441a9f42d7118769c62b373d984a272ab` is assigned to existing T21d M10. Preserve primary A's capture side effects; auxiliary reads need only a synchronized commanded-duty observation. No consumer code is imported into the provider. T11b remains blocked until the accepted provider SHA and integrator rebase; all unfinished owned audits remain required.

## Integrator REQ-T11b-5 resolution and resumption

Provider resolved at accepted main merge `8fd0d4411345293d59f20d7f38c4263f7ae026d1` (T21d M10), independently2201host/all12/2optin/ownership7. Auxiliary successful B/C observations use commandedLedDuty and retain zero state/transition; only successful A invokes coherent side-effecting capture. Resume retained checkpoint4add8bc441a9f42d7118769c62b373d984a272ab after integrator rebase. All pending consumer audits/tests remain mandatory. Additional concrete read-only review: imu_bno085.cpp114–117 mutates local quaternion/accuracy before rejecting invalid/backward acquisition time or exhausted ID, then line129 publishes rejected values with previous metadata. Validate/stage before accepted-value mutation; add actual-parser latest/drain consistency regression after rejection. This is distinct from queued-pre-boundary generation fencing, and needs no provider change. Author explicitly quiescent during amendment; no ownership expansion.
