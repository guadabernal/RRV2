# T05a – Implement mode and command authority arbitration

Status: in-progress | Lane: control | Branch: task/T05a
Depends on: T04b, T21b, T21d
Original task: 5

Owns (may edit):
- `src/control/**`
- `include/control/**`
- `host/rrv2/control/**`
- `host/tests/control/test_authority.py`
- `host/tests/control/authority_harness.cpp`
- `host/tests/control/test_config_activation.py`
- `docs/plan/tasks/T05a-implement-mode-and-command-authority-arbitration.md`
- `docs/plan/decisions/T05a/DECISIONS.md`

Reads (context only):
- `contracts/interfaces/`
- `contracts/protocol/`
- `host/rrv2/control/`
- `src/control/`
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

Goal: Implement explicit modes and a single authority arbiter using leases and generations. Safety overrides all motion; manual takeover suspends missions through an acknowledged transition.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original Session has goal, explorer, resume_explore, and explore_faulted flags. fleetOwnsMotors returns welcomed, which conflates a network session with motion ownership.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Incoming REQ-T07b-3 (requestbb308a295784d1b6489ee934d5284924ef880dc2): in existing owned mission.py, separate command ACK timeout from transport death. The current _controller >1.5s pending branch calls halt then s.close, killing active links before generous5s writes can recover. Fault/pause motion once, prevent new drive and automatic late-ACK resume, keep bounded delayed-response correlation and bounded best-effort STOP; do not refresh STATE/pending timestamps, authority or motor lease. Transport alone decides peer/write expiry. Do not broaden unrelated controller exception handling without a demonstrated same failure.
- Add tests in owned test_authority.py through actual runtime/captured sessions: live IMU/STATE with3s delayed admitted write/ACK keeps the same link, motion expires under existing short limits, no repeated50ms STOP/backlog, late ACK touches only its operation and cannot resume or mutate a replacement. A genuinely silent/stalled peer must still be closable by independent transport policy. Tests may provide public fake transport timing to isolate this control provider; do not require unmerged T07b defaults/heartbeat or edit its code/tests/shared fixtures. Integrator gates this provider before T07b resumes. Preserve all previously accepted authority/configuration tests and <=350ms motion validity.
- ResetBarrier structural value is shared via T21d; control retains trusted issuance/proof. Align begin_reset/finish_reset and validation with the independently landed estimation contract: stopped/current revision, nonreused single-use barrier, no proof inferred from ordinary STOP send/ACK. Provide meaningful owner tests; no implementation of estimation algorithms or runtime edits. This supersedes the earlier request sentence calling reset barriers owner-local.
- REQ-T05a-2 grants prior test_config_activation.py only additive arbiter.cpp source-link maintenance; preserve all earlier T04b assertions and place new authority behavior tests in this card's test_authority.py/authority_harness.cpp.
- Test conflicting owners, old-generation commands, manual takeover, OTA, STOP, and owner expiry.
- Assert at most one active owner and no stale re-drive after reconnect or mode change.
- Require explicit compatibility policy rather than silently choosing raw PWM when config is rejected.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T05a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T05a-1 | target owner: existing contracts T21d, with integrator-serialized exact transport exception before T07b/later network editors | unresolved; no resolution SHA.
  - Exact implementation paths: `host/rrv2/transport/server.py`, `host/rrv2/runtime/server.py`, `host/rrv2/protocol/types.py`, `include/protocol/types.h`, `host/rrv2/protocol/negotiation.py`, `include/protocol/policy_options.h`. Exact contract paths: `contracts/interfaces/types.md`, `contracts/interfaces/transport.md`, `contracts/interfaces/control.md`, `contracts/protocol/fleet-v2.md`. Provider tests: new `host/tests/contracts/test_authority_provider.py` and `host/tests/fixtures/wire/authority_provider.cpp`; existing `host/tests/contracts/test_negotiation.py`, `host/tests/fixtures/wire/negotiation.cpp`, `host/tests/contracts/test_native_negotiated_callers.py`, `host/tests/fixtures/wire/native_callers.cpp` only where the intentional feature-dependency/caller migration requires assertions. Shared foundation additions, if its actual source-link assertions require them, must preserve existing default/legacy policy assertions; no broader ownership implied.
  - Required assigned-sequence seam: keep existing `ConnectionServer.submit_feature(s, value, *, completion=False)` and runtime-captured `send(value, *, completion=False)` calls unchanged when the new optional `assigned=None` keyword is omitted. With `assigned`, accept a synchronous callback receiving only existing immutable `RequestMeta(current_identity, actual_wire_sequence)`. Invoke exactly once after policy encoding/sealing and current captured-session validation have reserved/consumed the real outgoing sequence, immediately before the first actual writer handoff and before any drain await. No token, raw bytes, mutable Session or policy crosses this seam. Do not expose predicted `s.tx_seq+1` or caller placeholder meta as an assigned identity. The callback returns existing `Ok(None)` or `Error`; it must not await or reenter mutation. Its role is correlation registration, never grant/ACK/readiness.
  - Rejection/sequence semantics: policy/admission/stale rejection before assignment does not call `assigned`. A callback `Error` rejects this write before bytes are handed off and is returned as that typed operation rejection. A thrown exception, awaitable or malformed callback result is `Error(FAILED)` without exception text; close a returned coroutine to avoid leaks. Encoded/reserved sequences are consumed even for callback rejection, never rolled back/reused; later writes may have a gap. Recheck the captured current-session binding immediately after the callback before writing, returning STALE without touching a replacement if it changed. Callback presence on an event/completion may be rejected INVALID if the provider intentionally restricts this seam to requests; document that choice. The omitted-callback path retains its existing return `Ok(None)` and behavior.
  - Assigned/failed-send/cancel semantics: assignment is not delivery. If the writer or drain subsequently fails, preserve the existing transport failure/close behavior and return typed failure; a registered owner operation must retire itself on that failure. A grant/ACK may arrive during drain and can be correlated because assignment already happened. For the new assigned path, cancellation before assignment cannot cause a late callback/write; cancellation after assignment must close only the captured connection (best-effort stop, no replacement mutation) and propagate cancellation so no unseen in-flight grant is reusable. No retry, authority renewal, automatic re-drive or additional writer task is added by the provider. Preserve existing writer ordering, deadlines, per-peer isolation and default behavior. Concurrent requests must receive distinct actual sequences; delayed completion/cleanup must never target a replacement, including repeated wire IDs.
  - Missing common value: implement the already-specified `Grant(identity:Identity, owner_id:U64, epoch:U64, expires_us:DeviceUs, revision:Revision)` as an inert frozen Python value in `rrv2.protocol.types` and fixed-width native `protocol::Grant` in types.h. Require exact connected Identity, nonzero owner/epoch/expiry, and active revision with nonzero config/calibration/hash; no clock reads, freshness claims, allocation, effects or wire codec change. Python excludes bool/narrowing coercions; native validates fixed-width values. T05a must not invent private lookalikes of this shared contract. Owner-local control modes/snapshots/reset barriers remain in control ownership and use these shared values.
  - Grant capability dependency: current AUTHORITY feature bit2 can be selected without HEALTH bit3, yet its required HEALTH/control grant response is rejected by both policy encoders without bit3. Make bit2 require bits0|1|3 in the shared dependency tables and document this. Bits6/7 inherit that requirement through their existing bit2 dependence. A peer lacking optional bit3 loses bit2 during selection; required bit2 without grant delivery support fails negotiation. This is an intentional negotiated-capability clarification before a real authority owner is shipped, not a frozen payload-byte change. Preserve v1 bytes, all AUTHORITY87-byte/COMMAND/HEALTH layouts, current mask3 configuration support and default mode0 behavior.
  - Native feature declaration: no shared app edit/new macro is requested. The existing app already ORs the complete control-owned `RRV2_CONTROL_CONFIG_FEATURES` value. After actual behavior passes, T05a may extend that owned declaration from mask3 to mask15 (configuration-dependent control features bits0|1|2|3), with required mask and default mode0 unchanged. The T04b contract sentence authorized exactly its then-implemented bits0|1; it does not freeze the macro against a later truthful owner extension. Document this scope clarification in control.md. Provider tests may exercise the existing app with a synthetic declared mask15, without shipping authority support or depending on unmerged T05a code.
  - Mode scope clarification: preserve the frozen AUTHORITY prefix, which contains no mode. The planned host arbiter owns explicit manual/waypoint/explore/calibration mode and mission suspension/takeover; the remote device owner is conservatively manual/remote under one grant, while local autonomy modes remain later T11c work. Host mode change still requires STOP/release and a new acknowledged epoch, never silently relabels a live grant. No private mode bits in owner_id, new wire suffix or implied local autonomy. If the contracts owner/integrator requires firmware to distinguish remote mission modes, resolve that wire contract explicitly before dependent T05a implementation.
  - Acceptance: independently passing actual runtime/transport tests verify omitted-callback compatibility, exactly assigned sequence matching encoded wire, callback before drain and early correlated receipt, pre-assignment rejection, callback Error/exception/awaitable, cancellation before/after assignment, failed drain, concurrent sequence uniqueness, no bytes on rejected callback, and stale replacement/reused-ID isolation. Cross-language Grant boundary/immutability tests and capability selection matrices cover missing/required bit3 and transitive dependencies. Existing actual app tests may cover the unchanged generic declaration with synthetic mask15 under default and opted-in modes; no new app hook is required. No unmerged T05a behavior can be imported/required for this provider to pass. Additive provider is not permission to move or to infer authority from plain ACK.
  - Dependency impact: blocks T05a shared-value implementation and actual acknowledged takeover/motion caller integration; independent internal core work using only landed types may proceed when integrator resumes it. Integrator chooses exact metadata/dependency serialization on existing T21d before granting any transport write, particularly against T07b and successors. No new card requested.

