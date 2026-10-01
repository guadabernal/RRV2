# T09b – Implement host writer and subscription backpressure

Status: in-progress | Lane: network | Branch: task/T09b
Depends on: T09a
Original task: 9

Owns (may edit):
- `host/rrv2/transport/**`
- `host/rrv2/registry/**`
- `host/tests/network/test_backpressure.py`
- `host/tests/network/test_host_liveness.py`
- `docs/plan/tasks/T09b-implement-host-writer-and-subscription-backpressure.md`
- `docs/plan/decisions/T09b/DECISIONS.md`

Reads (context only):
- `host/rrv2/transport/`
- `contracts/interfaces/`
- `host/rrv2/storage/`
- `host/rrv2/api/`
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

Goal: Use bounded per-robot writers and consumer subscriptions with explicit overload policies. Ensure STOP bypasses ordinary pending work and slow consumers cannot starve transport.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original _send rejects at eight pending ACKs and awaits drain in the caller; any pending command suppresses further drive. Mapping and recording consumers currently share receive execution.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test slow reader, slow mapper subscription, ACK backlog, STOP priority, and independent robot throughput.
- Drop/coalesce only contract-approved data classes and expose queue age/loss counters.
- Make admission capacity configurable for 4/8/16 simulated robots while preserving the legacy default of four; add limit/rejection tests.
- Use storage/mapper interfaces; do not edit their implementations.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T09b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

### REQ-T09b-1 — runtime capacity, STOP admission and optional consumer delivery

Status: resolved by accepted M14 merge55fa8a2e03225c7c95f98334643c9a59d166300f. Target owner: existing contracts card T21d maintenance M14, subject to integrator assignment. No permission is inferred from this request.

Exact proposed paths:
- `host/rrv2/runtime/server.py`
- `host/rrv2/runtime/launcher.py`
- `host/rrv2/runtime/services.py`
- `host/rrv2/transport/server.py` **only** the two optional keyword signature additions below; serialize against this quiescent requester.
- `contracts/interfaces/transport.md`
- `contracts/interfaces/gate-adapters.md`
- `host/tests/contracts/test_backpressure_provider.py` (new focused provider tests)

Evidence: FleetServer rejects max_robots>4 and both CLI count choices stop at4. Runtime `_send` enters `command_slot(s)` and calls `begin_command(s)` before creating the opcode-bearing packet; transport cannot identify STOP before FIFO admission/the eight-ACK rejection. Runtime mapping/recording and Services listeners remain inline; the current contract explicitly requires that ordering. Network-only queues cannot silently change these owner callbacks.

Proposed independently passing provider:

1. Accept exact integer capacity1..16 in FleetServer/CLI; preserve default4, demo default2 and demo<=capacity validation. Reject bool/noninteger/out-of-range constructor values. No simulator algorithm change. T09b owns subsequent bounded registry/handler admission changes and actual4/8/16 connection tests.
2. Change only transport signatures to `command_slot(self,s,*,command_op=None)` and `begin_command(self,s,*,command_op=None)`, initially accepting/ignoring the optional keyword with all current behavior unchanged. Runtime `_send` passes its actual opcode to both before reservation; never use free-form purpose as STOP evidence. Existing omitted calls remain compatible. The provider must pass independently on main, without T09b priority implementation. T09b later reserves STOP capacity within the existing maximum8 pending correlations, prioritizes unreserved work, and validates actual command bytes. No ACK is authority, issued correlation eviction, reserved sequence rewrite, active-frame preemption, timeout change, or motion lease extension is authorized.
3. Freeze a narrow optional runtime-to-transport delivery port, proposed `submit_consumer(s, *, topic, received_ns, value, deliver)->Submit`, discovered with documented optional getattr; absent port retains existing inline behavior. `s` is the existing privileged runtime/network captured-session adapter, not a domain/subscriber value. `value` is detached immutable owner work or an existing immutable ServiceEvent/Record; `deliver(value)` is a runtime-owned guarded owner-loop callback. Admission must be synchronous/nonblocking; network bounds queued plus in-flight item/payload/metadata bytes and schedules cooperative delivery outside receive dispatch. The provider must specify the closed allowed value alternatives and their byte accounting, rather than accept arbitrary objects or unmeasured closures. No queue/task is activated by the inert provider. Bind and test with a public fake admission collaborator; T09b implements the actual port after acceptance.
4. Preserve authentication/decoding/receipt capture, raw STATE and stopped evidence, ACK/config/authority result routing, estimator updates and sticky gap admission inline. Critical HEALTH/control routing must precede optional delivery. Keep legacy STATE pose/history and position observations inline. Never queue the whole STATE handler. For deferred work capture original receipt, sample/estimate/pose/quality and exact connection/config/reset context at admission; delayed processing must not read a newer pose or refresh readiness. Guard before/after any permitted await and before mutation; replacement/reset/close retires old work. Mapping integration only opts in after REQ-T09b-2's actual owner split exists; do not defer whole `receive_frame` or mutate mapping fields from runtime.
5. Optional Services delivery preserves the existing synchronous nonblocking listener contract, subscription count bounds, redaction, successful-admission order and idempotent cancellation. Original receipt time survives deferred ServiceEvent publication. Never invoke a closed listener or let one consumer's queue fill block another. Do not silently drop unclassified critical registry/config/reset transitions. Keep Recorder's synchronous write/close and existing successful-record semantics unless its owner provides a nonblocking port; queued admission is not persistence. No arbitrary thread offload of mapping/storage is requested.

Provider acceptance: actual runtime default4/explicit4,8,16 constructor and CLI tests plus invalid limits; actual `_send` keyword propagation for STOP and ordinary opcodes; omitted/new transport keyword compatibility with unchanged current behavior; rejected pre-admission produces no sequence/pending/assigned receipt/TX-record mutation. Actual runtime tests with a bounded fake consumer port prove paused cooperative mapping/subscriber delivery leaves raw stopped evidence/ACKs/current receipt processing live; original detached data and timestamps survive delay; rejected/full consumer submission is observable loss rather than malformed-peer failure; replacement/reset/close invalidates delivery; missing optional port exactly retains old behavior. Mapping split absence must retain synchronous legacy mapping, not claim isolation. T09b subsequently proves actual writer priority, bounded ACK reserve, independent robots, subscriptions/loss and admission capacity through owned tests.

Dependency impact: T09b actual runtime STOP/capacity/deferred-consumer integration waits for the accepted provider and recorded merge SHA. The two transport signature changes require requester quiescence; this checkpoint grants no concurrent edit permission. No wire/config schema changes, private policy reads or new cards. Resolution: pending.

### REQ-T09b-2 — mapping-owned immediate observation and detached integration split

Status: resolved by accepted M14 merge55fa8a2e03225c7c95f98334643c9a59d166300f. Target owner: existing mapping card selected by integrator, with contracts documenting the port in coordination with REQ1. Exact proposed implementation/test paths: `host/rrv2/mapping/state.py`, `host/rrv2/mapping/live_map.py`, `host/tests/mapping/test_deferred_mapping.py` (new focused tests). Exact contract path: `contracts/interfaces/mapping.md` (contracts owner only). This is a required owner boundary, not network permission to edit mapping.

Evidence: `MappingState.receive_frame` both calls `map.add_frame` and publishes `tofs`, `tof_at`, `tof`, `last_tof_at`. Host control consumes those latest observations. Deferring the whole call delays safety evidence. Existing STATE `observe_pose`/`record_position` supply legacy history. No existing public port separates immediate observation from integration with an immutable historical pose input.

