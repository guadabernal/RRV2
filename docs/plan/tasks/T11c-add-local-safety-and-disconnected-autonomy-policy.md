# T11c – Add local safety and disconnected autonomy policy

Status: done | Lane: control | Branch: task/T11c
Depends on: T11b, T13a
Original task: 11

Owns (may edit):
- `src/control/**`
- `include/control/**`
- `host/rrv2/control/**`
- `host/tests/control/test_local_safety.py`
- `host/tests/control/safety_harness.cpp`
- `docs/control/**`
- `docs/plan/tasks/T11c-add-local-safety-and-disconnected-autonomy-policy.md`
- `docs/plan/decisions/T11c/DECISIONS.md`

Reads (context only):
- `src/control/`
- `src/estimation/`
- `contracts/interfaces/`
- `host/rrv2/control/`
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

Goal: Supervise local exploration with sensor freshness, cliff/obstacle checks, wheel faults, and independent controller leases. Define disconnected behavior per mode and shared-space authority.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Existing motor watchdog stops expired remote commands but local exploration does not exist. Front-only sensing makes arbitrary reverse travel unsafe; a disconnected coordinated robot cannot assume reservations persist.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test host loss while manual, local exploration, and reserved-path following; only explicitly authorized local mode may continue.
- Test stale sensors, wheel stall, cliff, controller crash, and expired reservation authority.
- Provide stopping-distance and physical cliff-validation procedures without claiming their results.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T11c` succeeds; handoff and task-scoped decision notes are committed.

Tags: human-in-loop behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T11c-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

### REQ-T11c-2 — FreeRTOS semaphore SDK declaration/definition parity (unresolved)

- Target owner: existing contracts maintenance, with integrator-assigned exact historical fixture exceptions; no T11c outside edit is authorized.
- Exact paths: `host/tests/foundation/test_motor_extraction.py`, `host/tests/foundation/motor_harness.cpp`, `host/tests/control/config_harness.cpp`, `host/tests/control/test_config_activation.py`, `host/tests/control/test_acquisition_configuration.py`; proposed independent provider test `host/tests/contracts/test_local_safety_provider.py` (also covers REQ3).
- Interface: correct each fake declaration/definition of `xSemaphoreTake(SemaphoreHandle_t, uint32_t)` from void to the real SDK's integral success/failure return (BaseType_t-compatible). Return success only after acquisition; implement a zero-wait failed attempt when already occupied without changing lock ownership/count. Preserve existing blocking-call behavior, mutex identity, lock/count invariants and the acquisition harness's `!fake::current()` main-thread assertion. Distinguish zero wait from existing `portMAX_DELAY`; do not silently accept arbitrary waits or erase historical assertions. No production fallback or fake-only implementation branch.
- Concrete evidence: the real new bounded `commitLocalMotor` at `src/control/motors.cpp:330` checks `if (!xSemaphoreTake(motorMutex, 0))`. `/tmp/T11c-safety-authority.log` reports `invalid argument type 'void' to unary expression` for the shared declaration, preventing all eleven actual authority fixture cases from compiling. Declaration locations are foundation/test_motor_extraction.py:25 and control/test_acquisition_configuration.py:324; definitions are foundation/motor_harness.cpp:29, control/config_harness.cpp:24, control/test_config_activation.py:860 and control/test_acquisition_configuration.py:368. Already-integral lifecycle/camera fakes need no amendment.
- Acceptance: actual compiled fake declaration/definition parity, uncontended success and zero-wait contention failure with unchanged lock state, existing blocking users and all historical motor/config/acquisition assertions preserved. Provider passes independently on main before consumer resumes. This is SDK parity, not permission to weaken motion safety.
- Dependency impact: blocks actual control/service integration and full regression. Resolve through the existing contracts owner after its current maintenance; no new card. Resolution SHA: pending.

### REQ-T11c-3 — Explicit positive configured remote safety evidence in authority fixture (unresolved)

- Target owner: existing contracts maintenance with exact serialized historical control fixture grant.
- Exact paths: `host/tests/control/test_authority.py`, `host/tests/control/authority_harness.cpp`, and the independent provider test proposed in REQ2. No other historical control test migration requested.
- Reason: control.md requires safety before every configured nonzero output, including remote drive. The six real motor scenarios (`local`, `usb`, `ota`, `network`, `watchdog`, `typed`) currently establish config/grant/actual STATE then drive100/100 and assert nonzero PWM at authority_harness.cpp:43–45, without any current calibrated sensor/grid observations. Their positive setup must establish that evidence. These are source-confirmed missing inputs; the current focused run stops at the SDK compile failure, so a later positive-PWM assertion failure has not yet been observed.
- Selection: use only accepted actual-header `RRV2_CONTROL_LOCAL_API` literal absent/0 versus1 semantics. Absent/0 preserves the exact previous sources and assertions;1 adds actual local supervisor sources and public immutable sensor/grid collaborators. Malformed/partial declarations fail clearly, never fall back. T11c will publish literal1 only when the actual start/service/retirement implementation and caller tests are complete; the checkpoint has no marker.
- New positive setup: link actual `src/control/local.cpp`, `src/control/local_safety.cpp`, `src/control/explorer.cpp` and accepted `src/estimation/local_grid.cpp` alongside the existing actual authority/motor/config/network sources. Supply the accepted public `sensors::snapshot` and `estimation::snapshot` interfaces with complete caller-backed values: matching actual config Revision, boot/robot identity, applied generation, original acquisition IDs/times, current ready odometry epoch/pose, per-required-ToF health and valid full payload, and known-free bounded grid. Actual `control::serviceLocal()` must admit this evidence before remote drive. Do not forge an internal Permit, replace production safety with a stub, or infer readiness from fresh STATE alone. Fake observations are software evidence, not physical calibration.
- Acceptance: preserve all prior negotiation, assigned ACK, real grant/STATE, positive PWM, moving-reset rejection, stop reason, expired lease, masks0/3 ACK-only STOP, pregrant reset proof and delayed-drive revocation assertions. Add strict independent old/new fixture selection/setup tests on the provider branch without importing unfinished T11c source. New missing/stale/mismatched safety evidence must veto configured motion. T11c additionally owns actual supervisor/app/USB/retirement/timer integration tests; provider synthetic branches are not that acceptance. No wire/grant schema changes and no unconfigured legacy safety migration.
- Dependency impact: blocks meaningful full positive remote integration; provider must independently land before T11c final gates. Resolution SHA: pending.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Physical outcomes remain unvalidated; tooling and procedures only.
- Branch state: Created `task/T11c` from main `691bf78c931e719d3f06737589d14cb760f1f1c0` at `/Users/gbernal/dev/RRV2-T11c`. Start commit contains coordination only; no implementation yet.

## Integrator Q017 provider request

REQ-T11c-1: Actual app has no local-controller loop/start caller and network loss currently invokes unconditional stop. Existing T21d M18 supplies exact optional local lifecycle/explicit USB LOCAL START/STOP and distinct transport retirement provider (see its authoritative maintenance section). T11c owns actual bounded safety/mode/lease implementation and existing schema-derived safety projection, and must exercise actual accepted callers. No configuration activation or reconnect starts local mode. Inactive task remains blocked until accepted provider SHA; no T11c branch/worktree has been created. No acceptance waived or new card. Physical stopping/cliff outcomes pending.

## M18 accepted provider resolution

Accepted M18 merge **6ae61f7e2f890b40858d9eaa9ace0bf12326376b** supplies the actual optional app/USB/local-loop and distinct transport-retirement provider, with root2949/all12/+2/ownership12. REQ-T11c-1 / Q017 composition is resolved; actual safety remains T11c. The serialized T10a network hold is released; its M17 radio projection and existing exact header-emission grant remain accepted. Work only this card's Owns after explicit assignment/rebase; use contracts/interfaces/control.md and transport.md for exact APIs. No automatic local start or replay implementation is granted. Physical outcomes remain pending.

## Unfinished safety checkpoint — 2026-10-01

- Done: Preserved owned draft of a separate bounded canonical SafetyConfig projection, local-only nonreused short authority epochs, pure ToF/floor/grid safety checks, bounded desired local motor commands, configured remote safety admission, wheel-stall/PWM supervision and distinct transport retirement. Eleven actual pure safety/arbiter sanitizer scenarios pass, including explicit local grant, expiry, stale/future/generation/revision/gap/cliff/unknown/obstacle/reverse cases. The draft preserves independent sensor demand ownership and has no local API activation marker. This is not an acceptance submission.
- Next: Wait for accepted REQ2/REQ3 SHAs and root resumption/rebase. First compile and exercise the actual local service with real accepted app/USB/network callers, control config, sensor/grid public observations and timer. Replace draft blocking safety-permit publication through `withStoppedMotorProof` with a bounded owned motor try-once primitive; never hold its lock over snapshots/driver calls. Complete rejection/failure atomicity and actual config/current-revision/metadata race audits; explicit STOP/restart and no automatic boot/config/reconnect start; remote and local expiry/controller stall; wheel stall/cliff/obstacle/stale/unknown grid; actual config-staging abort on transport retirement while safe explicit local may continue. Audit local state after external STOP, acceleration policy for every configured nonzero path and exact permit invalidation. Test unsupported native reserved/path requests and real remote manual/waypoint loss/expiry conservatively; running reserved-path tracker end-to-end host-loss coverage remains its owning T16c/T17 integration, not fabricated authority here. Add stopping/cliff physical validation procedures and measured ABI/static/stack budgets. Only after complete implementation/caller tests define literal `RRV2_CONTROL_LOCAL_API 1`; run full host, all12 and real Plus mode1/CAM mode2 builds, coordination, ownership and final review.
- Gotchas: Safety source is unactivated/unfinished. Pure fixtures prove neither actual app wiring nor physical stopping/cliff thresholds. Floor tolerance0.03m and front-only conservative no-reverse policy are software bounds needing documented physical validation; do not call them calibrated. Local static allocation has a draft <=18432 assertion but actual target compilation/resource evidence is not yet measured. Shared motor fakes currently prevent actual service compilation. Keep old absent-owner/unconfigured behavior and every historical authority/STOP assertion. Do not copy config mirrors into applied proof or fabricate acquisition identity/time. The two requests are independent: SDK parity versus intentional positive-evidence migration. T13b remains untouched/quiescent.
- Branch state: `task/T11c`, worktree `/Users/gbernal/dev/RRV2-T11c`, base main `691bf78c931e719d3f06737589d14cb760f1f1c0`, startup `686327404c6b0f4ca02145a9047a28a3798b2777`. All thirteen intended owned product/test files are included in this WIP checkpoint; no outside edits. Last implementation checkpoint: `da9e56b40bc1e1118bbf8232ce93a71dbe84b70d`; this following documentation commit records its blocked handoff. Requests2/3 unresolved; card blocked, not review. No full host/build/opt-in acceptance claimed. No physical hardware, private config or remote changes. Author will explicitly quiesce with no remaining processes after clean commit.

Checks and development evidence:

- `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups`: exit0, isolated environment; `/tmp/T11c-setup.log`.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/control/test_authority.py host/tests/control/test_acquisition_configuration.py`: **64 passed /27 errors**,32.43s, `/tmp/T11c-initial-control.log`. Initial fake lacks `pdTRUE`; ordinary boolean success check exposed the actual void-signature mismatch. No test waiver or production fake workaround.
- Same exact pytest flags with `host/tests/control/test_local_safety.py host/tests/control/test_authority.py`: **39 passed /11 errors**,32.05s, `/tmp/T11c-safety-authority.log`. All11 new ASan/UBSan pure safety cases passed; all11 actual authority compile errors are the SDK void-return mismatch. Both exited and logs retained; no submitted independent gate consumed.
- Exact full host suite, all12 firmware environments and both native opt-in builds have **not run** on this incomplete checkpoint. They remain mandatory after provider resolution and actual service completion.