- REQ-T05a-2 | target owner: integrator metadata amendment for this existing control card | exact path requested in T05a Owns: `host/tests/control/test_config_activation.py` | unresolved; no resolution SHA.
  - Reason: actual T04b native SDK/app fixtures explicitly link configuration/motors/service source lists. A separately compiled actual `src/control/arbiter.cpp` used by service/motors will require adding that source to the two fixture link commands; current T05a Owns excludes this prior control test. Do not create a private production fallback, include an implementation .cpp, or weaken old configured-motion inhibition assertions to evade the link requirement.
  - Proposed amendment/acceptance: grant only additive actual-source link maintenance in that exact existing test file; preserve all prior T04b assertions (configured legacy drive remains inhibited without authority) and keep new behavior tests in T05a-owned `test_authority.py`/`authority_harness.cpp`. No new shared fake SDK calls are presently required: existing esp_timer_get_time/motor mutex/timer/NVS adapters cover the planned independent timer and actual control caller. New shared fixture needs discovered later still require a precise request.
  - Dependency impact: this metadata amendment enables later native integration but does not resolve REQ1 or authorize consuming unmerged interfaces. Author is explicitly QUIESCENT for this amendment and provider coordination.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: Created `task/T05a` from main `82d463eabe91ad19c9abae039365ca39b7d7c1ab` at `/Users/gbernal/dev/RRV2-T05a`. Start commit contains coordination only; no implementation yet.