Proposed provider: owner-loop synchronous `admit_frame(data,uptime_ms,now,anchored)->Result[MappingWork|None]` publishes validated existing latest/safety observations immediately, then returns a bounded detached integration input; `apply_frame(work)->Result[None]` applies that prepared input only to its captured current map/config/reset generation. MappingWork is mapping-owned immutable data, never Session/map/grid mutation access. It preserves actual observation time, copied frame data and actual available historical pose evidence; missing pose/anchor cannot become a synthetic pose or readiness. Capture an owner-local generation fence, do not invent wire/reset identity. Recheck stale inputs before map mutation. Existing `receive_frame` remains a synchronous compatibility composition of admission plus application with unchanged successful map results and latest-field values. Keep STATE history/position ports inline. Runtime may use the split only when both public methods are implemented; absence retains the legacy path. No scheduler/thread/storage engine is part of this owner provider.

Owner acceptance: actual uncalibrated/no-map and calibrated cases; immediate latest/safety fields with application paused; all sensor IDs/current timestamps unchanged; unchanged synchronous compatibility output; detached original frame/pose despite subsequent STATE/history advancement and source-buffer mutation; explicit unavailable-history/unknown-displacement behavior without extrapolation; old work rejected after reset/config/map replacement; ordered/coalesced delivery never replaces newer latest safety observations with older data. Runtime provider tests must use this actual owner port after it lands, including real control freshness while queued integration waits.

Dependency impact: mandatory before claiming actual deferred legacy ToF integration; independent cooperative external subscriptions need no mapper algorithm change. Arbitrary synchronous CPU/disk blocking is not solved by an asyncio queue: bounded execution/submap work remains T13b and durable asynchronous recording remains T15a. No acceptance is claimed for those future mechanisms. Resolution: pending.

## Handoff Notes

- Done: Verified helper-created worktree/branch, read current instructions/card/contracts and inspected exact caller/owner gaps. Committed request-only checkpoint for REQ-T09b-1/-2 plus decision proposals. No product/test implementation, startup repeat, environment install, hardware operation or secret access.
- Next: Integrator routes the exact existing-owner requests, serializes the two transport signature edits, records accepted resolution SHAs and explicitly resumes this same tree. Then implement minimum T09b writer/subscription acceptance. No new card or size split.
- Gotchas: Preserve T07b sequence/receipt/cancellation/heartbeat deadlines and T08b once-only retirement fences. Reserve STOP before ordinary work consumes the entire8-ACK budget; do not evict issued correlations. Whole legacy ToF deferral is unsafe. Cooperative consumer isolation is distinct from arbitrary synchronous CPU/disk isolation, and queue admission never implies durability or control authority.
- Branch state: Base main `f6d9c550669b462511b2aac6bb4a22e3d3ce4cf6`; startup `1c65d9e902afcacd96f811502b232c88a3ae5758`; branch `task/T09b` at `/Users/gbernal/dev/RRV2-T09b`. Last implementation commit: none. This request commit contains only this card and own decision inbox; its SHA is reported after commit. Outstanding requests: REQ-T09b-1/-2. No tests/builds run for this documentation-only blocked checkpoint; final full host/all12/coordination gates remain required after implementation. `scripts/agent/check-ownership.sh T09b` passed (2 owned paths, merge base as above); `git diff --check` passed. Intended dirty files before commit: this card and own decision inbox only; no untracked files. No task processes started; author explicitly QUIESCENT after final report, with no further commands until reassigned.

## Integrator provider routing

Checkpoint2f3f2d0e66c7881b88969148667deb0817285446 explicitly BLOCKED/QUIESCENT, request-only/ownership2/clean/no processes. Route REQ1 and the narrow REQ2 owner-boundary provider through existing contracts T21d M14 with an explicit temporary mapping exception, not requester ownership. Mapping T12a/T12b are done; T13a is quiescent and owns no host mapping implementation in its current limited assignment. Add T12a prerequisite to T21d to serialize the historical overlap; T12b and successors already depend on T21d. No new card, broad algorithm/worker change or schema/wire change.

M14 owns the exact mapping admission/application boundary and its tests only, preserving synchronous receive_frame compatibility. The actual network queues/priority/scale evidence remain T09b after provider acceptance. Cooperative backpressure is not arbitrary synchronous CPU/disk isolation; do not claim future submap/storage behavior. Requester remains quiescent during exact transport keyword compatibility changes; root may separately grant independent new owned queue work after those scopes are fixed.