- Request-checkpoint hygiene: coordination unittest suite **30 passed**,32.463s; `scripts/agent/check-ownership.sh T11c` **PASS,15 paths** against main base691bf78; `git diff --check` passed. Plan validation belongs to integrator synchronized metadata; local blocked status intentionally precedes ROADMAP. All launched check processes exited. Final documentation commit includes only card/inbox and leaves no intended dirty/untracked files.

## Integrator checkpoint review and queued fixture ownership

Author explicitly quiescent at8eeb7d047d008e6fa48e73ef435053aa1d331b5a (source da9e56b40bc1e1118bbf8232ce93a71dbe84b70d); complete requests mirrored. REQ2/REQ3 are queued to existing contracts owner after current M19, no new card and no acceptance waiver. Full host/builds remain pending. Exact fixture migration must independently pass before this owned consumer resumes.

Read-only peer review found two required fixes in this unfinished draft; no submitted safety gate has run:
- Four separated corridor discs miss occupied cells between samples. At0.1m resolution, pose(.04,.05,0), radius.005, margin.7, v=.3,w=0,horizon.35, occupied cellcenter(.15,.05) falls between checked discs although its cell intersects actual forward travel. Add a sparse-cell regression and continuous swept-volume coverage.
- The same inflation requires negative-x cell(-.05,.15) for default Plus stationary start, while all actual configured rays start at x=y=0 and travel forward, leaving that cell permanently unknown. A synthetic all-free grid masks this failure. Add a cold actual estimator/grid + encoders + configured floor/forward ToF → snapshot → safety/start positive test without overwriting grid cells. Correct swept geometry must preserve unknown-veto semantics for truly affected motion.
- Same-Revision beginReset/finishReset preserves the prior safetyPermit; a new grant/fresh STATE can reuse it before the new grid becomes ready. Invalidate on reset entry, never revive on failed/abandoned reset, and test the public reset→acquire→STATE→drive ordering.

