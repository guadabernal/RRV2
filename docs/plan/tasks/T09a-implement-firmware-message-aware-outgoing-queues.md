# T09a – Implement firmware message-aware outgoing queues

Status: done | Lane: network | Branch: task/T09a
Depends on: T08b
Original task: 9

Owns (may edit):
- `src/network/**`
- `include/network/**`
- `host/tests/network/test_tx_queue.py`
- `host/tests/network/queue_harness.cpp`
- `host/tests/network/diagnostics_harness.cpp`
- `host/tests/network/liveness_harness.cpp`
- `docs/plan/tasks/T09a-implement-firmware-message-aware-outgoing-queues.md`
- `docs/plan/decisions/T09a/DECISIONS.md`

Reads (context only):
- `src/network/`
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

Goal: Replace the flat transmit buffer with bounded per-purpose records and reserved control capacity. Coalesce state and drop complete obsolete unsent measurements while preserving partially sent frames.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original fleet_network.cpp:42 appends into 8192 bytes, drops new TOF/IMU/LOG on overflow, and disconnects for STATE/ACK overflow; sent prefixes are not reclaimed until the entire buffer drains.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test partial send/EAGAIN, urgent ACK, full sensor queue, state coalescing, and reconnect cleanup with byte-exact decoding.
- Assert bounded bytes/records and visible acquisition gaps even when transmission sequencing stays contiguous.
- No arbitrary byte removal or replay of stale motor commands.
- Deliver bounded retained T06a diagnostics to the host through the existing redacted LOG channel (or an already approved equivalent preserving original identity), with event/loss identifiers, original boot/session, source/reason/detail/code and bounded metrics. Test reconnect replay, overflow reporting and slow links without recursive diagnostic logging or starvation of reserved control capacity. Current transport envelope identity must not replace historical event identity.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T09a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T09a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: Created `task/T09a` from main `3388c452366d70c8c3a07d3e23bfc45ad6bf704c` at `/Users/gbernal/dev/RRV2-T09a`. Start commit contains coordination only; no implementation yet.


### REQ-T09a-1 — priority-aware shared completion assertion

- Target owner: existing contracts maintenance (T21d), integrator-assigned after current M10 gate; no new card.
- Exact requested paths: `host/tests/foundation/native_network_binding.cpp` (completion scenario assertion currently at line225) and `host/tests/contracts/test_network_queue_provider.py` (independent selector/assertion regression). No production protocol/runtime change or other fixture assertion requested.
- Concrete failure: `/tmp/T09a-target5.log` reports **42 passed, 1 failed** across new queue tests, existing heartbeat/query tests and foundation network binding. Sole failure is completion's `outgoing.back().kind==12 && outgoing.back().size==4 && memcmp(outgoing.back().payload,"path",4)==0`. New control-first selection can send the copied control completion before already pending telemetry; final position no longer identifies that completion. Payload-copy, control order, session identity and contiguous transport sequence remain required.
- Proposed selector: owned public `RRV2_NETWORK_TX_QUEUE_VERSION == 1` denotes the actual bounded message-aware implementation. Absent selector preserves the exact original assertion; unsupported values fail closed at compile time. Under version1, locate the newly emitted command ACK (correlation10) and reservation completion, require each exactly once in their original control order, exact original ACK and `kind12/size4/path` bytes, current authenticated identity and contiguous transmission sequence; permit independently valid trailing telemetry/diagnostic LOG only. Keep producer-buffer mutation and stale completion rejection checks unchanged. Do not use generic marker presence to bypass assertions.
- Provider acceptance: independent absent/version1/unsupported selector checks, with version1 positive trailing-telemetry case and negative missing/duplicate/mutated/reordered completion/correlation/sequence cases. Full current-main suite/builds must pass before integration. T09a supplies the declaration only with actual queue behavior; no shared fixture edited here.
- Dependency impact: T09a full acceptance blocked solely on this exact shared characterization migration; pending implementation audit/final gates remain T09a work. Resolution: **pending integrator/provider merge**.