## Integrator limited independent queue implementation

M14 exact scope approved at d80e8733ea9832201006a45257b5b87d6981f6ce, assigned to contracts. T09b may resume only independent network-owned queue/priority/subscription algorithms in new host/rrv2/transport/backpressure.py and host/tests/network/test_backpressure.py plus own card/inbox after root rebase. These are actual reusable parts of T09b, not another card or provider substitute. Do not edit transport/server.py, liveness.py, registry, runtime, mapping or shared providers while M14 is active. No marker or app wiring yet.

Keep reservations/active frames immutable, bound queued plus in-flight items and bytes, preserve cancellation/replacement/rejected-admission semantics and deterministic queue age/loss; tests should exercise real cooperative scheduling/backpressure and priority algorithms without asserting unimplemented integration. Only approved droppable classes coalesce. M14 owns closed public delivery values/actual signature compatibility; do not import unmerged provider code or guess its ABI. Requests remain unresolved until accepted provider SHA, so no full acceptance/review claim. Commit a clean coherent checkpoint and explicitly quiesce for eventual rebase/integration. Final fullhost/all12/ownership required after actual runtime integration.


## Limited implementation checkpoint — 2026-10-01

- Done: Implemented actual reusable private primitives only in `host/rrv2/transport/backpressure.py`, with tests only in `host/tests/network/test_backpressure.py`. Message accepts immutable bytes and preserves supplied acquisition identity; approved latest/sample policies evict only complete queued same-topic work after successful prospective admission. Control capacity is reserved in items and bytes. One active delivery is pinned/charged until explicit completion, including after close. Mailbox reports retained bytes, deterministic age, aggregate loss/replacement/rejection and a fixed16 recent-loss history. PriorityAdmission bounds queued plus active turns/futures, reserves priority capacity, admits before caller reservation, and never cancels active transport merely because admission time expires. No task/thread or application behavior starts on import/construction.
- Done: Isolated Python3.12 environment installed successfully with `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`, including editable local project. Exact focused command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/network/test_backpressure.py` passed **30 tests in0.12s**. Actual asyncio scenarios cover paused consumers, independent4/8/16 primitive instances, byte/item limits including active work, priority, cancellation before/after handoff, timeout, close with cancellation-resistant active task, preserved payload/acquisition gaps and bounded loss history. Initial development run had22pass/1fail from a test setup budget omitting two bytes in the longer ToF topic; corrected the budget to sum actual charges and asserted setup admissions; subsequent27 and final30 passed. No production failure was hidden.
- Next: Await M14 acceptance and explicit root rebase/resumption; record REQ1/2 provider SHA. Adapt these primitives to the accepted closed value ABI and actual transport policy/runtime subscription lifecycles, then implement real STOP/ACK reserve, identity/replacement fencing and registry4/8/16 capacity. Run final full host/all12/coordination/ownership after actual integration; these gates have not run for this limited checkpoint.
- Gotchas: This is NOT a runtime/caller acceptance or review submission. PriorityAdmission is a nonreentrant reservation gate; integration must retain the existing explicit policy callback/reentrancy barriers instead of recursively acquiring it. The adapter validates priority from actual STOP semantics, owns active write deadlines/cancellation failure cleanup, and fences identity before every handoff. Mailbox close rejects new work but retains active work until completion: adapter shutdown must retire/join actual callbacks before claiming public close completion. Accounting includes payload/record metadata plus separately fixed recent-loss storage; no allocator RSS or arbitrary synchronous CPU/disk isolation claim. No private copy of pending M14 delivery ABI, marker, future imported API, wire/policy change, or whole STATE/ToF deferral was introduced.
- Branch state: Base main `5c137277183837cc8f7002430aa63134580320b5`; root resume HEAD `4aa93068f41d510129573188c8ccbaa1c5a104e2`; last implementation commit `2541b673f674790bcdc2825fe0d444ecd7d340d6`; branch `task/T09b` in existing `/Users/gbernal/dev/RRV2-T09b`. REQ-T09b-1/-2 remain unresolved. `scripts/agent/check-ownership.sh T09b` passed before handoff (3 changed paths including root status annotation, then4 with inbox); `git diff --check` passed. Intended changes are only the two granted new files and own card/inbox; no foreign edits, untracked intended files, or task processes remain after commit. Final handoff SHA is reported separately. Author explicitly QUIESCENT after final report; no further commands until reassigned.

## Integrator final provider review notes for resumption

Read-only frozen M14 review12c4a119 found the accepted-direction public grouping/accounting/cancellation interfaces sufficient; no additional port requested. Implement transport retirement rejection before admission and callback, bounded per-consumer context cleanup, delayed arming (including eager task factory), and mapping FIFO across sensors. M14 author is correcting a weak-context edge before final acceptance; this draft SHA is not a resolution SHA.

One required owned integration detail: ConnectionServer.accept captures received_ns immediately after reading, while current dispatch computes a fresh time.monotonic() after awaited policy processing. Forward the already captured original receipt through owned dispatch to runtime handlers when available; preserve direct-dispatch omitted compatibility. Test a delayed policy so queue age and observation receipt cannot become artificially fresh. No new provider ABI/path is needed. Actual wire identity, raw-state/ACK admission and liveness fences remain unchanged.

## Integrator full T09b resumption after accepted providers

REQ-T09b-1/-2 resolved by M14 merge55fa8a2e03225c7c95f98334643c9a59d166300f, independently2580host/all12/ownership15. This supersedes the limited-private-kernel-only assignment: after root rebase, implement the complete existing T09b card within original Owns (host transport/registry, own test/card/inbox). Consume the accepted public provider interfaces and preserve all remaining acceptance. No runtime/mapping/shared edits granted. Keep full actual4/8/16 admission, STOP/ACK reserve and immutable active writes, slowconsumer/peer independence, cancellation/retirement/context bounds, original socketreceipt forwarding, and diagnostics/loss tests. Read final transport/mapping/gate-adapters contracts and retained checkpoint. No startup/new branch/newcard. Reuse same tree; complete fullhost/all12/coordination/ownership before review.


## REQ-T09b-3 — explicit absent-port shared characterization setup

Status: resolved by accepted M15 merge5f0368bb758cdc787540411832ef6850cff5e675; target existing contracts T21d maintenance, assigned only by integrator. Affected T09b final validation is stopped pending this independently passing fixture migration. No production fallback, shared edit, new card or changed critical-inline assertion is requested.

Exact paths/scenarios:
- `host/tests/contracts/test_backpressure_provider.py` — `test_absent_optional_port_remains_inline_and_critical_events_never_queued`: set the optional public `server.transport.submit_consumer = None` explicitly before the first optional STATE publication. Keep immediate STATE assertion, then install existing Paused collaborator and preserve immediate critical reset/no-queue assertions.
- `host/tests/contracts/test_host_transport_migration.py` — `test_gap_admits_raw_state_keeps_telemetry_and_records_unknown[result0/result1]`: explicitly omit the optional consumer port for this legacy receive_frame characterization. It replaces unpack_tof with synthetic invalid-shape data and spies on the legacy receive_frame method, so the new mapping admission/application branch is intentionally a different path. Preserve all control ordering, anchored=False, sticky unknown displacement, no pose/history insertion, recording and readiness assertions unchanged.
- `host/tests/foundation/test_host_lifecycle_seams.py` — `test_successful_dispatch_and_reset_feed_factories_without_raw_credentials`: explicitly omit the optional consumer port for this manually registered, unbound legacy Session fixture. Keep registry→STATE→reset service event order, detached data, redaction, successful-only notification and failed decode assertions. Do not fabricate authenticated transport binding or bypass current-generation admission.
- `host/tests/foundation/test_host_policy_binding.py` — `test_typed_delivery_routes_owners_and_detached_estimate`: explicitly omit the optional consumer port to retain this original owner routing/inline optional publication characterization. Preserve both health events, all original critical owner calls/order/identities, immutable estimate and capture/redaction assertions. The real queue legitimately coalesces two optional health snapshots delivered in one policy disposition; it must still deliver both critical control events inline.

Evidence: exact full command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` on the initial integration source completed **2611 passed, 6 failed, 16 warnings in338.05s**, log `/tmp/T09b-provider-audit-host.log`. Five failures are these four shared files; the sixth is REQ4 below. Optional STATE is correctly queued, synthetic legacy ToF does not enter receive_frame, manually unbound legacy sessions cannot submit authenticated consumer work, and latest health coalescing produces one optional snapshot. None justifies weakening production fences.

