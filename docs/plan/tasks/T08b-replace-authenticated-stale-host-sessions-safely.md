# T08b – Replace authenticated stale host sessions safely

Status: done | Lane: network | Branch: task/T08b
Depends on: T08a
Original task: 8

Owns (may edit):
- `host/rrv2/transport/**`
- `host/rrv2/registry/**`
- `host/tests/network/test_session_replacement.py`
- `docs/plan/tasks/T08b-replace-authenticated-stale-host-sessions-safely.md`
- `docs/plan/decisions/T08b/DECISIONS.md`

Reads (context only):
- `host/rrv2/registry/`
- `host/rrv2/transport/`
- `contracts/protocol/`
- `contracts/interfaces/`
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

Goal: Implement negotiated authenticated session replacement with generation fencing. Carry continuity only with verified boot identity and expose recovery events to the mission/estimation owners.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original fleet_server.py:198 rejects duplicate active sessions; :211 uses uptime and a 60 s gap to carry map/odom/exploration. Cleanup and background resume tasks are tied to the old Session.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add race tests for old cleanup after new registration, simultaneous connects, spoofed replacement, reboot, and uptime wrap.
- Assert one current controller generation, no automatic manual re-drive, and unchanged v1 duplicate policy.
- Do not infer localization continuity from uptime alone.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T08b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T08b-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: Created `task/T08b` from main `8aa5d3af678b4b3729423745f2a4f12941489ae8` at `/Users/gbernal/dev/RRV2-T08b`. Start commit contains coordination only; no implementation yet.


## REQ-T08b-1 — candidate-safe runtime recovery binding and exact legacy continuity migration

- Target: existing contracts owner T21d M7, after current T05b integration; T08b remains quiescent during the exact transport hook declaration grant. No new task, wire kind, boot proof, estimator algorithm or control/mapping source grant requested.
- Exact provider paths: `host/rrv2/runtime/server.py` (new recovery hook implementations/binding, exact disconnect publication fence); `host/rrv2/transport/server.py` (**only** append the optional TransportHooks declarations, not admission/negotiation behavior); `contracts/interfaces/transport.md` (exact lifecycle/evidence contract); `host/tests/contracts/test_session_recovery_provider.py` (new independently passing provider tests); `host/tests/test_fleet.py` (**only** quick-reconnect carry/resume expectation selection in `test_exploration_and_map_survive_a_quick_reconnect`, plus smallest strict selector helper if necessary). No foundation test edit is requested: the old direct three-argument preparation adapter may retain its legacy compatibility characterization while the new network consumer uses the new recovery hook exclusively.
- Concrete deficiencies reproduced on current baseline using actual FleetServer/Session and public collaborators: (1) `_prepare_session` at207–225 aliases old odometry/map and exploration intents from a disconnected v1 uptime/age comparison before any boot evidence; a temporary audit asserted this alias on an unverified HELLO. (2) `_disconnect` at347–349 awaits control cleanup then unconditionally publishes robot-key `connected=False`; a paused public control cleanup, successor `registry.register`, then release reproduced an offline event after the successor was current. Current `started` sends legacy WELCOME/starts a controller, so it cannot run again after an already-completed isolated v2 candidate exchange.

### Proposed minimum public hook contract

