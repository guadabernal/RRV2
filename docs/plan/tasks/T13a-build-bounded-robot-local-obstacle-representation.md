# T13a – Build bounded robot-local obstacle representation

Status: in-progress | Lane: mapping | Branch: task/T13a
Depends on: T12b, T11b
Original task: 13

Owns (may edit):
- `src/estimation/**`
- `include/estimation/**`
- `host/tests/mapping/test_local_grid.py`
- `host/tests/mapping/grid_harness.cpp`
- `docs/plan/tasks/T13a-build-bounded-robot-local-obstacle-representation.md`
- `docs/plan/decisions/T13a/DECISIONS.md`

Reads (context only):
- `include/sensors/service.h`
- `contracts/interfaces/sensors.md`
- `contracts/interfaces/`
- `contracts/config/`
- `host/rrv2/mapping/`
- `src/sensors/`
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

Goal: Implement a small rolling obstacle grid/local estimator behind the frozen firmware interface. Accept immutable sensor/odometry snapshots and publish uncertainty and memory limits to local control.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Current firmware has no local map; host LiveMap allocates a fixed 300x300 float grid at default 6 m/2 cm. ESP32 variants differ in PSRAM availability.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add native tests for rolling origin, ray updates, unknown space, bounded memory, and reset on boot/config changes.
- Measure host-harness allocation bounds and firmware build size; do not claim real-time hardware performance.
- Keep all driver and motor-policy edits in their owner lanes.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T13a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T13a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: Created `task/T13a` from main `bd88f4ac9a8cb45dfcb71fa56b6d5adb29b476f0` at `/Users/gbernal/dev/RRV2-T13a`. Start commit contains coordination only; no implementation yet.


## REQ-T13a-1 — actual configured acquisition projection/application (Q013)