Proposed interface change: none. Explicit public absent-port collaborator setup is already accepted by M14 and must pass independently on current main before T09b merges. Existing absence/critical-inline/negative-quality assertions remain unchanged; no selector that silently skips assertions. Add independent explicit-present-port coverage only if needed to validate the helper; existing M14 Paused coverage and T09b real adapters already supply both paths. Exact owned T09b tests additionally prove two control events remain inline while optional HEALTH coalesces, and pending optional STATE is invalidated by reset while critical reset publishes immediately.

Dependency impact: final T09b full-suite/review submission remains blocked until accepted provider merge is recorded and author explicitly resumed. Resolution SHA: 5f0368bb758cdc787540411832ef6850cff5e675.

## REQ-T09b-4 — narrow former network writer-capacity assertion grant

Status: resolved by exact ownership approval main342d5bafb4654563e774f24309d95f119145b36c; implemented c36be52827a399bb5491fe02f5a638d0b3710254. Exact path `host/tests/network/test_host_liveness.py`, only `test_bounded_contenders_cancel_before_reservation_and_replacement`.

The scenario creates20 ordinary typed authority requests behind one blocked writer. It waits for12 rejected tasks and8 ordinary contenders. T09b's required STOP reserve admits at most7 ordinary contenders and keeps one of the total8 for priority STOP, so expected counts become13 rejected and7 contenders. Preserve all current BUSY results, no pre-reservation assignment/sequence mutation, cancellation, stale replacement/old writer close/successor untouched and freshness assertions. No global MAX_WRITERS increase, issued-correlation eviction, delay/deadline change or policy identity change. The actual owned runtime STOP test proves the eighth admission slot remains available for STOP and sequence/active bytes stay immutable; ACK backlog separately preserves7 ordinary+1 STOP within8 total. Root may grant only this exact assertion migration after quiescence; this request grants no current edit permission.