- Append optional synchronous `prepare_recovery(session, previous, hello, evidence:ReadOnlyJSON)->Result[None]` and `recovered(session, evidence:ReadOnlyJSON)->Result[None]` to TransportHooks, defaults `None`; existing constructor and three-argument `prepare_session` remain valid. Use existing `rrv2.protocol.types.freeze_json`/`ReadOnlyJSON` for a bounded **host-local** immutable evidence envelope, not device `protocol.Event` or acquisition time. Transport must not import `rrv2.api`: the existing boundary forbids it. Runtime alone wraps this evidence in the already-public frozen `ServiceEvent`, topic `registry`, for owner notifications/publication. Exact bounded input data shape: `event='session_recovery'`, current `identity`, nullable `previous_identity`, nonzero host `generation`, nullable `previous_generation`, `boot_relation` (`unverified|same_boot|changed_boot`), `continuity='fresh'`, `received_ns`. Identity records explicitly distinguish existing LegacyIdentity from Identity and never fabricate a v1 boot ID. `received_ns` is captured host monotonic time. Same-boot/changed-boot labels require both prior/current confirmed Identity values; uptime, IP, arrival order or matching session integers cannot establish continuity. Generation is an independent non-reused host counter, not wire session ordering. Provider may select a smaller equivalent immutable existing-value envelope only if documented before consumer resume.
- `prepare_recovery` runs before registry publication, after network verifies the appropriate admitted identity/negotiated policy. It validates evidence/candidate consistency and initializes only the fresh candidate's existing owner adapters; never changes previous owner/controller/map. Minimum accepted policy is **no positive pose/map/trajectory/config-active/goal/manual/exploration intent carry**, even for same boot absent an explicit owner-approved stopped+revision+quality continuity proof. Preserve actual sticky **negative** legacy-gap inheritance through the existing public `inherit_legacy_gap` seam; do not silently clear missing-displacement evidence from an unverified reconnect. It returns typed INVALID/STALE/FAILED for invalid input/failure, not an awaitable. Before publication failure leaves previous current session untouched and closes only candidate. No synthetic displacement/STATE/acquisition freshness or automatic re-drive.
- `recovered` runs once after atomic network registration and normal registered notification, checks both current captured session and the public freshness generation, and leaves configured readiness/authority disarmed. It must not send a second WELCOME, replay ACKs/start a legacy controller for an already-negotiated v2 candidate, or resume intents. Expose evidence through exact optional synchronous owner ports `MissionControl.recovered(evidence:ServiceEvent)->Result[None]` and the **captured** `session.estimation.recovered(evidence:ServiceEvent)->Result[None]`, if callable, followed by the existing bounded registry service/record event. **No current owner algorithm or mandatory consumer is requested**: absent ports explicitly mean no consumer/no notification or carry/readiness claim; actual fresh ownership plus existing negative-quality inheritance already implement minimum state safety. Test actual runtime dispatch with injected owner collaborators. Present ports must return Ok(None) or a documented typed error; reject exceptions/malformed/awaitable results, close rejected coroutines, and fence current generation before/after each synchronous callback. Callback-triggered replacement prevents later callbacks/publication into the successor. Post-publication failure closes only the candidate; it does not resurrect a retired predecessor. Registry publication alone must not be described as notifying missing mission/estimation ports.
- `_disconnect` still cleans its captured owner/writer, but publishes offline only if its captured registry object and public connection generation remain current **after every await**. An obsolete cleanup cannot clear the new registry/controller/camera address or publish it offline. Existing captured control cleanup retirement must not retire a successor sharing wire IDs; network will coordinate cleanup/current generation and will not reuse an old Session/controller object.
- T08b consumer role after provider merge: one bounded isolated candidate per robot, no application/domain dispatch, carry, publication or controller startup while unconfirmed; use existing public policy and canonical legacy WELCOME/STOP/STATE/offer/ACK exchange. Only complete authenticated negotiated-v2 candidate may replace a current v2 connection. Preserve exact v1 active-duplicate rejection. Atomically fence/retire old generation then publish the prepared fresh candidate, with one current controller and bounded rejection/cleanup for concurrent candidates. Failed/malformed/expired/spoofed candidate leaves old current connection intact. No private policy mutation or new proof/API is assumed. Shared-token membership is not device authentication: token holders can impersonate chip IDs under the existing explicit trust model.

### Independent provider acceptance and migration

