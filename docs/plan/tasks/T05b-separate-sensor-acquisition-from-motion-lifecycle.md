# T05b – Separate sensor acquisition from motion lifecycle

Status: done | Lane: control | Branch: task/T05b
Depends on: T05a, T07b
Original task: 5

Owns (may edit):
- `src/control/**`
- `src/sensors/**`
- `include/control/**`
- `include/sensors/**`
- `host/rrv2/control/**`
- `host/tests/control/test_sensor_policy.py`
- `host/tests/mapping/test_time_frames.py`
- `docs/plan/tasks/T05b-separate-sensor-acquisition-from-motion-lifecycle.md`
- `docs/plan/decisions/T05b/DECISIONS.md`

Reads (context only):
- `host/rrv2/control/`
- `src/sensors/`
- `contracts/interfaces/`
- `host/rrv2/mapping/`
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

Goal: Implement independent acquisition demand and motion state through the service interfaces. Correct per-robot exploration configuration and gate map reset through control before issuing a map operation.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original halt at fleet_server.py:487 switches sensors off; explore at :399 reuses the first cfg; reset_map at :478 replaces live odometry without stopping a mission. main.cpp:1128 idles sensors after host demand disappears.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add heterogeneous group tests for A/B/C and A/B/no-center layouts.
- Assert stopping/takeover can preserve acquisition and mapping demand; idle policy remains explicit.
- Test reset while moving is rejected or completes a verified hold first; mapping code remains owned by mapping.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T05b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T05b-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: Created `task/T05b` from main `45c504c152d78d6e51aa8a9e523c5a8300e02cc7` at `/Users/gbernal/dev/RRV2-T05b`. Start commit contains coordination only; no implementation yet.

## REQ-T05b-1: exact legacy characterization migration

- Target owner: existing contracts T21d maintenance, as serialized by integrator. Exact file `host/tests/foundation/test_host_control_extraction.py`; migrate only `test_group_explore_reuses_first_profile_config`, `test_waypoint_keeps_original_live_pose_across_sensor_drain`, and `test_reset_during_motion_preserves_goal_explorer_sensor_and_commands`, plus narrow local assertion-selector helpers/independent selector tests. Unresolved; no resolution SHA. No outside edit is granted to T05b.
- Evidence: these three tests deliberately require first-profile layout reuse, origin replacement during sensor-write await, and origin replacement while a goal/explorer is moving. Those outcomes directly conflict with assigned T05b acceptance. Existing explicit-config reconnect behavior, STOP/ACK deadlines, sensor-off-with-no-independent-consumer behavior and every unrelated extraction assertion must remain unchanged.
- Proposed migration selector: use declaration of the real new owner API `MissionControl.set_demand` (a callable asynchronous method), never its current return value, a permissive runtime exception, environment switch or production test-only marker. Absence selects exact old assertions; malformed present declaration fails. The new API is the actual bounded acquisition consumer entry point, not a fake version signal. Independently exercise both expectation branches and malformed declarations with synthetic collaborators; preserve existing real runtime characterization.
- New group expectation: resolve each default ExploreConfig from its own profile. The current second robot lacks a fresh center frame which its own profile requires; preflight must reject after the bounded wake deadline with no explorer/goal started on either robot, and only bounded acquisition wake/release actions. Use deterministic bounded fake elapsed time in the shared case instead of a four-second sleep. Add a fresh-center counterpart proving distinct per-robot configurations and own sensor layouts. Explicit caller-supplied ExploreConfig remains an intentional common override for compatibility; no migration of the separate explicit-config reconnect assertion is requested.
- New reset expectation: reset during an active goal/explorer rejects before invoking the map operation. Old odometry/map pointers, trajectory, goal/explorer identity/status, acquisition state and outbound commands remain unchanged. Reset during a waypoint's pending sensor-send/preflight transition likewise rejects before origin mutation, does not create a goal, and cannot leave a hidden motion-start continuation. Preserve the non-reset drain case's live-pose initial distance assertion. Idle legacy reset remains available; active configured reset remains fail-closed through the existing runtime guard rather than manufacturing a barrier.
- Acceptance: provider passes independently against main's legacy implementation, tests exact old/new assertion branches, rejects a present malformed method declaration, and fails new expectations for reused profile configuration or any moving/in-flight map mutation. T05b adds actual heterogeneous A/B/C and A/B/no-center and captured-session tests in its owned test_sensor_policy.py after provider resolution.
- Dependency impact: required before final T05b integration; no production changes or new task. Retain this card across the provider work.