These are draft correctness findings for owned implementation, not a fixture workaround or physical proof. Worker acknowledged all; no edit during quiescence.

### Read-only owned safety implementation direction

Worker19 identifies continuous swept-disc/cell-square geometry as the minimal sparse-obstacle correction. Treat initial footprint separately from newly swept unknown space; do not label unknown cells free. Straight capsule admission should not require maximum-yaw coverage; turns need continuous arcs or a conservative bounded enclosure and remain unavailable where new side/rear space is unknown. Require nonnegative wheel motion absent reverse evidence. Prove real stationary configured-estimator cold start, not synthetic all-free data. Clear permit and active-command bookkeeping in the successful motor-locked beginReset transition, prevent publication during held reset and fence old grid generation/odometry epoch. Failed/abandoned reset cannot restore a permit. Publish only precomputed bounded values through an owned xSemaphoreTake0 try-once helper; no grid/parser/driver work under lock. This is design direction, not code or validation; original acceptance remains.

## M20 accepted fixture resolution

REQ-T11c-2/-3 resolved by accepted merge `1ea1a0346097f91473ba6c3d84f7b522e787497b`: real semaphore return parity and strict optional actual local-service positive evidence with 24x24 grid, no future-time laundering. Root3123/all12/ownership10 pass. Synthetic fixture evidence is not real cold-start or physical proof. Resume owned safety after integrator rebase; all draft correctness fixes remain required.

## M22 accepted grid and fixture resolution

REQ-T11c-4/-5 resolved by accepted merge `9ff191a1669784ac79166aa2cd075e3de622287b` after independent3290/all12/Plus1/CAM2/ownership6. Actual continuous ray traversal now records skipped positive-length cells; strict pre-grid motion fixture preserves rejection. Author explicitly quiescent at04110c6b1d37efc01857d400ceaf81283e7eedb0; integrator will rebase retained work preserving all owned source, then resume required checked-in default cold positive and final gates. No outside edits or safety acceptance waived.

### REQ-T11c-6 — Remaining actual sensor-demand caller source selection (unresolved)

- Target owner: integrator-routed existing contracts maintenance with an exact historical fixture exception; no new card and no T11c outside edit.
- Exact paths: `host/tests/control/test_sensor_policy.py`, only `native_demand_caller`'s source-list assembly at lines244–250; existing `host/tests/contracts/test_local_safety_provider.py` only additive independent coverage of this caller's strict old/new source selection. No production, command body, demand expectation, runtime, or protocol change.
- Evidence: exact full host command on frozen e45d41c268ac14f6a207cf9d213628b4fad6b8ae ended **3345 passed,16 warnings,1 error in528.22s**. `/tmp/T11c-final-full.log` identifies `test_actual_native_app_sensors_are_independent_and_generation_scoped`, fixture line251: undefined `control::startLocal()` and `control::serviceLocal()` referenced by the actual app runtime. The copied prerequisite `actual_configuration_caller` already builds and supplies accepted public snapshot collaborators; this child fixture independently rebuilds its source using a stale six-file control list.
- Minimal change: use existing accepted `config_tests.local_caller_sources(config_tests.local_api_version(build))` for the compiled source arguments instead of the hardcoded six names/prefix conversion. The actual compiled header selector already strictly accepts absent/literal0 versus literal1 and validates signatures. Old0 must retain the same six sources;1 adds actual local.cpp/local_safety.cpp/explorer.cpp and estimation/local_grid.cpp. Do not introduce a new marker, catch a selector error, force1/0, add production weak stubs or replace safety with a fake. Keep copied accepted public sensor/grid collaborators and actual app/network/config/control code.
- Acceptance: preserve every current body/assertion/source adapter apart from this exact source selection: authenticated session-scoped SENSORS, local recording demand, TTL bounds/expiry, captured session generation, invalid requests, STOP independence and fleetStopSession retirement. Add strict independent synthetic old/new selection coverage in the existing provider test without importing unmerged T11c implementation. Existing marker/signature rejection must remain explicit. Provider passes on current main before consumer's final full rerun.
- Dependency impact: sole remaining full-suite integration blocker after accepted M22. All actual checked-in cold safety tests and native builds pass; do not waive this compile error or call the full suite passed. Resolution SHA pending. No submitted independent review gate has run.