- Provider passes current source independently with old transport ignoring optional hooks. Tests invoke new hooks directly with actual runtime fresh/old owner adapters and bounded public collaborators: same boot, different boot, absent boot, uptime wrap, unchanged old objects, no automatic mission/pose carry, actual negative legacy-gap propagation, missing ports, successful frozen owner notifications, wrong identity/generation, callback replacement, exception/awaitable failure, and delayed old cleanup unable to publish offline for successor. No host control/mapping production change is needed for these optional ports; fresh owners remain the default.
- Add strict optional network-owned implementation selector `SESSION_REPLACEMENT_VERSION`: absent/0 preserves exact current shared quick-reconnect carry+automatic-explore expectations; only consumer1 selects fresh map/odom/trajectory and absent automatic exploration/manual re-drive. Reject bool/unknown versions. Preserve simulated disconnect/reconnect, readiness, motion-stop and clean shutdown checks; do not weaken global timeouts/skip test. Add independent old/new selector assertions on provider baseline; provider must not declare1 itself before T08b behavior exists. No already-landed shared assertion may be silently changed to accommodate the consumer.
- Dependency impact: blocks complete actual-caller replacement/recovery acceptance and full regression. Resolution: **pending**. Integrator approved minimum fresh-owner/no-positive-continuity semantics and optional owner notification ports in conversation; this request fixes exact paths/signatures for review before assignment.

## Request checkpoint handoff — BLOCKED / QUIESCENT

- Done: Cold-read AGENTS/ROADMAP/card, transport/registry/runtime/control/estimation/protocol interfaces and trust model, accepted decisions/integration/source map context. Verified two actual composition deficiencies above; no production/test edit or replacement behavior implemented. Refreshed isolated locked Python3.12 environment/project with `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` (PASS).
- Next: Integrator routes exact REQ1 to existing T21d M7 after held T05b gate/merge, serializes the optional TransportHooks declaration against this quiescent author, records accepted provider SHA and resumes the same worktree. Then implement owned registry/transport candidate/commit/generation/fencing and actual race/spoof/reboot/wrap/no-redrive tests, run exact full host/all12/coordination/ownership and submit review only when complete. No new task or speculative shared protocol work.
- Gotchas: No positive continuity without owner-approved proof; same boot alone does not reconstruct missing motion. Legacy active duplicate rejection remains unchanged, while unverified disconnected carry must migrate. Existing shared token proves membership only, not chip identity. No current mission/estimation recovery algorithm is requested; absent optional ports are explicitly absent consumers, never silently claimed notified. No full suite/build pass claimed from this request-only checkpoint.
- Checks: Request-only ownership passed2 documentation paths; `git diff --check` passed. Temporary actual-runtime audit reproduced both named deficiencies without file mutation. Full host/firmware/coordination checks remain pending implementation, not claimed passed.
- Branch state: existing `/Users/gbernal/dev/RRV2-T08b`, `task/T08b`, base `8aa5d3af678b4b3729423745f2a4f12941489ae8`; helper start `f755cb4084ed42e2352cf1309c64a9870fbc0c03`. No implementation commit. This request/decision/handoff commit includes only two owned documentation paths; clean afterward, no running task-owned processes. REQ-T08b-1 pending. **BLOCKED / QUIESCENT** for exact provider amendment.

## Integrator exact M7 approval and cleanup clarification