## REQ-T05b-2: bounded demand projection and current native session seam

- Target owners: existing contracts T21d maintenance for exact documentation/shared SDK fakes; existing network T07b for the public network-owned current-session query and its owned tests. Integrator amends/serializes dependencies and Owns; requester changes none. Unresolved; no resolution SHA.
- Exact contracts paths: `contracts/interfaces/sensors.md`, `contracts/interfaces/transport.md`, `contracts/protocol/fleet-v2.md` (demand projection only). Exact network implementation paths: `include/network/fleet_network.h`, `src/network/fleet_network.cpp`; T07b-owned native tests exercise the production query. No FeatureHooks, shared protocol type, opcode or wire-layout change is requested.
- Evidence: v2 SENSORS has only the existing boolean demand plus U16 TTL_ms and generic motion prefix. There is no per-consumer ID/kind/rate field. Native public fleetSensorsWanted exposes only the legacy aggregate; fleetOwnsMotors is merely welcomed, with no current identity/generation. Clearing acquisition on every motor STOP would violate independence, and old remote demand must not survive replacement just because wire IDs repeat.
- Proposed exact public query: `bool fleetCurrentSession(protocol::Identity &identity, uint64_t &generation)`. Synchronous loop-owned bounded read, no allocation/driver/network operation. True only for the current authenticated fully negotiated active v2 connection, with a valid detached Identity and a nonzero non-reused native connection generation. False before authentication/activation, in legacy mode, after retirement/close, or when unavailable; both outputs remain unchanged. Generation scope is this native process/boot, advances for each new admitted connection even if wire robot/boot/session IDs repeat, never wraps/reuses; exhaustion fails closed before exposing another connection. Query does not renew liveness, demand, motion, readiness or authority. Keep all existing legacy/native callbacks and startup behavior unchanged.
- Native consumer policy: control handles admitted typed SENSORS only when that query matches its RequestMeta identity, then captures identity+generation with the single remote aggregate. Each acquisition owner service/collecting tick retires only that aggregate if the query is unavailable/different; no bus work inside the query or network callback. New connection cannot inherit old aggregate; local safety/mapping/recording/calibration/viewer demands and explicit USB collection remain independent. Bounded TTL is a second limit, not a replacement for generation retirement. The requested query contains no credential or private policy pointer.
- Wire projection clarification: host retains at most8 local consumers per captured robot; consumer ID, kind and minimum rate are owner-local values only. It sends one session-scoped aggregate SENSORS boolean/TTL, with owner_id, authority_epoch, config_epoch, observed_state_id and active_hash all zero, left/right zero. True accepts TTL1..5000ms, false requires TTL0. No local consumer identity, fabricated authority or rate is encoded. Exactly assigned command ACK indicates admission only, never physical acquisition/health. Capability bit8 remains required; unsupported peers never receive an unapproved typed fallback. A legacy peer receives the existing aggregate SENSORS on/off bytes, explicitly without a wire TTL guarantee; disconnect clears its existing aggregate. No new wire heartbeat/opcode is introduced.
- Owner-local limits: the default maximum demand TTL is5000ms with explicit owner policy allowed only to reduce it (1..5000); it is not inferred from unrelated motion/network schema fields. At most8 independent local/native entries plus one separate bounded remote aggregate and existing USB/legacy inputs; releases/expiry/remote disconnect remove only their own contribution. Requested minimum rates are validated against the existing configured/compiled acquisition rate; reject an unattainable minimum instead of silently promising it or performing concurrent driver reconfiguration. Actual sensors continue at their configured rate. Empty aggregate retains the explicit existing1s idle debounce/ToF sleep/IMU250ms idle policy; any still-live independent demand prevents idle. Firmware table mutation remains loop-owned; separate-task scheduling/snapshots remain T11b, with no thread-safety or physical-power claim here.
- Exact additive shared SDK adapter: `host/tests/foundation/test_sensor_extraction.py` may supply `esp_timer.h` with deterministic `esp_timer_get_time()` derived from the existing fake time and the new fleetCurrentSession stub returning false without output mutation by default. Preserve every original sensor acquisition/power/topology assertion. T05b uses its own new test_sensor_policy.py to exercise live demand identity, generation, clock boundaries and actual production sensor service; no historical assertion weakening.
- Exact prior control fixture grant requested from integrator only if needed for compilation: `host/tests/control/test_config_activation.py` and `host/tests/control/test_authority.py`, additive SDK/network-query fake or source-link maintenance only, preserving every prior behavior assertion. Proposed owner-local bounded demand header avoids new mandatory production source-link dependencies; actual network-linked callers should use the real query. No permission is inferred until main amendment.
- Provider acceptance: production query false/unchanged outputs in boot/legacy/partial negotiation/retired states; true exact identity/nonzero generation after confirmed startup; failed negotiation exposes nothing; same-wire-ID reconnect has a distinct generation; stale readers cannot mutate current state; exhaustion cannot wrap. Preserve native default behavior, old-host compatibility and T07b liveness/heartbeat tests. Contracts independently tests/docs exact bool/TTL projection without requiring unmerged T05b; all fake adapters preserve legacy tests on main. T05b then proves local-demand preservation across STOP/takeover/disconnect, aggregate expiry, bounded admission/release/rate limits and exact-generation retirement in owned actual-source tests.
- Dependency impact: blocks typed demand integration in this same T05b until both accepted provider SHAs are recorded. Integrator may make T05b depend on the existing T07b provider; no new card, parallel network edit, protocol layout or schema expansion requested.