### Checkpoint 2026-10-01 — request-only submission, not REVIEW

- Done: Implemented owned WIP bounded copied-payload arena and immutable active frame; wire-byte cap8192, record cap64, reserved4130 control bytes/32 record slots; latest unsent STATE/IMU/ToF-per-sensor replacement; transactional rejected replacement; control-first frame selection; sequence assignment at selection with explicit nonzero reservations checked and never rewritten. Partial bytes/EAGAIN stay pinned. Fixed-storage numeric RRD1 diagnostic LOG replay retains original event identity/IDs/metrics and boot-scoped loss ranges, one outstanding record/250ms admission, completion-based cursor, reconnect replay, bounded service after four noncontrol selections. Replay-caused whole-record eviction counts losses without recursively emitting queue-drop events; separately named delivery_dropped reports delivery-side totals. No radio/reconnect/deadline/motion-policy change intended.
- Done: Fresh isolated Python3.12 locked editable install via `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`. New actual-source ASan/UBSan queue scenarios cover partial/EAGAIN, pressure/urgent ACK, latest STATE, typed acquisition gaps with contiguous wire sequence, reconnect erase/no old frames, historical replay/loss, slow replay, sustained producer replay progress, oversized replacement, immutable explicit sequence rejection and bounded control exhaustion. Targeted command: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/network/test_tx_queue.py host/tests/network/test_host_heartbeat_native.py host/tests/foundation/test_native_network_binding.py`: **42 passed, 1 shared assertion failed in9.68s**, log `/tmp/T09a-target5.log`.
- Next: Integrator routes REQ-T09a-1 through existing contracts owner, records accepted merge, rebases retained tree and explicitly resumes author. Then complete queue/diagnostic audit and remaining owned regressions; run exact fullhost, all12 AGENTS firmware builds, actual Plus mode1/CAM mode2, coordination/ownership/diff. No fullsuite/build claim at this checkpoint. The truthful queue marker and preserving uptime on an explicit reserved-sequence frame were added after the targeted run; final exact-source checks still required.
- Gotchas: Earlier development logs `/tmp/T09a-initial.log`, `initial2`, `queue1`, `target2`, `target3`, `target4` capture corrected own compile/SDK macro, stack scratch, signature and scenario setup issues; no submitted independent gate failure. Shared foundation max1536 stack/no-heap checks now pass. One-byte progress heartbeat exposed initial16-slot congestion; fixed64 slots pass that unchanged test. No hardware/secret access/upload, no shared path edited. The existing8192 wire-byte budget now additionally needs fixed active-frame/record metadata/replay scratch storage; firmware RAM results pending. Diagnostic completion means successful socket handoff, not host acknowledgment; reconnect intentionally replays retained records by original boot/event IDs, so consumers can identify duplicates. Optional human radio qualification remains outside this card.
- Branch state: `task/T09a` at `/Users/gbernal/dev/RRV2-T09a`, base main `3388c452366d70c8c3a07d3e23bfc45ad6bf704c`, startup `28f13ec6f55121721acf4cc9743340bcc433c7bb`. This checkpoint commits all owned intended WIP/new tests/notes; no foreign edits. REQ-T09a-1 unresolved. Author will report exact checkpoint SHA and explicitly QUIESCENT after commit/checks, with no remaining author process; no commands after quiescence until assigned resumption.

## Integrator request intake

Quiescent checkpoint e1c2d973f641b09108bbc638a41cd22f27802910 preserved. REQ-T09a-1 awaits the existing contracts maintenance assignment after M10 cleanup. No product acceptance or submitted-gate correction quota used.

## Integrator REQ-T09a-1 routing

Assigned existing contracts T21d M11 with exact two shared fixture/test paths. Preserve original absent/0 final-position assertion, strict integer1 priority-aware exact completion/ACK identity/bytes/correlation/order and full contiguous sequence checks; malformed/unsupported selectors reject. No unfinished queue import into provider, no source-list or protocol change. T09a remains blocked/quiescent until accepted merge and rebase; source audits/full checks still required.

## Integrator REQ-T09a-1 resolution and resumption

Provider resolved at accepted main merge `f1858adf1be860215305c5fddcc2db520ec3f9ef` (T21d M11), independently2251host/all12/ownership4. Exact completion helper retains legacy assertion and strictly validates new-window priority-aware ACK/result identity/bytes/correlation/order/sequence and bounded UTF-8 LOG. Resume retained checkpointe1c2d973f641b09108bbc638a41cd22f27802910 after integrator rebase; no new startup or ownership expansion. Root preliminary source audit found no additional demonstrated blocker, but final tests must include valid explicit reserved sequence+uptime preservation, final declaration behavior and actual RAM accounting. Document strict STATE priority throughput tradeoff without claiming fair delivery across sensor streams. Complete all original acceptance/fullhost/all12/actualPlusmode1/CAMmode2/coordownership/handoff.


### REQ-T09a-2 — exact heartbeat reply window under actual queue version1

- Target owner: existing contracts maintenance T21d, integrator-assigned; no new card or production interface change.
- Exact paths: `host/tests/fixtures/wire/native_callers.cpp` (heartbeat scenario's final-frame assertion at line171) and `host/tests/contracts/test_network_queue_provider.py` (strict selector/helper regressions). No other native caller scenario or policy assertion migration requested.
- Concrete failure: all six `test_actual_app_protocol_keepalive_independent_of_control_features` combinations (mode1/2, declared control features0/3/15) fail `sent.back().kind==4 && get(sent.back().payload,4)==seq && sent.back().payload[4]==0` after retained RRD1 LOG delivery correctly follows the control ACK. Actual compiled `callers-1-0 heartbeat` independently reproduces the same line171 assertion. Firmware remains connected and preceding authenticated/no-control-effects assertion passes.
- Proposed exact behavior: absent/0 `RRV2_NETWORK_TX_QUEUE_VERSION` retains original final-position assertion; exact integer1 captures the write-window before each injected heartbeat, then requires exactly one new ACK with original correlation/status/bytes and current v2 robot/boot/session identity. Validate full contiguous transmission sequence (existing frames() check remains). Permit only independently valid trailing noncontrol output; in this actual fixture captureState returns false, so no fabricated STATE acceptance is required: bounded redacted UTF-8 LOG is the concrete extra output. Preserve all protocol mode/selection/authentication and zero typedCalls/configs/drives/unchanged stops assertions, with no guessed authority renewal or health frame.
- Provider acceptance: independently compile absent/0/1 plus malformed/unsupported selectors; version1 positive LOG-after-ACK and negative missing/duplicate/wrong-correlation/wrong-status/identity/version/mutated ACK, reused-old ACK outside the window, reordered control/unexpected frames, noncontiguous sequence and invalid/unredacted/oversized LOG. Old path still rejects trailing LOG. Current-main fullsuite/all12 must pass independently before T09a consumes provider.
- Dependency impact: blocks final T09a acceptance only; source remains owned and complete pending requested fixture migrations/final regression. Resolution: **pending**.

### REQ-T09a-3 — exact owned network fixture migration grant

- Target owner: integrator grants this existing T09a author only the following two existing network test scenarios; these are not shared protocol fixtures and do not require another card.
- Exact paths/scope: `host/tests/network/diagnostics_harness.cpp` queue scenario at lines185–194; `host/tests/network/liveness_harness.cpp` progress scenario setup at lines186–189. Preserve all other assertions/scenarios, reconnect/query/identity checks and SDK adapters.
- Concrete failures in full run: diagnostic queue asserts the former flat-buffer8104 bytes/one drop after five2000-byte same-stream ToF records. New complete-record coalescing intentionally retains2026 wire bytes and counts four obsolete records, with first drop event metric7=1/metric5=2026, truthful high-water and empty-after-disconnect. Liveness progress assumes its4000-byte ordinary LOG stays queued unsent through a later replay admission; replay may now reclaim this whole unsent LOG to guarantee operator diagnostic progress.
- Proposed acceptance migration: under the actual strict queue version1 declaration, assert latest-only diagnostic queue bytes/coalesced count and preserved original event/drop/high-water identity semantics. For progress, explicitly advance one positive byte of the4000-byte LOG before the loop so the existing immutable-active-frame rule supplies a real pending backlog. Retain six3000ms progress steps, unchanged sendProgressAt/current-link evidence, exact5000ms live/5001ms send-stall boundaries and STOP/failure cause assertions. Keep the original absent/0 path if the fixture still characterizes old sources; malformed/unsupported selectors reject.
- Dependency impact: T09a needs this narrow Owns/acceptance grant before editing those test paths; no implementation workaround or deadline change. Resolution: **pending integrator amendment**.


### Resumed checkpoint 2026-10-01 — complete failing gate, not REVIEW

- Done: Resumed preserved queue checkpoint on accepted M11 base `02f78ce4b5d7fa6502d20ae01c5f31d0998aab17`; REQ1 resolved by `f1858adf1be860215305c5fddcc2db520ec3f9ef`. Final implementation commit **`c78260262e1bf979a8a52337623c11f11735561d`** adds valid explicit reserved-sequence/uptime and exact copied-byte partial/EAGAIN proof, actual version1 marker assertion, fixed storage assertions and maximum diagnostic replay values. Corrected metric11–13 representation to unsigned U64 per shared contract; other metrics stay signed64. Documented strict STATE priority and limited diagnostic fairness without a sensor-stream fairness claim.
- Checks: Locked isolated Python3.12 editable sync refreshed successfully. Targeted exact-source command selecting `host/tests/network/test_tx_queue.py`, `test_host_heartbeat_native.py`, foundation `test_native_network_binding.py` and contracts `test_network_queue_provider.py`: **95 passed in19.95s**, `/tmp/T09a-resumed-target-final.log`. Earlier resumed target `/tmp/T09a-resumed-target.log` was94pass/1invalid test-event failure (metric16 did not match source); fixed vector and unsigned metric formatter verified by final target. This was author development, not submitted acceptance.
- Checks: Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` completed **8 failed,2257 passed,16 warnings in457.84s**; final-source log **`/tmp/T09a-final-host.log`**. Six actual native caller heartbeat last-frame assumptions are REQ2; one old flat-buffer diagnostic assertion and one unsent-LOG liveness backlog assumption are REQ3. Complete exact failure names are at log end. No other failed case, skip or waiver; full host acceptance is blocked, not green.
- Checks: **All12 AGENTS firmware builds plus actual Plus mode1/CAM mode2 passed on final source**. Logs `/tmp/T09a-final-build-<environment>-default.log` for rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam and their four OTA variants,bringup,conntest,tofinit,camtest; opted-in logs `/tmp/T09a-final-build-rrv2-mode1.log` and `/tmp/T09a-final-build-rrv2_cam-mode2.log`, using `-DRRV2_PROTOCOL_MODE=1/2`. Both confirm changed network compilation. Exact AGENTS dummy credentials/private-header absence checked; no upload. Earlier `/tmp/T09a-build-*` matrix also passed but overlapped the formatter correction, so those are superseded and not exact final-source evidence.
- Checks: Coordination **30 passed in25.742s** (`/tmp/T09a-coordination.log`), plan validator **PASS** before blocked checkpoint (`/tmp/T09a-plan.log`), ownership **PASS10 changed paths** against main base02f78ce, `git diff --check` PASS. Blocked local status is now intentionally ahead of main's in-progress ROADMAP; no other validator exception asserted.
- RAM evidence: Actual ESP32S3 compiler and final firmware ELF symbols show8192-byte arena +8272-byte Queue object =**16464 bytes**, including64 descriptors of64 bytes each and one4130-byte active buffer. Replay event368 +formatter1032 +cursor8 +timer4 =**1412 bytes** fixed additional owner state, total**17876 bytes** for these queue/replay allocations. Standalone type-layout object `/tmp/T09a-layout.o` confirms sizes with the production target compiler; final firmware symbols independently confirm arena/Queue/event/formatter sizes. Static image RAM (of327680): Plus143920,WT901141416,CAM144480,CAM-no-camera139840 (same respective OTA values); Plus mode1 **151008**, CAM mode2 **151568**. No queue heap allocation; shared native max1536-byte stack/no-allocation-symbol gate passes. These are static build budgets, not live heap minimum or hardware radio/latency qualification.
- Next: Integrator routes exact REQ2 through existing contracts maintenance and grants exact REQ3 scenario ownership to this card after quiescence. Resume only after accepted provider SHA/amendment and explicit assignment; migrate only granted test assumptions, rerun exact full host/all12/opt-ins/coordination/ownership and submit REVIEW only when green. Do not suppress diagnostic delivery, undo coalescing, alter deadline boundaries, weaken authentication/heartbeat safety, or add a new card.
- Gotchas: Strict STATE priority may defer sensor streams under continuous slow traffic; optional fair-sensor throughput tuning is not claimed or required to validate present operator replay/control progress. Diagnostic cursor means completed socket handoff, not remote acknowledgment; reconnect replays retained records by original boot/event ID and can duplicate them intentionally. REQ2 and REQ3 remain unresolved. No physical robot, secret, remote or shared-fixture edits.
- Branch state: `task/T09a` in `/Users/gbernal/dev/RRV2-T09a`; accepted base `02f78ce4b5d7fa6502d20ae01c5f31d0998aab17`, integrator-rebased preserved source `3a9f24a640091c9283e6bba3735479c25610c826`, final implementation `c78260262e1bf979a8a52337623c11f11735561d`. This handoff/request commit includes all intended owned changes; after commit the tree is clean and all author processes have exited. Author reports exact checkpoint SHA and explicit QUIESCENT, then performs no command/amendment until reassigned.