Integrator mirror: author efe669ee222e9f3028af931c3058643a07a55b68 explicitly quiescent; final sourcee45d41c, full3345pass/1fixturelinkerror. All physical outcomes pending.

## M23 accepted fixture resolution

REQ-T11c-6 resolved by `c4e907480aeba1f7f00d452322c833494bf77a7f`. Root3300tests/16warnings465.63s/all12/ownership4 passed on stable55e5edf04b533849fd7571038716faee457c49a3/main22a9ade18c142d29745b4d6357b1d68e68c7dc01. All four submitted file blobs preserved after rebase. Host-only fixture scope, no new native opt-in claim; M22 archive remains. T11c author quiescent at efe669e before root rebase/resumption; required corrected full gate still pending.

## Integrator resumption after M20

Rebased to main2f4aaa8 with only card conflicts; all non-card submitted bytes preserved. REQ2/REQ3 resolved by1ea1a0346097f91473ba6c3d84f7b522e787497b. Resume owned safety corrections and complete acceptance. No mapping/navigation implementation authorized.

### REQ-T11c-4 — Existing grid pre-readiness motion characterization (unresolved)

Target: existing contracts owner, exact temporary fixture amendment to `host/tests/mapping/test_local_grid.py`, `SERVICE_MAIN` motion branch around lines231–243, plus independent strict selector tests in the provider's owned test. No mapping production edit, new card or T11c outside edit.