- Target owner: existing control/sensor owner maintenance, assigned/serialized by integrator; no new card. Exact proposed production paths: `include/control/configuration.h`, `include/control/config_validation.h`, `src/control/config_validation.cpp`, `include/control/service.h`, `src/control/service.cpp`, `include/sensors/snapshot.h`, `src/sensors/service.cpp`. Owner-local actual integration tests may use a new `host/tests/control/test_acquisition_configuration.py` and its embedded native harness; preserve prior T04b/T05a/T11b tests. Shared contract clarification is separately requested in REQ2. These paths are not granted to T13a.
- Evidence: `sensors::ConfigSnapshot` is an opaque forward declaration and `sensors::configure` always returns NOT_READY. Accepted T11b publishes truthful boot-local driver observations but no calibrated revision. `control::configuration::Snapshot` retains a validated canonical document, but `Values` projects only motor/controller/network fields. Actual geometry/drive dimensions/ToF settings/mapping budgets are unavailable through a bounded public projection. T13a must not parse private control workspace, treat the active hash or USB mirror as sensor application proof, or report a permanently unavailable configured path as complete.
- Minimal control projection: add a bounded detached owner value, proposed `control::configuration::LocalConfig`, and loop-only `protocol::Result control::readLocalConfig(LocalConfig&)`. It is obtained only from the current active validated canonical document using the existing bounded native parser/validation workspace. Include robot_id/full Revision; left/right wheel diameters, counts per revolution and encoder signs, track width and declared side mapping; at most three ToF entries keyed by actual A/B/C slots with per-sensor revision, translation/quaternion and the complete existing ToF zone model; configured ToF rate; existing `policy.memory.local_grid_bytes` and `policy.motion.obstacle_freshness_ms`. Preserve existing geometry/evidence/build/slot checks, binary64 calibration precision and fail-unchanged output. Existing native validation rejects swap_sides=true; do not silently add swapped-side support or double-apply raw encoder signs. No new JSON fields/schema or wire packet is requested. Native grid dimensions/resolution can be explicit bounded algorithm parameters; no fabricated physical mounting defaults.
- Minimal sensor input: define concrete bounded `sensors::ConfigSnapshot` from that validated projection (a copied LocalConfig wrapper is acceptable, avoiding a second independently derived geometry/revision). `configure(config,barrier)` must match an actual current loop-owned projection, not trust a caller-set calibrated bool or a forged matching hash. Apply the covered ToF resolutions (`rows*columns`) and representable configured rate to every configured present ToF on the existing I2C owner, retaining complete applied readback. Missing required slots, unsupported rate/resolution combinations, partial setter/readback failure or changed binding must not produce calibrated proof. Clarify disabled/zero and fractional rate behavior explicitly: no silent rounding or promise of a rate the driver did not apply. Unrepresented legacy driver fields remain actual readback metadata, not newly invented configuration fields.
- Bounded async semantics, proposed to preserve the existing Result signature: one reserved copied configuration request/result; exact same request+barrier polls idempotently, BUSY while pending, Ok only after complete successful readback plus final proof, and explicit terminal error on failure. A different request while occupied returns BUSY without hidden admission. Completion storage cannot be overwritten before the captured loop caller observes it. This is separate from the four USB ordinal/completion slots; no fabricated USB ACK, task replacement, unbounded retry or loop wait for I2C. If an equivalent small explicit submit/result API is preferable, freeze it in REQ2 before consumer implementation; never conflate admission with application.
- **Thread/authority boundary:** all `control::readLocalConfig`, `beginReset`, `validateReset`, `finishReset` and active-document access stay on the main loop. Control parser, engine and arbiter are loop-serialized; the acquisition worker must not call them. The loop validates/copies the exact current projection and real control-issued barrier before queueing; worker performs only copied driver work and publishes a bounded completion tagged with the request and actual sensor generation. On polling completion, the loop revalidates the original barrier/current active projection and unchanged sensor generation before calibrated revision publication under sensor-owned bounded synchronization. No lock spans I2C. T13a can use the existing begin/validate/finish public reset ports; do not invent another issuer or infer stopped proof from structural ResetBarrier.
- Proof lifecycle and bounded abandonment: pending completion must validate the original issued barrier before commit. A successful `finishReset` consumes that barrier; subsequent samples retain committed calibration evidence while the active configuration and applied sensor generation remain unchanged, without requiring the consumed barrier to validate forever. Failure, caller abandonment or cancellation must release/abort the admitted reset state through bounded existing safe STOP/finish semantics, so an unobserved completion cannot strand authority indefinitely. Tests cover success followed by further calibrated samples, pending STOP/config cancellation, and bounded failed/abandoned-request cleanup; cleanup must not finish a replacement barrier.
- Late completion fencing: STOP/config changes can invalidate the control barrier while I2C is live; they must prevent a late success from publishing calibrated Revision. USB changes affecting covered settings, recovery, failed readback, new sensor generation or newer configuration also invalidate old calibrated proof. Snapshot publication must never combine new applied revision with pre-boundary samples. Existing unconfigured/legacy acquisition remains available without revision proof. Physical changes already made before failure need not be magically rolled back: expose unavailable calibration and retire incompatible data rather than false success. Do not publish optional connected wire Stamp from a later session.
- Provider acceptance: independently passing actual control projection and actual sensor worker tests for configured positive application/readback, exact output on malformed/unavailable projection, heterogeneous A/B/C geometry and settings, missing/unsupported slot/rate, forged/stale barrier, idempotent repeated polls and full capacity, worker delay, STOP and active-config replacement during a held driver call, USB/recovery invalidation, readback failure, and late completion rejection. Prove control callbacks run only on loop, driver calls only on worker, and no proof/publication lock spans I2C. Existing stopped/motion/USB/independent-demand semantics remain covered; simulated configured success is not physical calibration evidence.
- Dependency impact: blocks configured native integration/readiness for T13a and downstream T11c until accepted provider SHA is recorded. Pure owned rolling-grid algorithms/tests can be developed independently after integrator approval, but cannot substitute for complete configured service integration. Resolution: **pending**.