## Audit/provider checkpoint (2026-10-01)

- Done: Read AGENTS/ROADMAP/card, current sensor/control/estimation contracts, decisions/integration/boundaries/source map and actual native/host demand/exploration/reset paths. Confirmed minimum reset policy can reject moving/in-flight transitions before the existing map callback without a new runtime hook; active configured reset stays fail-closed. Located three historical characterization conflicts and the missing native current-session evidence before affected implementation. No production or tests changed.
- Next: Integrator routes REQ1/REQ2 through existing T21d/T07b, grants only exact adapters as needed, lands independent providers and records resolution SHAs, then resumes this same worktree. Implement minimum independent bounded demand, per-robot default exploration layout and control-gated reset; add actual owned tests; run exact full suite/all12/coordination/ownership and changed native opt-in gates before review.
- Gotchas: SENSORS wire has no consumer/kind/rate fields; do not invent them. STOP is not disconnect and cannot retire independent acquisition. Identity equality alone cannot distinguish a reused-ID replacement. No configured reset proof may be inferred from ordinary ACK or legacy reset closure. Keep explicit supplied ExploreConfig compatibility and legacy/no-demand idle behavior while fixing default heterogeneous group selection. No physical acquisition/rate/power/stopping claims, secrets, hardware, merges, pushes or child workers.
- Branch state: `/Users/gbernal/dev/RRV2-T05b`, `task/T05b`; base main `45c504c152d78d6e51aa8a9e523c5a8300e02cc7`, helper startup `3eb28cc2bd218873780e1880e3e64c9a57e03a3b`; no implementation commit yet. Only own card/inbox changed. Status blocked on REQ1/REQ2; after this checkpoint commit tree is clean with no intended untracked files and no running task processes. Author explicitly **QUIESCENT** for provider amendments.
- Checks: `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups` created an isolated Python3.12.13 environment and installed50 declared locked packages including local editable project. No implementation gate claimed; full host/build checks remain required after implementation. Ownership/diff/coordination checkpoint results follow below.
- Checks: `scripts/agent/check-ownership.sh T05b`:2 owned documentation paths; `git diff --check`:passed. `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`:30 passed18.687s (`/tmp/rrv2-t05b-request-coordination.log`). Every task process has exited; no full host/firmware result is claimed for this request-only checkpoint.

- Accepted T21d M3 merge `a368dc59bf6d1c9ab6f3a6becaaf1251169cd076` resolves REQ-T05b-1 and the docs/shared SDK part of REQ-T05b-2. Production native current-session query still requires accepted T07b; retain blocked worktree.

## Native provider resolution

- Accepted T07b merge `f62119dbe6be09b6838ff113b89fc8aef98b8b87` resolves remaining REQ-T05b-2 native current-session query, with actual-source active-v2/false-unchanged/repeated-ID/generation-exhaustion regressions and all12+2optin builds. Together with T21d M3, REQ1/2 are now fully resolved. Retained request-only branch may rebase/resume when explicitly assigned; consume the public query, never private network state. No acceptance is waived.

## Integrator resumption after providers

- Retained request-only branch rebased onto main28a88e6. Two inspected card-only conflicts restored complete authoritative main including T07b dependency and both provider resolutions; decision inbox byte-identical85f12c8, no product implementation existed. REQ1/2 resolved. Explicitly resume only this assigned card, consume accepted public interfaces and actual new migration assertions, refresh locked Python3.12 environment, then full host/all12/2optin/coordination/ownership. T08a runs concurrently in disjoint network paths; no new card.