Concrete evidence: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings 'host/tests/mapping/test_local_grid.py::test_actual_grid_control_sensor_service[motion]'` gives **1failed5.30s**, `/tmp/T11c-mapping-motion.log`. Generated integrated.cpp285 asserts `control::dispatchFeature(request,reply).ok()&&reply.events[0].command.result==0`; pytest line337 reports the abort. This branch activates config/grant/STATE and commands motion before constructing the grid whose motion gate it tests. Configured safety must now reject that nonzero request, so supplying positive ready-grid evidence would contradict the scenario.

Proposed strict selection: actual control header literal `RRV2_CONTROL_LOCAL_API` absent/0 retains the complete previous successful-drive, blocked grid activation, stop and subsequent real grid assertions. Literal1 requires successful dispatch with explicit nonzero rejection reply and zero motor output; it must not claim moving-grid exclusion from rejected motion. Then retain subsequent real grid activation/ready/snapshot/demand/provenance assertions. Unsupported/malformed marker fails, never falls back. Preserve every other scenario/source list and unrelated assertion; independent provider tests exercise old/new selector expectations without importing unmerged T11c source. This complements, not replaces, actual T11c positive sensor→grid→safe-motion and moving-reset tests.

Dependency: affected full-suite/acceptance blocked until independently accepted provider SHA; root explicitly permits unaffected owned safety/cold-grid implementation to continue. Resolution SHA pending.

### Resumed development checkpoint after M20

- Done: Read accepted M20; fresh locked own environment sync passed. Draft now covers continuous cell-square sweeps, separate straight/turn envelope admission, motor try-once permit publication, successful-reset permit invalidation and old odometry-generation fence. Actual accepted authority fixture plus pure sanitizer cases: **52passed45.81s**, `/tmp/T11c-resume-focused.log`. API1 now compiles real owner/start/service/retirement through accepted app fixture; final acceptance remains pending.
- Next: Complete actual cold real sensor/estimator start and all fault/timer/reset/caller tests; initial eight new cold tests fail at start admission (13purepass/8failed8.36s, `/tmp/T11c-cold-focused.log`), under active owned investigation. Do not hide this behind a synthetic all-free grid. Fix and audit evidence and geometry, then full gates after REQ4 acceptance.
- Gotchas: No full-gate claim; no physical proof. Acquisition bootstrap uses actual configured estimator mapping demand before local start; tests must demonstrate it. Three original review defects remain subject to actual positive/negative tests. No shared fixture touched.
- Branch state: task/T11c resumed startup410a26e from main2f4aaa8; this checkpoint commits all current owned source/tests plus exact REQ4. Author remains active only on unaffected owned work by explicit root instruction, not quiescent/review.

### REQ-T11c-5 — Exact bounded traversal of actual grid rays (unresolved)

Target: integrator-routed existing maintenance owner with a temporary exact grant, not a new mapping card. Exact paths: `src/estimation/local_grid.cpp` only `LocalGrid::trace` and any directly required local traversal helper; `host/tests/mapping/grid_harness.cpp` and `host/tests/mapping/test_local_grid.py` only additive exact ray-traversal regressions/necessary explicit traversal expectations. No sensor calibration/schema, grid storage/rolling/activation, runtime or other navigation change.

Evidence from actual sensor→configured grid→safety test (`/tmp/T11c-cold-debug.log`, 1failed6.00s): sensor inspection succeeds; continuous straight swept-cell geometry rejects unknown row11/column12, x≈[0,.1],y≈[-.1,0], of the 24x24 grid centered at stationary pose0. Checked-in Plus ToF origins are x=y=0; C yaw-25° plus horizontal zone-19.6875° gives actual ray yaw-44.6875°. A positive-elevation zone at2.8125° and1m yields a valid above-floor hit near(.7101,-.7024), so the ray traverses row11/column12 immediately after its origin. Existing centre-based Bresenham at local_grid.cpp195–226 starts12,12 then advances diagonally13,11, never marking that traversed cell. Radius.1 and configured forward travel plus margin enter previously unoccupied parts of the skipped cell; weakening the safety unknown veto would be wrong.

Required behavior: bounded exact grid traversal over the actual clipped segment, marking every cell actually traversed, with explicit directional half-open boundary/corner semantics. A corner-only contact must not invent free area in an untouched neighboring cell. Preserve conservative hit endpoint occupancy, out-of-grid clipping and no fabricated returns; no ray thickening, blanket initial-footprint clearing, or all-free replacement. Keep traversal bounded by grid dimensions/max existing512 steps and existing allocation/storage limits; preserve complete batch failure atomicity and all boot/config/generation/age/roll assertions. Add horizontal/vertical, shallow/steep, negative boundary-origin, exact corner, endpoint-hit, reversed direction and clipped off-grid regressions. The concrete C ray must mark12,11; genuinely untraversed cells stay unknown, terminal observed obstacle stays occupied. Existing geometrical ray projection remains unchanged.

Dependency: required checked-in cold startup remains pending this provider; root explicitly requested a minimal necessary representation correction for teleop and permits unaffected owned tests using clearly labelled synthetic wider calibrated geometry meanwhile. After independent provider merge, T11c must prove unmodified checked-in geometry through actual estimator/driver snapshots→safe start, no cell overwrite, and retain sparse-obstacle/unknown veto. Resolution SHA pending.


## Pending M22 checkpoint — actual safety/caller implementation retained

- Done: Implemented continuous cell-square swept coverage; stationary footprint handling preserves unknown and occupied distinctions. Actual native local/remote safety now uses committed/applied revision, boot, sensor generation/acquisition metadata, odometry epoch and original pose time. Permit expiry is bounded by that pose's checked watchdog horizon and all freshness deadlines. Local/remote target changes require an adequate straight/turn envelope; publication checks both residual slew and requested endpoints. Two-wheel coordinated slew avoids asymmetric-zero yaw excursions; whole-drive STOP remains immediate.
- Done: Reset entry invalidates prior safety proof. Try-once motor proof/commit never holds a lock over grid/parser/driver work. Bounded release/acquire mailboxes retain a token-fenced local veto and an independent stronger global sensing veto through contention. Next timer/admission/try-proof consumes them; stale local cleanup cannot stop a replacement remote owner. Initial stopped grid reset remains intact while sensing is not ready. Successful explicit stopped local start clears prior wheel faults atomically, so timer-before-first-renew and service-first recovery agree.
- Done: Actual owned tests exercise real sensor worker→configured estimator/grid→local controller, initially idle/no USB or remote acquisition before real mapping demand wakes it, real USB LOCAL START/STOP, real app/network retirement and staged-config abort, independent timer/controller expiry, stale/cliff/stall/generation/reset/clock faults, remote grant expiry/loss/reverse rejection, replacement and busy-veto orderings. Actual native unsupported reservation dispatch remains fail-closed. Synthetic public-snapshot caller tests explicitly cover residual curve envelope narrowing and requested250ms remote leases against100ms sweep at pose ages0/60/110ms with zero margin and sparse obstacle beyond the checked region. No fake internal permit is injected. Procedures and front-only reverse/pivot limitations are in docs/control/local-safety.md.
- Next: Wait for independently accepted M22 and root rebase/resolution SHAs for REQ4/REQ5. Then convert the retained checked-in `default-unavailable` cold regression into the required actual default-geometry positive without overwriting cells; diagnose any rounded floor occupancy explicitly (a labelled on/below-plane synthetic return is permissible, no production geometry workaround). Confirm actual cold start, sparse/unknown veto, and all prior assertions. Run final exact full host suite, all12 production/OTA/bench builds, actual Plus mode1/CAM mode2, updated resource/stack audit, coordination/ownership, complete notes and REVIEW. Do not self-rebase or import unmerged provider code.
- Gotchas: REQ4/REQ5 remain unresolved until root accepts M22; no final full-gate or default-cold completion is claimed. Other actual cold tests use explicitly synthetic ±60-degree A/C calibration, not a substitute for the required checked-in geometry. Source706b815 includes final local-turn and explicit-restart fixes after the development native builds listed below; final native/full matrix must run after provider adaptation. Physical stopping/cliff thresholds, execution timing and stack/heap high-water remain pending; no hardware or operational credentials used. Running reserved-path host-loss remains unsupported/deferred T16c/T17, not proven by a fake reservation. Only T11c→T18a→T18b is authorized; T13b untouched.
- Branch state: task/T11c at /Users/gbernal/dev/RRV2-T11c, merge base main2f4aaa8ff3a9862d0f56592e089f7c5cfe6f3756; resumption410a26e. Source checkpoints2405e9b (mailbox/callers),86e4fe8 (horizon/envelope),706b815 (deterministic restart/local turn). REQ4 checkpoint5661251; REQ5 checkpoint6b41a025. This documentation commit records a blocked, deliberately unfinished checkpoint, never REVIEW. All intended owned changes committed; after hygiene author explicitly QUIESCENT with no remaining processes until root accepts/rebases/resumes.

### Exact development checks (not final acceptance)

All Python runs use `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings` followed by the named owned/accepted test paths.

- Isolated `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups`: exit0, `/tmp/T11c-resume-setup.log`.
- Owned safety + accepted authority first integration:52pass45.81s, `/tmp/T11c-resume-focused.log`. Cold initial13pass/8fail8.36s and exact default1fail6s identify REQ5, preserved in `/tmp/T11c-cold-focused.log` and `/tmp/T11c-cold-debug.log`. Required shared motion1fail5.30s remains `/tmp/T11c-mapping-motion.log` (REQ4).
- Actual real-USB harness initially22pass/18 compile errors16.99s from missing owned generated fleetSendLog declaration; corrected40pass19.65s `/tmp/T11c-usb-real2.log`. Idle-demand bootstrap40pass19.15s `/tmp/T11c-bootstrap.log`; limit/generation44pass19.85s `/tmp/T11c-limits.log`.
- Mailbox/slew development: wrong test member request_id caused22pass/28errors; initial global-veto draft cancelled the initial grid reset,28fail/22pass19.79s; corrected49pass/1slew-fixture fail24.13s. The latter requested0.18m/s under0.15m/s policy, then requested a turn from real cold geometry without turn coverage. Corrected test uses explicitly synthetic public snapshots in the actual app/motor harness; it does not edit or replace the actual cold grid. `/tmp/T11c-veto-slew*.log` and `/tmp/T11c-slew-exact*.log` retained. Corrected50pass20.21s; expanded accepted authority/acquisition run141pass93.56s `/tmp/T11c-corrected-focused.log`.
- Horizon/envelope test draft mistakenly adapted inline source rather than the generated snapshot header, then used pose.x instead of actual pose.x_m; compile failures45pass/6errors and45pass/9errors retained in `/tmp/T11c-envelope.log`, `/tmp/T11c-horizon*.log`. Corrected owned54pass22.30s `/tmp/T11c-horizon3.log`; broader `host/tests/control/test_local_safety.py host/tests/control/test_authority.py host/tests/control/test_acquisition_configuration.py` **145pass72.55s** `/tmp/T11c-horizon-focused.log`. Final local-turn guard54pass21.52s `/tmp/T11c-final-unaffected.log`; final explicit recovery source **56pass21.92s**, `host/tests/control/test_local_safety.py`, `/tmp/T11c-restart-order.log`.
- Confirmed private include/robot_local.h absent, never read/copied. Dummy AGENTS credentials plus `-fstack-usage`, `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`: development all12pass73.884s before mailbox correction; corrected-mailbox all12pass60.694s `/tmp/T11c-corrected-resource-builds.log`. Actual Plus protocol mode1 pass4.358s and CAM mode2 pass7.597s around horizon source (`/tmp/T11c-horizon-plus1.log`, `/tmp/T11c-horizon-cam2.log`). These precede final local-turn/restart adjustments and provider changes; they are not final acceptance builds.
- Measured native resources across eight main board/IMU/OTA variants: local State16,856B; detached global Permit136B; cached SafetyConfig104B; two aligned-u32 mailbox flags8B plus copied token8B. Local State has explicit18,432B ceiling, separate from the accepted estimator32KiB workspace/configuration owner budget. Linker RAM: Plus213,220B, WT901210,324B, CAM212,932B, no-camera208,308B of327,680B; no PSRAM dependency for local safety. Reports `/tmp/T11c-native-resource-audit.txt`, `/tmp/T11c-horizon-plus1-resources.txt`; final measurements must refresh on final source.
- Compiler frames: startLocal288B/serviceLocal304B; inspect592B; corridor304B; segment784B; disc224B; local publish240B; cold readLocalConfig64B/project720B/validate336B/recursive Json parse256B. Validated active schema depth6 bounds the cold projection chain to3,984B including loop144B/USB poll32B/command544B/app wrapper64B/start288B/read64B/project720B/validate336B/seven parser frames1,792B. Conservative corridor chain is below that (about2.1KiB from loop); sensor snapshot/estimator copy chains are separate, not simultaneous. Prebuilt numeric/SHA/libm/RTOS frames are unreported; these are compiler-accounted frames, not physical stack high-water. Actual Xtensa disassembly shows aligned load/store + memw mailbox publication, no retrying byte exchange/u64 atomic. Final budget/proof and physical Q016 remain explicit.
- Coordination `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **32pass20.521s**, `/tmp/T11c-checkpoint-coordination.log`. `scripts/agent/check-ownership.sh T11c`: **PASS16 paths**, `/tmp/T11c-checkpoint-ownership.log`. Diff whitespace passes. Plan validation belongs to root's synchronized metadata; this blocked card can precede ROADMAP. Every launched test/build process has exited and is collected before final checkpoint quiescence.