### Audit/request checkpoint (2026-10-01)

- Done: verified assigned worktree/branch and dependency baseline; read AGENTS/ROADMAP/card/current control, typed authority/motion/HEALTH contracts, runtime/transport sequence path, native policy/app/OTA/STOP hooks and source-link fixtures. Confirmed ordinary command ACK cannot be treated as grant; authority epoch must come from correlated HEALTH with owner/expiry/config evidence. Identified the precise shared provider and prior-owned test-link gaps above before dependent edits. Created isolated Python3.12 environment and installed only declared host requirements. No implementation or feature advertisement changed.
- Next: integrator reads/assigns REQ1 to existing T21d with exact serialized ownership/graph and considers REQ2 metadata amendment; record accepted main resolution SHA and resume same T05a. Independent bounded arbiter implementation can then proceed against landed contracts, with real caller integration waiting for provider merge. Final acceptance still requires conflicting owners/generation/manual takeover/OTA/STOP/expiry/reconnect tests, full host suite, all12 builds and actual opted-in caller proofs.
- Gotchas: the existing AUTHORITY payload does not contain a mode; do not invent extra bits or claim local autonomy. Bit2 currently lacks its grant-delivery HEALTH dependency. The sender's current RequestMeta.command_seq is a placeholder and must never be guessed as wire identity. Native config remains fail-closed; raw PWM is not a fallback for rejected active config. No hardware operation, secret access, environment copying, merges or pushes.
- Branch state: `/Users/gbernal/dev/RRV2-T05a`, `task/T05a`; base main `82d463eabe91ad19c9abae039365ca39b7d7c1ab`; helper start `d458ec5`; no implementation commit yet. This checkpoint changes only own card and decision inbox. After commit, clean tree/no intended untracked files/no running sessions; author explicitly **QUIESCENT** for exact amendments. Outstanding REQ-T05a-1/-2 unresolved. No full suite/build pass claimed for an unimplemented card.
- Checks: `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv` and `uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt` passed. Audit is read-only apart from these owned coordination notes; ownership/diff checks recorded in final checkpoint report. Full author gates deferred until implementation, never waived.

## Integrator provider resolution

REQ-T05a-1 resolved by independently accepted T21d merge `65a9718cbc29fd110d01ffa2d062f8aed0f48138`. Shared values, real caller provider tests and contracts are on main. REQ-T05a-2 exact test source-link grant resolved main43b38c6. Resume existing retained branch after integrator rebase; control owns actual authority and trusted barrier proof.

## Incoming network request amendment

REQ-T07b-3 is assigned here after author quiescence5886170d94b4cbaa4f478632a6241e68bdd43b8f. Exact existing ownership suffices: host/rrv2/control/mission.py and host/tests/control/test_authority.py. No transport/protocol files are granted; provider must pass independently with existing transport. Main T07b depends on T05a and remains blocked until accepted resolution SHA. Worker resumes its existing coherent authority checkpoint; no new card or separate scaffold is created.