## REQ-T13a-2 — native offline grid metadata and exact lifecycle fixture migration

- Target owner: existing contracts maintenance; exact paths `contracts/interfaces/estimation.md`, `contracts/interfaces/sensors.md`, `host/tests/foundation/test_firmware_lifecycle_seams.py` (only the estimator/navigation default lifecycle characterization and necessary exact public fake/link support), and additive provider regressions in `host/tests/contracts/test_local_grid_provider.py`. No protocol/types.h, wire Stamp or JSON schema expansion requested.
- Native metadata gap: estimation.md's planned GridSnapshot requires a shared full Stamp, but `protocol::Stamp::valid` permits legacy or connected+acquisition identity and rejects boot-only identity. The public `diagnostics::snapshot().identity` can provide actual device boot identity offline, but it cannot be relabelled as connected or used as a valid shared Stamp. T11b's accepted sensor observation metadata is already native/local and its optional wire Stamp can be absent. Clarify the same distinction for native local Estimate/GridSnapshot with sensor-owned/mapping-owned concrete types, retaining all shared host/wire Stamp semantics.
- Proposed native shape: bounded mapping-owned observation metadata explicitly contains actual `protocol::BootIdentity`, nonreused local acquisition/generation and checked `acquired_us`, applied Revision and odom epoch when available; optional full wire Stamp only when genuinely supplied. Grid snapshot owns detached signed8 cells in caller-provided bounded storage, complete applied Revision/grid_revision/odom_epoch, origin/resolution/dimensions and explicit status/unknown age, with no partial output on capacity/contention failure. Offline native readiness can use real boot-scoped device-time observations and matched applied calibration without inventing a fleet session. Unknown boot/time/calibration remains unavailable. Owner types remain under include/estimation/**; no opaque protocol extension is needed.
- Freeze REQ1's concrete control projection and configure admission/completion/revalidation semantics in sensors.md. Preserve Q013's fail-closed rule until genuine applied proof exists, but include an actual positive configured path rather than permanently returning NOT_READY. T13a will align current public StateSample raw encoder observations with the same applied Revision and sensor acquisition clock; it will not treat receipt time as acquisition or forge physical uncertainty/calibration.
- Existing lifecycle fixture evidence: `test_default_estimation_navigation_hooks_are_inert` links only actual estimation/service.cpp, navigation/service.cpp and a tiny main with heap-trapping new, requiring100 calls to do no work. Activating the assigned native service adds legitimate reads of public snapshot/config/state/boot/clock providers and may add owned local_grid.cpp to the complete estimator source list. This requires an explicit compatibility migration, not a production test-only fallback or hidden helper that never runs.
- Proposed fixture migration: select explicit old/new expectations from a real estimator public implementation declaration, e.g. exact integer `RRV2_LOCAL_GRID_API == 1`; absent/0 retains the old inert source/behavior. Malformed/unknown declarations reject. Worker-independent new branch links the actual owned estimator service/grid plus minimal public collaborators returning unavailable configuration/sensor/state/boot evidence and deterministic monotonic time. It still traps heap allocation and motor/driver calls, preserves navigation inertness, and proves repeated unconfigured begin/service remains bounded/unready with no invented grid. Synthetic declaration/provider tests pass independently on current main; T13a later supplies actual configured positive runtime/native tests. Preserve all unrelated camera/lifecycle assertions and source coverage.
- Dependency impact: blocks native API freeze and actual lifecycle integration tests until accepted provider/fixture merge. No permission to edit shared tests is inferred; no new prerequisite card. Resolution: **pending**.

## Initial investigation handoff

- Done: Read AGENTS/ROADMAP/card, current sensors/estimation/mapping/config contracts, accepted T11b snapshot/driver paths, control projection/reset/state APIs, native validator, host calibrated geometry/grid oracle, relevant source-map/boundaries/decisions/integration and QUESTIONS Q013. Confirmed existing real control proof ports and actual offline diagnostic identity, but no configured acquisition projection/application or native offline grid Stamp contract. Recorded exact owner requests; no production implementation or test edits.
- Next: Integrator routes REQ1 through the now-free existing control owner maintenance and REQ2 through existing contracts after serialized amendment. Continue this same card after accepted provider resolution; implement bounded rolling grid/native odometry/projection and actual service integration, then complete all acceptance/fullhost/all12/actual Plusmode1/CAMmode2/coordination/ownership. No new split or scaffold card.
- Gotchas: Never call loop-owned control/parser state from the worker, never hold a proof/publication lock over I2C, never infer applied calibration from a hash/mirror or stopped proof from a structural barrier, and never fabricate a connected Stamp from offline boot identity. No permanent NOT_READY-only completion. Explicit unknown cells/pose age remain unknown; no motor policy or driver changes are authorized in this tree.
- Branch state: `/Users/gbernal/dev/RRV2-T13a`, `task/T13a`, base main `bd88f4ac9a8cb45dfcb71fa56b6d5adb29b476f0`, helper startup `ad5713c92eb68d4afea2fd6d74f32365a942da56`. Isolated locked Python3.12 setup passed (`UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups`, `/tmp/T13a-setup.log`). Request-only owned card/inbox changes; no full implementation/gate result claimed. Final request checkpoint SHA and hygiene results follow before explicit quiescence.

- Checkpoint verification: coordination command `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'` passed **30 tests** in20.094s (`/tmp/T13a-requests-coordination.log`); `scripts/agent/check-ownership.sh T13a` passed **2 owned paths**; `git diff --check` passed. No product implementation exists, so full host/build gates are not claimed at this blocked request checkpoint. No owned background processes remain. The committed request checkpoint is the commit containing this handoff; its exact SHA is returned to the integrator.

## Integrator routing

Checkpoint6a0be0abca1bbed1fc63a2e51ef993d50f94451d explicitly BLOCKED/QUIESCENT, no product edits. REQ1 assigned existing accepted T11b M1 exact control/sensor provider paths and actual tests. REQ2 queued for existing contracts T21d M13 after M12 acceptance; no concurrent shared-card amendment. Request semantic boundary is approved here; wire/schema remain unchanged. T13a stays paused until accepted provider SHAs and explicit resumption. No new card or calibrated/physical claim.

### Integrator finalizer clarification

Keep one final consumer of the real barrier and the existing Result API. sensors.configure may publish truthful applied/readback/current-config calibration evidence while the real stopped barrier remains held; this does not activate the grid or grant motion. Ok leaves the barrier unconsumed. T13a prepares all local state, completes successful sensor configuration, calls existing control.finishReset once, then performs a synchronous non-failing prepared grid commit only on Ok. No new commitConfiguration or consumed-barrier query is required. Current applied calibration may remain true after legitimate barrier consumption; it is not proof of grid readiness. Pending STOP/config invalidation before final configure poll rejects late calibration publication. T13a must release/retire a failed or abandoned operation through existing legitimate loop-owned control cleanup and publish no ready grid; physical settings already applied need not be falsely rolled back. No indefinite held barrier is accepted.

## Integrator limited independent kernel assignment

REQ1/REQ2 still await accepted T11b M1 and T21d M13. Author is explicitly quiescent after read-only design prep; root now authorizes independent actual rolling-grid/odometry/ray math and owned sanitizer/oracle tests only, within include/estimation/local_grid.h, src/estimation/local_grid.cpp, host/tests/mapping/test_local_grid.py, host/tests/mapping/grid_harness.cpp, this card/inbox. Keep current service.h/service.cpp inert and do not declare RRV2_LOCAL_GRID_API until actual providers are accepted and full service integration is assigned. Do not import unmerged provider implementation or depend on unaccepted concrete types; pure owner values and already approved D306 snapshot constraints suffice.

Implement required bounded cells/unknown/rolling/ray/aging/odometry behavior as actual reusable task implementation, not a new scaffold card. Preserve binary64 geometry and original observation provenance; checked time/counter/generation arithmetic, finite inputs and explicit gaps. Record allocation/storage bounds and positive/negative tests. A kernel alone cannot satisfy full card acceptance or configured readiness. Commit a clean checkpoint with unresolved requests and explicitly quiesce when asked so the same worker can return to final M1 checks once M13 lands. No changes to another tree or provider/driver/motor/shared file. Fullhost/all12/opt-ins/review remain required after complete configured service integration.

## Limited pure-kernel checkpoint (2026-10-01; not review)

- Done: Implemented the reusable pure native kernel in local_grid.h/cpp with caller-owned nonoverlapping signed-byte cell/scratch buffers, full-window aging, bounded rolling overlap, clipped Bresenham rays, unknown space and saturating occupancy. Complete input validation precedes batch mutation. Per-slot IDs/times preserve actual boot/full Revision/generation provenance; stale/foreign/replayed input and failed snapshots leave outputs unchanged. Pure reset retires prior observations, and same-boot reset requires a newer odometry epoch. Grid revisions and odometry epochs fail closed at exhaustion. This is mathematics and storage, not a control-authorized reset API.
- Done: Added binary64 calibrated first-target projection matching the unchanged host geometry oracle, including signs/axes, A/B/C layouts, rigid transforms, floor exclusion, range bounds and statuses5/9. Added half-range differential-drive odometry matching the unchanged host encoder oracle, actual-anchor-only initialization, sixteen bounded history entries and bracketed linear-position/shortest-yaw interpolation. Current valid-identity count ambiguity/jump or >500ms interval latches unknown; later plausible counts cannot recover it without explicit reset. Malformed/stale/foreign observations do not mutate the prior valid chain. The numerical max_step_m bound is not measured velocity or physical uncertainty.
- Done: Refreshed isolated dependencies with `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups` (51 resolved/50 checked). First focused run passed41 tests in3.79s (`/tmp/T13a-kernel-first.log`). After additive reset/time cases, `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -s -p no:cacheprovider --disable-warnings host/tests/mapping/test_local_grid.py host/tests/mapping/test_geometry.py host/tests/mapping/test_time_frames.py` passed **208 tests in8.28s**, including **43 new tests** (`/tmp/T13a-kernel-focused.log`). Native code runs under ASan/UBSan, strict compiler warnings and a C++ heap-allocation trap. Eight seeded odometry traces and sixteen geometry/layout combinations use actual unchanged Python oracle code. No test failure occurred in this limited checkpoint; draft review added sticky discontinuity handling and expanded two-anchor history to sixteen before final focused verification.
- Done: Measured host ABI storage: LocalGrid216 bytes, LocalOdometry744 bytes including sixteen anchors, maximum256x256 grid owner plus two buffers131288 bytes. The pure projection function also uses a bounded64-Ray staging array (2560 bytes on this ABI); caller-owned output rays/snapshot backing and service state are separate. The future service must charge all concurrent owner/backing/scratch storage to its concrete configured/compiled budget and choose smaller dimensions when necessary; these numbers do not demonstrate fit in every board configuration. All hot kernel operations allocate no heap. Coordination command `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'` passed **30 tests in19.053s** (`/tmp/T13a-kernel-coordination.log`). Diff whitespace and ownership checks passed; final hygiene follows this handoff commit.
- Next: Wait for accepted provider SHAs and root resumption. Implement actual native service activation using current boot identity, detached control projection, real beginReset/configure polling/finishReset single finalizer, bounded preflight/prepared grid commit, and captured failed/abandoned barrier cleanup. Decode complete ToF wire bodies, align each applied generation/Revision/acquisition with actual STATE history, transform base rays using interpolated odometry and preserve unavailable/gap state. Audit service counter/recovery/clock/revision transitions, independent demand and capacity/contention behavior with actual positive/negative/race source tests. Ensure reset success alone cannot invent a fresh anchor. These remain unfinished acceptance, not optional follow-ups.
- Next: Final service implementation must run the exact full host regression, all12 dummy firmware builds, actual Plusmode1/CAMmode2 builds, final allocation/build-size evidence, coordination/ownership and clean review handoff. Parent explicitly authorized omitting these expensive full-card gates for this deliberately incomplete pure-kernel checkpoint; none is claimed passed here. No firmware physical timing, I2C, stopping, thermal or calibration evidence is inferred.
- Gotchas: REQ-T13a-1/-2 remain **unresolved** until their accepted main SHAs are recorded. Neither retained T11b nor unaccepted M13 source was imported or edited. service.h/service.cpp remain byte-unchanged and inert, and no RRV2_LOCAL_GRID_API marker is declared. Kernel copies are owner-loop operations; cross-task atomic snapshot publication must be supplied by the eventual service. A detached native boot value is not a valid shared wire Stamp or motion/configuration proof. Interpolation remains an explicit bounded model, not a guarantee of physical trajectory. Kernel snapshots can contain all unknown cells after empty observations or expiry; zero fields/unknown cells never establish obstacle-free motion.
- Branch state: `/Users/gbernal/dev/RRV2-T13a`, `task/T13a`, base main `164123848d844b523c72bba760ba3e41ed171acb`, root resume `fc1d78416aff459491a0d7d31b47c574aacf5f5c`; implementation commit `5b1ec71` (exact SHA returned in handoff). All intended changes are in the four explicitly granted kernel/test paths plus this card/inbox. This is a **blocked, unfinished checkpoint**, not review or complete acceptance. No own test/build process remains running; after final clean hygiene/commit the author explicitly quiesces for requester-card/provider updates and serial reassignment.

## Integrator kernel checkpoint and REQ2 resolution

Checkpoint033f50b0ab53d8c945a22d62cd2c8ce043b6b565 explicitly BLOCKED/QUIESCENT, source5b1ec719a66e90c284008244adc44748f3218b84;208focused/43new sanitizer-oracle checks, coord30, ownership6 clean. Actual service remains inert; no full acceptance/build claim. Root review's discontinuity concern resolved with sticky gaps and16-anchor bounded interpolation.

REQ-T13a-2 resolved by accepted M13 mergec2fce47794092a5a0cf29d8e1f3b4d46a47e7e97 (root2433/all12/ownership10). REQ1 still awaits accepted T11b M1 actual provider. Preserve this tree without further implementation until explicit root resumption; same author returns to M1 final tests. Kernel snapshot currently omits final service status/readiness/acquisition metadata; add complete approved native metadata during final service integration, never infer calibrated readiness from pure algorithm tests.

## Integrator limited native payload completion while M1 awaits integration

Resume only the existing pure kernel and its tests, exact four previously granted local_grid.h/local_grid.cpp/test_local_grid.py/grid_harness.cpp paths plus own card/inbox. Complete required bounded full ToF-body decoding/validation from accepted fleet wire definitions and approved native snapshot metadata/status in pure owner values; test malformed/truncated/oversized payloads and unchanged outputs, first-target/layout/slot consistency, nonreused acquisition/generation provenance and true unknown status against the existing host decoder/oracle. No unmerged M1 imports, service.h/service.cpp edits, lifecycle marker, driver/configuration activation or calibrated readiness claim. If a pure helper is unnecessary, retain existing implementation rather than fabricate work. Keep actual service integration and all complete-card acceptance pending accepted M1. Commit a coherent checkpoint and quiesce before root rebases/resumes actual provider integration. No new card or scope outside the same four kernel files.