- REQ-T08b-1 is assigned to existing T21d M7 with the exact five requested provider paths. Transport server edits are only optional hook declarations plus the public connection_generation query described below, never admission/negotiation/replacement implementation. T08b remains blocked/quiescent; T11a runs in disjoint control logic.
- Add synchronous ConnectionServer.connection_generation(session)->Result[int]: nonzero bounded host generation for the exact registry-current captured object while its own retained link/policy binding exist. Permit connected=False, closing writer and failed binding during cleanup; this is retained ownership only, never liveness/authentication/readiness/send authority. Return STALE for replaced/unregistered/retired, no allocation or successor evidence. Runtime captures before awaited cleanup and compares again immediately before synchronous offline publication. Normal current disconnect still publishes after connected=False; replaced cleanup cannot. No private transport reads in runtime.
- Supersedes the broad request wording that all prepublication failures leave the predecessor untouched: proof/preparation failures BEFORE retirement leave it untouched. Entering retirement is the irreversible commit decision. Network consumer holds one bounded per-robot retirement/admission slot and one captured cleanup task, shared by normal finalization/replacement. Await predecessor owner cleanup while registry still points to it, THEN atomically publish the successor without await. Never invoke hooks.disconnect again from a later finalizer. This is required because current authority retirement is wire-identity keyed; old cleanup after same-ID successor acquisition would otherwise revoke it. No control production edit is assigned.
- Candidate loss or cleanup failure/timeout after retirement starts closes candidate, never resurrects old or publishes around unfinished cleanup. A cleanup ignoring cancellation keeps its bounded slot occupied until settled. Candidate wait can be bounded without claiming preemption of owner cleanup. T08b must test old cleanup already running, paused before authority retirement, same-wire-ID successor admission/acquisition, late finalizer, loss during retirement, exception/timeout, and pre-retirement rejection leaving old live. M7 documents this ordering; actual candidate/once-only cleanup behavior belongs T08b.
- Optional owner recovery ports expose immutable host-local evidence; absent ports explicitly mean absent consumers. Actual minimum state behavior is fresh owners plus preserved negative legacy-gap evidence, with no fabricated positive continuity/readiness/automatic redrive. Provider independently tests public collaborators, actual cleanup query behavior and exact strict old/new fixture branches. All full gates remain mandatory. Resolution pending accepted M7 merge SHA.

## Integrator REQ-T08b-1 resolution and resumption

Provider resolved at accepted main merge `a98967ebd51fae8b85f3c8acb2ac0785b33b1828` (T21d M7), independently2093tests/all12/ownership7. Exact optional hooks, bounded evidence, retained-generation query, offline fence and strict fixture are now on main. All retirement-order clarification above remains mandatory; this resolves provider work only, not consumer acceptance. Resume the existing retained task tree after integrator rebase, fresh state/no automatic redrive and actual once-only cleanup races required. No new outside-path grant.

## REQ-T08b-2 — absent optional maps are not shared mutable owners

- Target: existing contracts T21d M8, serialized exact accepted-provider correction; no new card.
- Exact paths: `host/rrv2/runtime/server.py`, only `_prepare_recovery` owner-alias predicate; `host/tests/contracts/test_session_recovery_provider.py`, focused provider regressions. No control, mapping, schema, wire, or additional transport grant requested.
- Concrete evidence: actual default uncalibrated FleetServer sessions have distinct `mapping` adapters but both `map is None`. The M7 alias predicate compares all six fields by identity, so `None is None` returns INVALID after the real authenticated candidate has completed negotiation. A public hook wrapper recorded `(candidate.mapping is old.mapping, candidate.map, old.map, result) == (False, None, None, Error(Code.INVALID))`; predecessor remained connected/current. Owned regression `test_default_uncalibrated_replacement_has_no_map_owner_to_alias` reproduces through actual runtime/transport, with the unchanged public wire peer.
- Proposed interface/behavior: preserve distinct mandatory owner checks. Treat an absent optional map as absence, not shared mutable ownership. Both absent maps are allowed; a shared actual mutable map still rejects; distinct actual maps are allowed. No invented map/calibration state, positive continuity, readiness or authority implied.
- Provider acceptance: independently passing regressions for both absent, same actual mutable map, distinct actual maps, with existing active-configuration/negative-gap/identity/generation/owner fences unchanged. Existing old compatibility adapter stays unchanged.
- Dependency impact: blocks default uncalibrated replacement and complete consumer acceptance. Stop affected implementation; integrator approved exact request/checkpoint/quiescence in conversation. Resolution: pending accepted provider SHA.

## Implementation checkpoint — BLOCKED / QUIESCENT pending REQ-T08b-2