## Integrator resumption after M22

Rebased to main d7da428 after author04110c6 explicit quiescence. Only two card conflicts resolved preserving both histories; all15 non-card files byte-identical. REQ4/REQ5 resolved by9ff191a1669784ac79166aa2cd075e3de622287b. Resume actual checked-in cold positive, then final fullhost/all12/Plus1/CAM2 and acceptance; no synthetic grid overwrite or new scope.

### REQ-T11c-6 — Remaining actual sensor-demand caller source selection (unresolved)

- Target owner: integrator-routed existing contracts maintenance with an exact historical fixture exception; no new card and no T11c outside edit.
- Exact paths: `host/tests/control/test_sensor_policy.py`, only `native_demand_caller`'s source-list assembly at lines244–250; existing `host/tests/contracts/test_local_safety_provider.py` only additive independent coverage of this caller's strict old/new source selection. No production, command body, demand expectation, runtime, or protocol change.
- Evidence: exact full host command on frozen e45d41c268ac14f6a207cf9d213628b4fad6b8ae ended **3345 passed,16 warnings,1 error in528.22s**. `/tmp/T11c-final-full.log` identifies `test_actual_native_app_sensors_are_independent_and_generation_scoped`, fixture line251: undefined `control::startLocal()` and `control::serviceLocal()` referenced by the actual app runtime. The copied prerequisite `actual_configuration_caller` already builds and supplies accepted public snapshot collaborators; this child fixture independently rebuilds its source using a stale six-file control list.
- Minimal change: use existing accepted `config_tests.local_caller_sources(config_tests.local_api_version(build))` for the compiled source arguments instead of the hardcoded six names/prefix conversion. The actual compiled header selector already strictly accepts absent/literal0 versus literal1 and validates signatures. Old0 must retain the same six sources;1 adds actual local.cpp/local_safety.cpp/explorer.cpp and estimation/local_grid.cpp. Do not introduce a new marker, catch a selector error, force1/0, add production weak stubs or replace safety with a fake. Keep copied accepted public sensor/grid collaborators and actual app/network/config/control code.
- Acceptance: preserve every current body/assertion/source adapter apart from this exact source selection: authenticated session-scoped SENSORS, local recording demand, TTL bounds/expiry, captured session generation, invalid requests, STOP independence and fleetStopSession retirement. Add strict independent synthetic old/new selection coverage in the existing provider test without importing unmerged T11c implementation. Existing marker/signature rejection must remain explicit. Provider passes on current main before consumer's final full rerun.
- Dependency impact: sole remaining full-suite integration blocker after accepted M22. All actual checked-in cold safety tests and native builds pass; do not waive this compile error or call the full suite passed. Resolution SHA pending. No submitted independent review gate has run.