Evidence: initial network run **255 passed/1 failed in45.31s**, `/tmp/T09b-network1.log`; same exact failure in full report above. Dependency impact: final T09b checks wait for main ownership amendment or accepted provider fixture migration, then author performs granted correction. Resolution SHA: 342d5bafb4654563e774f24309d95f119145b36c (scope grant); c36be52827a399bb5491fe02f5a638d0b3710254 (two-count migration).

## Full integration request checkpoint — 2026-10-01

- Done: Implemented actual runtime writer priority/ACK reserve and bounded consumer adapters on accepted M14 ABI. Writer reserves at most8 turns (7 ordinary plus reserved priority), charges4130 encoded bytes+512 metadata per admitted turn, and retains preparation/recursive callback guards so preconstructed policy sequences cannot be overtaken. STOP bypasses only unreserved ordinary operations; active frame/assigned cancellation/current-generation semantics remain. Default fleet4 supports actual configured4/8/16. Per-connection consumer contexts cap25, each8 entries/128KiB including active work; each entry charges2048+payload bytes. Closed immutable canonical values and per-consumer FIFO separate subscribers; mapping A/B/C share one FIFO. Optional STATE/health coalesce latest; sample loss removes only complete unsent same-stream records. Age/loss snapshots, current-generation/retirement guards, original receipt forwarding, idle-context removal and join-on-close are implemented. Queued callback references release with dropped byte charge; active callback charge remains until exact completion.
- Done: Isolated locked environment refreshed via `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` (Python3.12.13;51 resolved/50 checked). Focused final-source command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/network/test_backpressure.py` passed **41 tests in0.59s**, `/tmp/T09b-checkpoint-focused2.log`. Includes real runtime admissions, paused drain and other-peer progress, STOP ordering/ACK budget/correlation retirement, subscriber loss/cancel/churn, real deferred mapping/inline safety, delayed-policy original receipt, retirement callback accounting, typed HEALTH critical control ordering and reset invalidation.
- Done: Full compatibility audit on the initial integration draft completed2611pass/6fail/16warnings (338.05s), precise log/request evidence above. This is NOT final-source/full acceptance: subsequent source correction prunes dropped callback references on retirement, with focused pre-receive/active accounting regressions. Earlier development checks: primitive/provider selection79pass/2fail (one standalone test_geometry import absent from selection; full suite supplies mapping suite path, no product fix; one exact absent-port failure), network255pass/1fail, first real integration focused32pass/5fail from test setup API/pose-time/factory assumptions corrected to actual ports, then37pass; accounting focused38pass/1fail from retaining a second test subscriber, corrected39pass; first added HEALTH test40pass/1fail from wrong import module, corrected final41pass. No fixture failure is waived or claimed as a submitted gate pass.
- Next: Integrator routes REQ3 through existing shared owner and resolves exact REQ4 ownership/fixture grant while author quiescent. After accepted provider/rebase/resume, migrate granted assertion, add final bounded-context/byte/admission invalid-value and cancellation/replacement adapter edge coverage as needed, rerun broad/final exact full host, all12 firmware environments and coordination/ownership/diff. No firmware build has run for this blocked integration checkpoint; no native changes or physical validation. Do not mark review until all required final checks pass.
- Gotchas: Typed mapping and Recorder writes remain inline; cooperative queues do not isolate arbitrary synchronous CPU/disk work. Original callback receipt remains host monotonic receipt evidence, never an acquisition freshness proof. Queued asynchronous optional events cannot promise old synchronous notification order across reset; current reset/config/replacement guards intentionally reject stale work. Absent-port historical characterization must explicitly omit that port. Slot/accounting budgets bound network-retained objects, not external caller stacks or total CPython RSS. Shared fixture files and ungranted prior-network test remain untouched.
- Branch state: `/Users/gbernal/dev/RRV2-T09b`, `task/T09b`; accepted base main070486cc779f5e7caa52c919aefe59790f4c273f, resume322a54c35834c294ac1c08994cc75d55d4aa3014. Implementation commit `fe26887e224d7f74d695fd92e27e834da85ca777` contains six source/test files. This subsequent checkpoint commits only own card/inbox. REQ1/2 resolved by55fa8a2e03225c7c95f98334643c9a59d166300f; REQ3/4 unresolved. Before final checkpoint commit only own card/inbox are intended dirty, no untracked files. All test processes have exited; no listener/background task remains from owned tests. Coordination suite passed30 tests in19.271s; ownership passed8 paths against main; git diff --check passed. validate-plan reports only the expected T09b ROADMAP/card live-status mismatch (local blocked versus ROADMAP in-progress). Full audit total2617 is historical against base070486c, before root’s later accepted T11b M1; it is not a latest-main baseline. Final exact checkpoint SHA is reported after commit. Author explicitly QUIESCENT after final report; no subsequent commands/edits/amendments until root reassignment.

## Integrator exact fixture routing

Checkpoint5b7dcd367fc19e3f6687ea8a53671c54ae1b010b explicitly BLOCKED/QUIESCENT; sourcefe26887/41focused/coord30/ownership8. REQ3 assigned existing contracts T21d M15, exactly four shared test setups with explicit submit_consumer=None and unchanged assertions. REQ4 approved: T09b owns only the two numeric expected-count changes in test_bounded_contenders_cancel_before_reservation_and_replacement (12→13 rejected;8→7 ordinary contenders) within test_host_liveness.py; no other scenario/assertion edits. Historical T07b→T09b same-lane sequencing prevents concurrent edits. Record this approval commit as REQ4 resolution after root rebase. Root may explicitly resume owned completion while disjoint M15 proceeds; shared REQ3/fullhost acceptance still awaits accepted provider SHA. No newcard, sourcefallback or submitted gate failure quota.

### Root independent completion resumption

REQ4 exact two-count migration approved by main342d5ba; record resolution and apply only granted scenario. REQ3 still awaits accepted M15, which owns only four disjoint shared fixture setups. Resume remaining owned integration/edge tests and granted fixture now; do not import unmerged M15 or claim fullhost acceptance before provider lands. Quiesce with coherent checkpoint for final rebase/fullchecks.


## Owned completion checkpoint pending M15 — 2026-10-01

- Done: Read root-rebased card/grant and accepted contract context. REQ4 resolved by main342d5bafb4654563e774f24309d95f119145b36c; changed only12→13 rejected requests and8→7 ordinary contenders in the exact granted test_host_liveness scenario. No other previous-network assertion or scenario changed. Added23 owned integration cases for malformed/oversized/noncanonical/group-mismatched closed values, no hidden callback admission, exact byte accounting and atomic oversized latest rejection, context cap and independent subscribers, retirement/replacement/closed writer/cancelled queue fences, eager task-factory delayed arming, cross-topic FIFO after latest coalescing, and actual mapping A/B/C shared FIFO with original ordinals/receipts and immediate safety observations. No production/shared/provider files changed during this resumption.
- Done: Locked isolated environment refresh succeeded (uv sync --locked --python3.12 --all-groups:51 resolved/50 checked). `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/network/test_backpressure.py host/tests/network/test_host_liveness.py` passed88 tests in20.23s (`/tmp/T09b-owned-edges.log`), before the last two FIFO tests. Exact final owned network selection `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/network` passed **290 tests in48.83s** (`/tmp/T09b-resume-network.log`). No development failures in this resumption. Ownership passed9 paths against main; git diff --check and validate-plan (67 cards/DAG/metadata/ownership) passed. Fullhost and all12 intentionally await accepted M15 rather than repeat known unresolved shared absence fixtures; prior historical failed audit remains documented, not acceptance.
- Next: Root accepts M15, records REQ3 merge SHA, rebases this clean checkpoint and explicitly resumes final exact-source fullhost/all12/coordination/ownership checks. All other requests are resolved. Remaining review is source audit plus final required gates; no new card, provider scope or feature design proposed.
- Gotchas: Context+payload limits are network retained-object accounting; no arbitrary synchronous CPU/disk isolation, typed mapping worker, persistence success or physical result is claimed. Eager tasks still cannot invoke delivery before runtime arms its captured guard. Mapping FIFO across all sensor slots follows actual owner ordinal validation; no stream counter or acquisition metadata is rewritten. Both critical HEALTH control calls remain inline even when optional health snapshots coalesce. Do not widen the two-count test grant.
- Branch state: Existing `/Users/gbernal/dev/RRV2-T09b`, `task/T09b`; base main342d5bafb4654563e774f24309d95f119145b36c, root resumptiona109eff7d062d824eb149023970c2753bd4542ae. Rebased integration source692d1c89577e6c5aee5124680c29c8ac8813872f (byte-identical formerfe26887); latest test implementationc36be52827a399bb5491fe02f5a638d0b3710254. This final handoff commit changes only own card/inbox. REQ3 remains unresolved pending accepted M15; REQ4 grant and implementation recorded above. Intended precommit dirty files only own card/inbox; no untracked files or active test/build/listener processes. Final checkpoint SHA is reported separately. Author explicitly QUIESCENT after final report, no further commands/edits until root reassignment; task is blocked pending provider, not review.

## Integrator REQ3 resolution and final completion resumption

REQ3 resolved by accepted M15 merge5f0368bb758cdc787540411832ef6850cff5e675, root2632tests413.30s/all12/ownership6. REQ4 remains approved342d5ba and implemented c36be52827a399bb5491fe02f5a638d0b3710254. No unresolved requester contract remains. After root rebase, resume final actualsource fullhost/all12/coordination/ownership checks and reviewhandoff; preserve all existing acceptance and intended source.