## Integrator REQ2/REQ3 intake and exact amendment

Checkpoint48f223147290618fb686cce13c6f51a64af61c30 explicitly BLOCKED/QUIESCENT; clean/no processes. All eight failures and existing assertions reviewed, no submitted independent-gate correction consumed. REQ-T09a-2 assigned existing contracts T21d M12 exact two paths; wait for accepted provider SHA before final resumption.

REQ-T09a-3 approved: only diagnostics_harness.cpp queue scenario latest-only2026-byte/four-drop assertions and first-drop/high-water/disconnect preservation; only liveness_harness.cpp progress setup pinning one positive byte before existing six3000ms steps. Keep exact5000ms-live/5001ms-stall and all other identity/STOP/timing assertions. Any selector uses exact0/1 semantics with malformed rejection. No other scenario, production-policy or shared fixture grant. Resolution is this committed main amendment (record SHA on resume). Same-lane predecessor cards are done; added exact paths create no cross-lane overlap. T09a remains blocked pending REQ2 and explicit rebase/resumption.

## Integrator limited resumption for resolved REQ3

REQ-T09a-3 resolved by main amendment `b5d858b9a02616c00bb95f457c3da5d6d5aa8ef9`; exact two fixture scenarios are granted. Author may now complete only this independent owned migration and focused regressions after root rebase. REQ-T09a-2 remains unresolved: do not edit shared paths or claim a passing complete suite/review; wait for accepted M12 before final full verification. This partial assignment does not waive any request or acceptance and keeps network lane reserved. Root will explicitly quiesce before any subsequent rebase/main-card amendment.