## REQ-T05b-3 — exact prior localization test migration for rejected preflight reset

- Target: integrator-approved exact serialized T05b exception in `host/tests/mapping/test_time_frames.py`, only `test_m1_admission_rechecks_quality_and_generation_after_sensor_await`'s two `gap_reset_anchor` branches (waypoint/explore), plus narrow strict declaration selector/expectation tests for those outcomes. Prior T12b owner is done/quiescent, T05b already transitively depends on T12b; no concurrent mapping implementation or general mapping grant is requested. Resolution: pending main amendment.
- Actual evidence: focused current source reports176 passed/2 failed (`/tmp/rrv2-t05b-compat.log`). Both branches hold a waypoint/explore task inside an awaited SENSORS send, create a localization gap, then call `reset_map` and expect it to replace the origin while that motion preflight remains pending. New required T05b behavior correctly rejects that reset before changing any map/odometry/control/acquisition state. The accepted three shared M3 migrations and all other M1 tests already pass. Restoring this old reset behavior would violate T05b acceptance; no production workaround is proposed.
- Proposed exact expectation: select using the real `MissionControl.set_demand` declaration, absent retains the existing full gap→reset→anchor-before-continuation branch; present requires a callable asynchronous function and malformed declarations fail, never instance outcomes or exception fallback. In the new two branches, snapshot map/odometry/trajectory/control/acquisition/outbound state and assert the pending reset raises ValueError with those values unchanged. Release the original sensor await; its unknown-localization/token check rejects without creating a goal/explorer. Only after that preflight has completed may explicit stopped reset plus a new encoder anchor restore localization; assert it never revives the old continuation. Independently exercise both selector/expectation branches and malformed declarations.
- Preserve every other assertion and test: replacement/gap-only admission fencing, scheduled pre-first-gap resume, group-forward replacement/reset-anchor race, raw telemetry, sticky negative quality, no projection, fresh stopped proof, atomic failed reset and strict direct odometry behavior. Those existing full-recovery-before-old-continuation tests remain unchanged where the new reset policy permits the sequence. No shared runtime/provider change or new card is needed.
- Dependency impact: affected final acceptance is blocked until the integrator records the exact main grant/acceptance amendment SHA and resumes this same card. The requester has not edited the mapping test.

## Author implementation checkpoint pending REQ3

- Done: Refreshed isolated locked Python3.12 project environment (`UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups`,50 packages checked). Read current contract/query providers and all assigned context. Added an initial fixed native table for8 local consumers plus one finite remote identity/generation aggregate, public local set/release APIs and typed SENSORS routing before motor authority; sensor collecting combines these with unchanged legacy/USB inputs. Typed bit8 is now truthfully advertised by the control declaration. No driver operation is performed in demand admission.
- Done: Added initial host bounded finite demand owner with separate legacy mission contribution, explicit service command/set/release entrypoints and expiry independent of the motion controller. Per-profile exploration defaults and captured post-await fences are preserved; moving/pending motion reset rejects before map mutation. Added two actual runtime demand tests for independent release/STOP preservation and bounds/expiry during ACK fault. This source remains unfinished and is not submitted for review.
- Next: Integrator exact REQ3 amendment/resume; then complete actual native typed/local demand coverage, failure/cancellation/replacement/TTL/rate/concurrency audit, heterogeneous layouts and reset atomicity tests. Re-run complete focused compatibility, exact full host, all12 dummy firmware builds, Plus mode1/CAM mode2 opt-in builds, coordination/ownership/diff before review. No skipped check is a pass.
- Gotchas: Initial native-focused run reported142 passed/22 fixture compile errors because including the full protocol feature codec through the public sensor header polluted a legacy harness's `fleet` variable namespace. Fixed layering by keeping the demand header dependent only on protocol types and validating MotionRequest in control's already-typed TU; the subsequent sensor/control/mapping focused run passes176 with only the two explicit REQ3 behavior migrations failing. Earlier control142 pass evidence precedes the small header refactor and is not a final gate. Legacy Profile supplies no declared acquisition rate, so nonzero minimum-rate requests return NOT_READY without guessing nominal hardware settings. Native local rates use the live owner configuration callback; no hardware rate/power claim.
- Checks: `/tmp/rrv2-t05b-compat.log`:176 passed/2 required historical-expectation failures in8.57s. Complete owned `test_sensor_policy.py`:2 passed0.46s (`/tmp/rrv2-t05b-demand-initial.log`). No full host/build/coordination acceptance claimed on this partial checkpoint; those remain mandatory after implementation and amendment. No private header/credentials read or copied, no hardware or uploads.
- Branch state: `/Users/gbernal/dev/RRV2-T05b`, `task/T05b`; resumed base main28a88e6, startup `fbcceb9a64cb81edaf3beacd624eb766488f1e5d`; source checkpoint `fa79aa4d2437464324f0ee0367ce2a343fc07140`. REQ1/2 resolved by accepted M3 `a368dc59bf6d1c9ab6f3a6becaaf1251169cd076` and T07b `f62119dbe6be09b6838ff113b89fc8aef98b8b87`; only new REQ3 unresolved. Intended owned code/tests/inbox/handoff committed, no outside-path edits or intended untracked files. No running task-owned processes. **BLOCKED / QUIESCENT** for exact metadata amendment, not review-ready.