## Final integration attempt / REQ6 blocked handoff

- Done: Read current AGENTS/ROADMAP/card/contracts/decisions and accepted M22 resolution; own locked Python3.12 environment sync passed (`/tmp/T11c-M22-setup.log`). Actual checked-in default cold geometry passed1test6.36s with existing floor/forward synthetic driver bytes, no rounding change or cell overwrite. Removed the temporary ±60-degree calibration mutation from every real cold test; all fault/race cases now use the unchanged checked-in sensor geometry. Actual owned safety plus accepted grid suite **288pass40.39s**, `/tmp/T11c-M22-owned-grid.log`. Source frozen and committed e45d41c268ac14f6a207cf9d213628b4fad6b8ae.
- Done: Exact full command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` completed **3345passed/16warnings/1error528.22s**, exit1, `/tmp/T11c-final-full.log`. Sole linker failure is REQ6 above; all test bodies that ran passed. This is an author integration failure, not a submitted REVIEW or quota-consuming independent gate. All prior development failures remain documented; no hidden waiver.
- Done: Private include/robot_local.h confirmed absent, never read/copied. Exact all12 AGENTS environments with non-operational credentials and additional `-fstack-usage`: **12pass83.201s**, `/tmp/T11c-final-builds.log`. Actual Plus `-DRRV2_PROTOCOL_MODE=1` **pass8.036s** `/tmp/T11c-final-plus1.log`; actual CAM mode2 **pass8.236s** `/tmp/T11c-final-cam2.log`. No native source changed during or after these gates.
- Done: Final native ABI/static/compiler/disassembly reports cover all8 main variants and both opt-ins: `/tmp/T11c-final-native-resources.txt`, `/tmp/T11c-final-plus1-resources.txt`, `/tmp/T11c-final-cam2-resources.txt`. Workspace16,856B, Permit136B, cached SafetyConfig104B and mailbox16B are unchanged; all mailbox flags are aligned32-bit release/acquire loads/stores with token copy before acknowledgment, no retrying RMW/u64 atomics. Linker RAM Plus213,220/WT901210,324/CAM212,932/no-camera208,308 of327,680B. Final frames match the retained bound: start288/service304/inspect592/corridor304/segment784/disc224; motorEnvelope80B; cold validated-config USB chain3,984B excludes prebuilt library frames. Resource table and physical qualification procedures are committed in docs/control/local-safety.md. Physical timing/high-water/cliff/stopping measurements remain pending; no fabricated readiness or hardware results.
- Done: Final coordination **32pass20.690s**, `/tmp/T11c-final-coordination.log`. Ownership **PASS16 paths** on base d7da42894d36bf2cd6f12e6f34dbaa1a65c5cabc, `/tmp/T11c-final-ownership.log`; whitespace and clean intended scope verified. Root owns synchronized plan validation; no ROADMAP edit.
- Next: Route the one exact REQ6 fixture amendment through the existing owner, accept it on main, then root rebase/resume. Rerun the formerly failing native-demand caller and exact full host/all12/+2 gates on final integrated source as required; retain current safety/cold tests/source. Only then commit REVIEW. Do not start T18 or edit T13b; current user path remains safety→API→teleop.
- Gotchas: REQ4/REQ5 are resolved by9ff191a1669784ac79166aa2cd075e3de622287b; they no longer block. The only new block is an omitted source list in an outside historical test. Never fix it with a production fallback or implicit Owns expansion. Front-only reverse/pivot/unsupported reserved-path limitations and pending physical qualification remain explicit. All launched processes have exited/been collected; no full pass or review claim.
- Branch state: task/T11c, existing /Users/gbernal/dev/RRV2-T11c; root resumption f8e14a44504f2e36bf59b6bfda74047fe50902a6 on main d7da42894d36bf2cd6f12e6f34dbaa1a65c5cabc. Final source/test commit e45d41c268ac14f6a207cf9d213628b4fad6b8ae; following documentation-only checkpoint includes complete REQ6/resource evidence. Card blocked, not review. After final clean/ownership verification author explicitly QUIESCENT/no further commands until reassigned.

## Integrator final resumption after M23

REQ6 resolved by c4e907480aeba1f7f00d452322c833494bf77a7f; all prior REQ1–5 resolved. Root rebased quiescent efe669e onto mainc09ee1d with one card-only conflict preserving both histories; all15 non-card bytes unchanged. Repeat formerly failing actual-demand test and fullhost/all12/Plus1/CAM2 checks, then REVIEW/quiescence. No source change or acceptance waiver authorized by rebase.


## Final REVIEW handoff after accepted M23 — 2026-10-02

- Done: All requests REQ1–6 are resolved. Latest REQ6 resolution is accepted M23 `c4e907480aeba1f7f00d452322c833494bf77a7f`; M22 `9ff191a1669784ac79166aa2cd075e3de622287b` resolves REQ4/5 and M20 `1ea1a0346097f91473ba6c3d84f7b522e787497b` resolves REQ2/3. Historical unresolved headings and failed runs above describe their original checkpoints, not current blockers. Fresh locked Python3.12 setup (`UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups`) passed, `/tmp/T11c-M23-setup.log`. No production or test source changed after the root rebase.
- Done: Formerly failing actual sensor-demand caller now passes **1 test in9.98s**, `/tmp/T11c-M23-demand.log`, using `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/control/test_sensor_policy.py::test_actual_native_app_sensors_are_independent_and_generation_scoped`. Exact full command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` passes **3356 tests,16 warnings in521.24s**, exit0, `/tmp/T11c-M23-full.log`. This includes the unchanged checked-in cold sensor→grid→safe-start composition, sparse obstacle/unknown veto, reset/captured-owner/lock-contention races, independent expiry, wheel faults, both explicit restart orderings and retained demand/authority behavior. The prior3345pass/1error run remains intact at `/tmp/T11c-final-full.log`; it is not relabelled green.
- Done: Confirmed private `include/robot_local.h` absent before builds, never read/copied. All twelve AGENTS environments pass **79.650s**, `/tmp/T11c-M23-builds.log`: `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`. Environment was `RRV2_OTA_PASSWORD=rrv2-build-check-only` and AGENTS non-operational Wi-Fi/token/OTA build defines plus `-fstack-usage`. Actual Plus `pio run -e rrv2` with additional `-DRRV2_PROTOCOL_MODE=1` passes **8.097s**, `/tmp/T11c-M23-plus1.log`; actual CAM `pio run -e rrv2_cam` with mode2 passes **8.011s**, `/tmp/T11c-M23-cam2.log`. No uploads, private credentials or hardware.
- Done: Refreshed actual native ABI/compiler/disassembly reports across all eight main board/IMU/OTA variants and both opt-ins: `/tmp/T11c-M23-native-resources.txt`, `/tmp/T11c-M23-plus1-resources.txt`, `/tmp/T11c-M23-cam2-resources.txt`. Local State16,856B (18,432B explicit ceiling), detached Permit136B, cached SafetyConfig104B, aligned mailbox flags8B plus token8B. Linker RAM Plus213,220B/WT901210,324B/CAM212,932B/no-camera208,308B of327,680B; no local-safety PSRAM dependency. Start/service frames288/304B, inspect592B, corridor304B, segment784B, disc224B, motorEnvelope80B. Compiler-accounted cold validated-config USB chain3,984B is unchanged; prebuilt numeric/SHA/libm/RTOS frames and physical stack/heap high-water are not measured. Actual mailbox disassembly retains aligned32-bit release/acquire publication and token-copy-before-ack, without retrying RMW or64-bit atomics. Documentation/procedures in `docs/control/local-safety.md` remain current.
- Done: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'` passes **32 tests in33.956s**, `/tmp/T11c-M23-coordination.log`. `scripts/agent/check-ownership.sh T11c` passes **16 paths** against merge base `c09ee1db5be7d58a546cc9c5a65fc28b63d4337c`, `/tmp/T11c-M23-ownership.log`. Whitespace passes; no intended untracked files. Integrator runs plan validation on synchronized metadata; this branch-local REVIEW intentionally precedes ROADMAP.
- Next: Integrator rebase/review and independent full regression/all12/+2 gates, then merge and release the lane if accepted. Author must not start T18 or touch retained T13b without reassignment. Latest user scope remains T11c→T18a→T18b followed by final gate/handoff and stop.
- Gotchas: Physical stopping-distance, cliff thresholds, execution timing and stack/heap high-water remain pending, with procedures only. Front-only reverse/pivot requests remain vetoed when their swept region is unknown. Native reserved-path tracking is unsupported/fail-closed; genuine running-reservation host-loss coverage belongs to deferred T16c/T17 and is not claimed here. No automatic boot/config/reconnect motion and no fabricated calibration/identity/readiness. No remaining software/provider blocker is known.
- Branch state: `task/T11c` in `/Users/gbernal/dev/RRV2-T11c`; base `c09ee1db5be7d58a546cc9c5a65fc28b63d4337c`, resumed HEAD `9d2a76130e047fc610d331d95f8ae633dc9afbe6`. Final source/test commit after rebase is `6e12f7c0d8865cd99e677f1087d3340298d72761` (byte-identical implementation to prior e45d41c); the final review commit changes only this handoff and task decision inbox. All launched setup/test/build/resource/coordination sessions have exited and been collected. After final clean/ownership verification the author explicitly enters QUIESCENT with no running processes and no further commands/edits/amends until reassigned. Card is REVIEW, never author-marked done.

## Integrator acceptance

- Accepted source `1770f0823dd584cc4cff879c44e0000d0db01e6a`; tested main `4cce02158262871fedf423844ebf492497072017`; merge `9f3b0b63b29b2ce127dc0099852fa16137417bd7`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T11c.json`. Physical evidence remains pending where applicable.