- Done: Read accepted M7 provider/contract; refreshed isolated locked Python3.12 editable project (`UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`, PASS). Checkpoint implements a separate bounded public-policy candidate handshake with no domain dispatch and unchanged public current/freshness authority; complete proof/fresh preparation before irreversible once-only predecessor cleanup, then no-await publication. Normal and replacement finalizers share retained cleanup. Added fail-before-reuse u64 generation allocation, frozen predecessor evidence retained across cleanup, fresh reconnect path/version1 selector and initial actual negotiated rejection/reboot/wrap/same-wire-ID tests.
- Next: Integrator obtains accepted exact REQ2 correction and explicitly resumes this same tree. Complete owned lifecycle audit and remaining tests: paused authority retirement/acquisition and late finalizer, concurrent connects, cleanup already running/cancellation-resistant timeout/exception, candidate loss, historical provenance, generation exhaustion, current-controller fences and negative-gap inheritance. Run broader/full host and all12 builds, coordination/ownership; no final acceptance claim yet.
- Gotchas: Current lifecycle implementation is a development checkpoint, not review. New regression intentionally fails on the uncorrected provider; do not invent calibrated maps to bypass it. Three early test setup errors used map.rays on default absent maps; corrected those calibrated-map scenario setups, and added the separate actual default-map regression. The temporary audit initially passed a string capture path; corrected to Path before the successful reproduction. Registry dataclass fields remain unchanged to preserve existing constructor/field boundary checks; private captured transport metadata is attached by transport. Cleanup-in-progress admission currently rejects rather than staging another candidate; audit/test exact bounded semantics on resume. No hardware or positive localization continuity claim.
- Checks: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/contracts/test_negotiated_runtime.py host/tests/contracts/test_session_recovery_provider.py` PASS81 (5.86s). Owned replacement suite: **11 passed, 1 failed** (0.32s), solely the explicit REQ2 default absent-map regression; full command uses the same pytest options and `host/tests/network/test_session_replacement.py`. Log `/tmp/T08b-checkpoint-tests.log`. Full host, firmware matrix and coordination suite are pending, not claimed passed. Ownership/diff checks recorded in final checkpoint commit.
- Branch state: `/Users/gbernal/dev/RRV2-T08b`, `task/T08b`; accepted base `4d3a9c797f79fb459619148edbc55c34f36b605e`, resumed checkpoint `0e5ae5728b61cb2d87e1a7eec5cb6d671c9d03ae`; latest implementation `75a161f248f5c1560ee792670e7c1ca006585a5d`. REQ1 resolved by `a98967ebd51fae8b85f3c8acb2ac0785b33b1828`; REQ2 pending. This final request/handoff commit contains only own card/inbox. No processes running; intended tree clean after commit. **BLOCKED / QUIESCENT**; no further commands/edits until explicit integrator assignment.
- Final checkpoint validation: `scripts/agent/check-ownership.sh T08b` PASS5 paths against main metadata/base `4d3a9c797f79fb459619148edbc55c34f36b605e`; `git diff --check` PASS.

## Integrator checkpoint review and REQ2 routing

REQ-T08b-2 source75a161f/checkpointc69046011258d78664b720bf46ce35485d2ce2e6 independently reproduced on main with actual default Profile()/Session(): distinct mapping owners, both map=None, _prepare_recovery returns INVALID. Existing contracts M8 exact supplemental repair owns only runtime/server.py optional-map alias predicate and contracts/test_session_recovery_provider.py focused regressions. No required owner aliases may bypass validation; preserve all other identity/generation/readiness/negative-gap checks. Resolution pending accepted provider merge. No submitted full-gate failure quota used; this is explicit author-development failure.

Before final submission after provider resolution, address root review of checkpoint75a161f:
- Cancelling old receive task is not joining it. A cancellation-resistant in-flight domain callback must finish before successor publication, with bounded waiting and retained retirement slot. Avoid deadlock from old finalizer joining the same cleanup task. Test paused callback ignoring cancellation, old maintenance and late finalizer; no post-publication old domain mutation.
- set_version is earlier than completed negotiated active_identity. Historical recovery_identity must retain only confirmed v2 boot proof, otherwise legacy/unverified. Test disconnect after offer/selected-version but before confirmation, followed by new connection; no same_boot/changed_boot claim from unconfirmed predecessor.
- Keep all existing required simultaneous/same-ID authority/loss/exception/timeout/overflow/manual-redrive/legacy-duplicate tests and full gates. These are fixes within original acceptance/owned paths, not new tasks or provider permission.

## Integrator M8 provider resolution and resumption

Accepted provider main merge `230ec364523f0816a40a5f973f86c886813d03d3` (T21d M8), independently2158 host tests/all12/2optin/ownership11. REQ-T08b-2 provider resolved. Actual absent-map regression is now supported without bypassing required-owner alias checks. Resume owned candidate/retirement work, including the two root review requirements already recorded: join cancellation-resistant old receive callbacks before successor publication; record historical boot identity only after completed negotiation, not set_version. Full consumer acceptance/gates remain required. Retained author was explicitly QUIESCENT during this amendment. Resume only after integrator rebase of existing task tree onto acceptance main; no new startup or outside-path grant.

## Final author handoff — REVIEW / QUIESCENT

- Done: Implemented actual authenticated active-v2 replacement with a bounded isolated public-policy handshake, no unpublished domain dispatch, and fresh owner preparation. Preserved initial connection preparation and active-v1 duplicate rejection. One candidate per robot and bounded global admission/retirement retention prevent concurrent takeover queues. Retirement immediately fences new old-generation work, joins cancellation-resistant receive and maintenance callbacks, runs captured owner cleanup exactly once, joins the predecessor finalizer, then publishes the successor atomically. Same wire IDs receive a new nonzero u64 generation; exhaustion fails before reuse/publication. Historical boot evidence is retained only after completed negotiation. Reboot/uptime wrap never imply continuity; no map/pose/config/intent/manual drive is carried, and actual negative displacement quality survives. Candidate link receipt and350ms stopped proof retain original receipt times independently of asynchronous processing. Optional recovery ports have the provider's explicit absent-consumer semantics.
- Done: The only teardown write exception is the exact captured cleanup task's raw canonical STOP, without an assigned callback. Input identity/payload and post-async-encode authentication/header/payload are checked. An established public policy may encode that raw STOP into canonical zero-field selected-v2 STOP only with its captured boot and unchanged robot/session/sequence/uptime. Sibling tasks, typed sends, callbacks, non-STOP/malformed bytes, changed headers and ancillary fields remain fenced. No ACK wait or motion authority is introduced by this exception.
- Done: Added37 actual runtime/public-policy tests covering same-ID real authority cleanup/acquisition, late finalizer, cancellation-resistant receive/maintenance and retained timeout slots, ordinary cleanup already running, pre-reserved delayed writes, candidate loss/cancel/cleanup exception, concurrent candidates and independent robots, invalid credentials/replay/boot/partial proof, unchanged v1 duplication, absent maps, negative-gap inheritance, generation exhaustion, confirmed-only predecessor history, delayed stopped STATE and exact safe teardown encoding (including ten negative header/ancillary cases).
- Next: Integrator independently reviews/rebases/gates/merges this same branch. No remaining author implementation or unresolved request. Author is explicitly QUIESCENT; no further commands/edits/amendments until assigned. Optional future positive continuity would require explicit owner-approved stopped/boot/revision/quality evidence; none is claimed by this card, and no new task is requested.
- Gotchas: Shared token proves membership, not unique chip identity. Retained identity/current-generation evidence during cleanup is not send permission. Retirement is irreversible: failures after that point close the candidate and never resurrect old authority. An uncooperative callback retains its bounded slot until settled; normal-cleanup arrivals reject and may retry afterward. The raw STOP is best effort, with mandatory cleanup afterward. All tests are simulated/public collaborators; no robot, radio, physical stopping, calibration or real multi-robot operation was performed or claimed. Native source is unchanged, so extra opt-in native builds were not required by this assignment.
- Final exact-source checks: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` **PASS2195,16 warnings,361.84s** on source `aa2afdffb0a48961d522ed1555898716ae923eba`. **Authoritative final full log: `/tmp/T08b-submission-host.log`**. Focused replacement suite PASS37; combined replacement/public-policy subset PASS66. Fresh setup used `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` (PASS).
- Final firmware checks: private `include/robot_local.h` confirmed absent. With exact AGENTS non-operational OTA/WiFi/token environment, each `pio run -e <env>` passed for `rrv2`, `rrv2_wt901`, `rrv2_cam`, `rrv2_cam_nocam`, `rrv2_ota`, `rrv2_wt901_ota`, `rrv2_cam_ota`, `rrv2_cam_nocam_ota`, `bringup`, `conntest`, `tofinit`, `camtest`. **Authoritative final build logs: `/tmp/T08b-submission-build-<env>.log`**. Build only; no upload.
- Final coordination checks: `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py` PASS on in-progress source (67 cards); `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'` PASS30 (20.423s). Logs `/tmp/T08b-submission-plan.log` and `/tmp/T08b-submission-coordination.log`. `scripts/agent/check-ownership.sh T08b` and `git diff --check` PASS; final review-card verification recorded below. A subsequent local review-status/ROADMAP mismatch alone is expected until integrator synchronization.
- Development history, not final evidence: `/tmp/T08b-full-host.log` completed **2170 passed/12 failed** on earlier code (initial preparation/recovery misuse, missing legacy cleanup STOP and associated extra initial records); those owned defects were fixed. `/tmp/T08b-final-host.log` completed **2183 passed/1 failed** (the subsequently fixed legal v2 STOP encoding adapter). `/tmp/T08b-final-accepted-source-host.log` was intentionally interrupted after967 passes to include required new negative tests; it is **superseded, not a full pass**. Earlier owned setup errors and the interrupted focused run were corrected; `/tmp/T08b-stop-focus.log` contains interleaved output from that superseded focused run and is not final evidence. No failed shared assertion was edited/waived, and no submitted integrator failure quota was consumed.
- Branch state: `/Users/gbernal/dev/RRV2-T08b`, `task/T08b`, accepted rebase base `f3445ca626f20b273292ef817bdd91e92bc4ea03`, resume commit `d940b4c18fdf3587d7e38cca00167873b27b1e70`. Final implementation source **`aa2afdffb0a48961d522ed1555898716ae923eba`**; source predecessors `77e2196c0945d0caeb305c56733ba4d5cab4c83f`, `a4cb54f9f7d80189f64fbf1d6c4000b2abdf499e`, `1d073eacaa016d2a35d6320a0280885fdf2c0d1d`. This final handoff commit changes only the owned card. REQ1 resolved by `a98967ebd51fae8b85f3c8acb2ac0785b33b1828`; REQ2 resolved by `230ec364523f0816a40a5f973f86c886813d03d3`. No outstanding requests, dirty/untracked intended files or task-owned running processes after final commit. **REVIEW / QUIESCENT**.
- Review-card verification: ownership PASS5 paths; diff check PASS. Plan validator reports only `ROADMAP/card metadata mismatch: T08b` after local status advanced to review (`/tmp/T08b-review-plan.log`); prior final-source in-progress validation passed, and this expected synchronization difference is for the integrator.

## Integrator acceptance

- Accepted source `40a324038fccbe0533e0b5b18d84a2c70ee32337`; tested main `a82ceda674f9db703d033a979bc4f84e6d7988ed`; merge `f1b5f9ccc81b54c2dace6ce38005150a70032abc`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T08b.json`. Physical evidence remains pending where applicable.

### Independent acceptance summary

Accepted merge `f1b5f9ccc81b54c2dace6ce38005150a70032abc`, source `40a324038fccbe0533e0b5b18d84a2c70ee32337`, tested main `a82ceda674f9db703d033a979bc4f84e6d7988ed`. Rootgate56717 exact2197 tests/16warnings341.29s, all12 firmware builds/ownership5 passed with clean stable refs. Clean rebase preserved all5 submitted files byte-identical author15fdf5de7ccbf4a065b5c6c4f1bde7f3ff2dcb9d; M9 contributes2tests beyond author2195. Source/acceptance review complete; no submitted correction quota. No native changes or new opt-in/physical evidence claim. All required candidate/retirement/provenance races pass; future positive continuity requires new explicit evidence, never inferred from uptime.