## Integrator REQ3 exact serialized grant

- Grant only the two gap_reset_anchor branches of test_m1_admission_rechecks_quality_and_generation_after_sensor_await in host/tests/mapping/test_time_frames.py, plus narrow strict declaration/expectation tests, exactly as REQ-T05b-3 specifies. No other mapping test or algorithm behavior is assigned. Existing T12b is done/quiescent and the dependency chain T12b→T07b→T05b serializes this exception; future mapping edits remain gated/disjoint. This is an acceptance migration for the already required atomic pending-reset rejection, not permission to waive localization or continuation fencing.
- Strict real async MissionControl.set_demand declaration selects new rejection/unchanged-state→old-continuation failure→later explicit stopped reset/new anchor. Preserve exact absent-declaration legacy branch, reject malformed declarations, independently exercise both expectations. No exception fallback or weakened motion/estimator bounds. Record this main grant SHA on resumption; all full gates still required. No new card/provider split.

## REQ3 resolution and resumption

- Main grant `59d5b68` resolves REQ-T05b-3 with only the exact serialized test scope above. Root rebased source onto that main; two inspected card-only conflicts restored complete authoritative card and new Owns. All product/test files and inbox verified byte-identicalc25d7f74; rebased implementation `03e089e2bfc0b3af13157625b1ab2de79e11bf7a`. Continue unfinished native/runtime demand audit and actual tests, migrate only requested expectations, then all gates. No submitted independent gate yet.


## Final author review handoff (2026-10-01)