### Limited REQ3 completion checkpoint — waiting for M12

- Done: Implemented only granted `diagnostics_harness.cpp` queue scenario and `liveness_harness.cpp` progress setup in **`0a16f5050205fede253004aa5c5edbf758f858d5`**. Exact absent/0 selector preserves legacy behavior; exact1 expects2026 pending bytes/four obsolete same-stream drops, while the first diagnostic event retains metric7=1 and its actual2026-byte queue observation. High-water/disconnect assertions remain intact. Progress now sends exactly one byte of the4026-byte framed LOG first, making it immutable active backlog before the original six3000ms steps; unchanged5000ms-live/5001ms-stall, identity, STOP and reason checks all pass. No production or shared fixture changes in this limited resumption.
- Checks: Locked isolated Python3.12 project sync PASS. `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/network/test_firmware_diagnostics.py host/tests/network/test_firmware_liveness.py host/tests/network/test_tx_queue.py host/tests/network/test_host_heartbeat_native.py` → **94 passed in12.63s**, `/tmp/T09a-req3-focused.log`. Compiled the exact selector blocks extracted from each actual modified scenario in temporary C++ artifacts: absent/0/1 accepted with correct branch value;2,0+1,1u,true,false,empty,string1 rejected (20 total compile cases). `git diff --check` PASS; ownership PASS11 paths before handoff (card will become12th changed path).
- Next: Parent accepts M12, records REQ2 provider resolution, rebases this retained tree and explicitly resumes final T09a gates. Then run fullhost/all12/Plusmode1/CAMmode2/coordination/ownership on the complete accepted-provider source and submit REVIEW only on success. No fullsuite/build rerun or claim made in this deliberately limited test-only resumption.
- Gotchas: REQ3 resolved by grant `b5d858b9a02616c00bb95f457c3da5d6d5aa8ef9`; **REQ2 still pending accepted M12 merge**. Previous2257pass/8fail full run remains historical evidence, not a current passing gate. No other scenario, timing, source, dependency or protocol behavior changed; no hardware/secret/remote work.
- Branch state: `task/T09a`, `/Users/gbernal/dev/RRV2-T09a`, base main **`f7f094f5ff3cc1184058e28f581a17bef7358106`**, integrator-rebased source **`d683aa9989d2e648ffb518113a13497b84aef1ef`**, last fixture implementation **`0a16f5050205fede253004aa5c5edbf758f858d5`**. Handoff/inbox committed next; tree clean and author processes exited at explicit QUIESCENT report. No further command/edit/amendment until parent resumption.