- Done: Completed independent bounded acquisition demand on the actual native service/control path and host runtime command path. Native storage is8 local consumers plus one finite remote aggregate captured by public active-v2 identity and non-reused generation; STOP/USB/session retirement remove only their own contributions. Remote retirement runs even when acquisition service is busy/updating. Existing empty-aggregate1s ToF debounce/250ms IMU idle behavior remains. No concurrent bus operation was added.
- Done: Host demand keeps at most8 finite consumers per captured robot and16 active books, one projection at a time and one expiry/reconciliation task. Failed/cancelled legacy sends do not leave a success flag suppressing retries. Transient expiry/off failures reconcile with50ms initial backoff doubling to1s, persistent failures retain explicit uncertainty at bounded rate/storage, and replacement/closure retire the captured task. Successful typed and legacy submissions clear uncertainty; a new short lease cannot inherit old backoff and lose expiry. Minimum rate zero requests collection at the existing rate; nonzero host minima return NOT_READY because desired policy is not applied acquisition evidence. Native minima are checked against live owner configuration.
- Done: Default exploration configuration is per robot; an explicit supplied configuration remains a common override. Reset rejects moving/exploring, pending motor/control commands and sensor-start motion preflight before the map callback. Independent pending WELCOME/SENSORS do not impersonate motion; pending STOP/DRIVE/DRIVE_SPEED/CONFIG remain blocked. Active configured reset still requires the existing proof path. Failed reset does not invalidate configuration first. STOP rotates the continuation token, so delayed motion admission cannot resume. Exact REQ3 two-branch migration plus strict old/new declaration expectations preserve every other localization/race assertion.
- Done: Actual tests cover native fixed storage/rate/TTL/generation bounds and power idle, native app typed SENSORS admission with zero authority fields, STOP independence, host cancellation/failure/retry/busy/replacement/expiry/closure and same-session task retirement, late queued typed assignment rejection, per-profile heterogeneous layouts, motion reset rejection and startup distinction. A real negotiated mask271 host takeover sequence admits independent mapping demand, proves ACK-only STOP cannot authorize a replacement grant, then preserves acquisition across correlated stopped proof and owner/epoch replacement. Owned demand suite36 passed13.45s; corrected owned/shared regression subset114 passed12.32s before the last two retry edge tests.
- Checks: Isolated environment refreshed with `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups` (Python3.12.13,50 locked packages/local project; Nodev26.5.0). Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **1945 passed,16 warnings,364.17s** at source `d53833ac4fddc83969c866361e1bc6c12e005159`, log `/tmp/rrv2-t05b-full-final-retry.log`.
- Checks: Confirmed private `include/robot_local.h` absent without reading/copying credentials. With AGENTS dummy SSID/token/password flags, all12 PlatformIO environments passed71.455s (`/tmp/rrv2-t05b-build12-corrected.log`). Actual opt-in Plus `rrv2` mode1 passed7.134s (`/tmp/rrv2-t05b-optin-plus-final.log`); CAM `rrv2_cam` mode2 passed7.653s (`/tmp/rrv2-t05b-optin-cam-final.log`). No upload or physical device operation.
- Checks: Exact coordination unittest command30 passed17.752s (`/tmp/rrv2-t05b-coordination-final.log`). Ownership check passes11 paths against authoritative main and merge-base `59d5b68c25fac3e8962d39b6d6ad656b74193c90`; `git diff --check` passes. Plan validator remains integrator-synchronized as specified in AGENTS; local review intentionally precedes ROADMAP status.
- Gotchas/evidence: The initial full atfa5c66e reported1891 passed/3 reset-characterization failures/38 adapter setup errors333.86s (`/tmp/rrv2-t05b-full.log`). Both were owned defects: blanket pending reset included WELCOME, and service.h exposed demand.h/esp_timer transitively. Corrected without shared test edits. Root development review also exposed abandoned expiry cleanup after a temporary send failure; corrected and covered above. A corrected full was deliberately interrupted at663 passed65.38s for two additional retry edge fixes (`/tmp/rrv2-t05b-full-corrected.log`), never counted as full success. First final exact run reported1942 passed/3 packaging setup errors334.23s due PyPI DNS failure (`/tmp/rrv2-t05b-full-final.log`); unchanged packaging retry4 passed7.02s and the complete unchanged rerun1945 passed are retained separately. Earlier focused delayed_drain authority timeout (344 passed/1 failed) passed the isolated exact rerun1/3.74s and both final full runs; no assertion/time bound was changed. Development harness mistakes were corrected in owned tests only; no skipped test is claimed passed.
- Gotchas: Host TTL is a local consumer deadline; device TTL begins at actual admission. Reject expired queued on assignment, cap encoded TTL5000ms and project off on local expiry; no synchronized host/device expiry or hard transport preemption is claimed. Legacy wire has no TTL guarantee. Host success means transport submission; correlated device ACK means admission, neither means physical sampling. Rate, power, thermal, stopping-distance and actual fleet/hardware validation remain unmeasured. Sensor scheduling/thread-safe snapshots remain their assigned later owner; no new card or prerequisite split.
- Next: Integrator independently rebase/retest/review this same complete submission, then merge/record decisions and release the clean worktree. No outstanding request: REQ1/docs+SDK resolved by M3 `a368dc59bf6d1c9ab6f3a6becaaf1251169cd076`; REQ2 native provider by T07b `f62119dbe6be09b6838ff113b89fc8aef98b8b87`; REQ3 exact migration grant `59d5b68c25fac3e8962d39b6d6ad656b74193c90`.
- Branch state: `/Users/gbernal/dev/RRV2-T05b`, `task/T05b`; base main `59d5b68c25fac3e8962d39b6d6ad656b74193c90`, resume `3d7195e37a5acd70351a3aea4283ce8f5f90af20`, final implementation `d53833ac4fddc83969c866361e1bc6c12e005159`. This documentation-only review commit includes the complete append-only decision inbox. No outside edits or intended untracked files, and no running task-owned processes. Tree clean after commit. Author **REVIEW / QUIESCENT** for integration; no further edits or commands after final handoff verification.

## Integrator acceptance

- Accepted source `93fd7bfa75d24b01327ca053478adf95a1765e7a`; tested main `991675ed55d9ae5feebc9ea7080dd53e1a31a351`; merge `168c5a76813e5de9042e0f4376ee00f9c73ef58f`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T05b.json`. Physical evidence remains pending where applicable.