## Integrator REQ2 resolution and final resumption

REQ-T09a-2 resolved by accepted contracts M12 merge `475eabe5d2574ca5ee2e7a48595a20d811c798d5`: root2355host/all12/ownership4 stableclean. REQ3 migration already completed492239f with94focused and exact preserved deadline/drop semantics. Root reviewed those changes without remaining blocker. After root rebase of retained492239f onto this acceptance, resume final queue audit and exact fullhost/all12/actualPlusmode1+CAMmode2/coord/ownership checks. No unresolved provider request or acceptance waiver; submit review only on complete green source. No second startup.


### Final author REVIEW handoff — all provider requests resolved

- Done: Complete T09a implementation and actual-source acceptance are verified on **`7d76dca1f6ab516fba715b8f2dbf8f8ac43effc8`**, rebased onto accepted main **`97ed5547335ad87d6a2edfba69b7e85d2c432920`**. Fixed copied records/coalescing/control reservation preserve immutable partial frames and contiguous transmitted sequence; typed acquisition gaps remain visible. Explicit reserved sequence/uptime and copied payload bytes are verified. Numeric RRD1 LOG replay preserves original boot/session/event/loss identity and metric domains, has bounded admission/service, counts pressure without recursive diagnostic events and replays retained history after reconnect. Existing host `_receive_log` admits the message text to its event/recording path; no new host or wire implementation was needed.
- Done: All requests are resolved: REQ1 provider **`f1858adf1be860215305c5fddcc2db520ec3f9ef`**, REQ2 provider **`475eabe5d2574ca5ee2e7a48595a20d811c798d5`**, REQ3 exact grant **`b5d858b9a02616c00bb95f457c3da5d6d5aa8ef9`** plus owned migration (original0a16f50, rebased **`d768b16`**). Strict shared completion/heartbeat tests and exact prior-network diagnostic/progress tests pass without weakening auth, identity, control effects or deadline edges. No outstanding request or known acceptance blocker.
- Checks: Refreshed isolated locked Python3.12 editable project installation. Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` completed **2369 passed,16 warnings in396.28s**, final log **`/tmp/T09a-post-M12-host.log`**. This complete run includes all14 new actual-source queue scenarios, unchanged heartbeat/query and liveness tests, strict M11/M12 selectors and native stack/no-heap checks. Earlier focused94/95 results and failed2257/8 run above remain historical, explicitly superseded by this exact-source passing gate.
- Checks: **All12 AGENTS PIO environments passed**, plus actual `rrv2` protocol mode1 and `rrv2_cam` protocol mode2. Logs **`/tmp/T09a-post-M12-<environment>-default.log`** for rrv2,rrv2_wt901,rrv2_cam,rrv2_cam_nocam,their four OTA variants,bringup,conntest,tofinit,camtest; opt-in logs **`/tmp/T09a-post-M12-rrv2-mode1.log`** and **`/tmp/T09a-post-M12-rrv2_cam-mode2.log`** confirm network source compilation. Used exact AGENTS dummy credentials and `-DRRV2_PROTOCOL_MODE=1/2`; confirmed private header absent. No upload or hardware operation.
- Checks: Coordination **30 passed in32.379s**, `/tmp/T09a-post-M12-coordination.log`; pre-review plan validator **PASS**, `/tmp/T09a-post-M12-plan.log`. Ownership passed11 implementation/inbox paths before final card,12 with this handoff; diff whitespace check PASS. Review status is intentionally ahead of ROADMAP's in-progress status, so the only permitted final plan-validation difference is that local status mismatch. No assertion, test, build or request waived.
- Current memory evidence: Latest actual CAM mode2 ELF reconfirms arena8192 +Queue8272 =**16464 bytes**, replay Event368 +Log1032 +cursor8 +timer4 =**1412**, combined fixed queue/replay allocations **17876 bytes**. Current rebased static RAM includes accepted T11b work: Plus168288,WT901165384,CAM168000,CAM-no-camera163376 bytes (same respective OTA values); opted-in Plus mode1 **175376/327680**, CAM mode2 **175088/327680**. Prior lower whole-image totals above belong to the earlier base; queue layout itself is unchanged. Builds and linker symbols are not live-heap, radio, latency or physical fleet proof.
- Next: Integrator reviews, rebases if main advanced, independently runs fullhost/all12/ownership and required opt-ins, then merges and marks done. This author submits REVIEW only and will perform no further commands after explicit QUIESCENT until reassigned.
- Gotchas: One active frame remains pinned even before its first positive send after EAGAIN; reserved control follows only at a frame boundary. Fully exhausted control storage fails closed. Strict STATE priority may defer sensor streams on sustained slow links; bounded diagnostic opportunity does not claim fair sensor throughput. Optional future sensor fairness tuning remains follow-up, not required work. Diagnostic completion is successful socket handoff, not remote acknowledgment; reconnect intentionally permits deduplicable repeated boot/event IDs. All physical radio/heap/thermal/performance qualification remains pending outside this tooling card.
- Branch state: **`task/T09a`**, **`/Users/gbernal/dev/RRV2-T09a`**, base **`97ed5547335ad87d6a2edfba69b7e85d2c432920`**, exact tested source **`7d76dca1f6ab516fba715b8f2dbf8f8ac43effc8`** (product correction5b00d20, fixture migrationd768b16 after integrator rebase). Final handoff/inbox commit follows; report its full SHA with clean tracked/untracked state and no author processes. No unresolved requests. Explicit **QUIESCENT** at submission, with no post-submission edits or commands.

## Integrator acceptance

- Accepted source `797bde6bad01cc1dd1be75d43cd535567dfd1bd2`; tested main `1a41987631accd7b83e35455bd5393c0dab10f47`; merge `8fae71ba0dbf85343039732610fe18af4b24a5ab`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T09a.json`. Physical evidence remains pending where applicable.

- Final independent acceptance:2369passed16warnings385.16s/all12/ownership11 stableclean; actual Plusmode1 12.72s/CAMmode2 15.16s passed same source/main. Proof T09a-opt-in.json. Merge8fae71ba0dbf85343039732610fe18af4b24a5ab; all three requests resolved as above; physical tests pending.
