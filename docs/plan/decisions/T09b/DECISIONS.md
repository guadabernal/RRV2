# T09b decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-10-01 | T09b-D1 | STOP must be classified from the actual command opcode before writer/ACK admission; reserve capacity within8 pending correlations and preserve already-reserved sequence order/assigned receipt semantics. | Existing runtime supplies no early opcode; request independent signature compatibility plus actual propagation. | transport.md | proposed, REQ-T09b-1 pending.

2026-10-01 | T09b-D2 | Separate inline safety/estimation admission from bounded cooperative consumer delivery using original detached inputs and exact owner-generation fences. Never defer whole legacy STATE/ToF or manufacture historical pose. | Mapping receive_frame mixes safety publication and integration, requiring a mapping-owner split before actual deferral. | transport.md, gate-adapters.md, mapping.md | proposed, REQ-T09b-1/-2 pending.

2026-10-01 | T09b-D3 | Bound queues by payload plus metadata and queued/in-flight work; preserve default4 while making actual caller capacity up to16. Async queueing does not isolate arbitrary synchronous mapper CPU or Recorder disk blocking, and accepted enqueue is not persistence. | Scope remains host transport/cooperative subscriptions; T13b/T15a retain execution/storage obligations. | transport.md, storage.md | proposed, no execution/durability claim.

2026-10-01 | T09b-D4 | The independent bytes-only Mailbox pins one active delivery until exact-handle completion and evaluates coalescing/overflow admission before discarding old records. It reserves control items/bytes and reports original acquisition IDs in a fixed16 loss history. | Prevent partial-frame mutation, active-budget escape, and oversized replacement destroying useful data; no M14 ABI is presumed. | transport.md approved queue classes; runtime adapter pending | implemented2541b673, focused30 pass, integration pending.

2026-10-01 | T09b-D5 | PriorityAdmission owns bounded unreserved turns only; priority can overtake queued ordinary work but never an active operation. A waiting deadline/cancellation consumes no caller sequence; active cancellation remains caller-owned. | Keep local admission independent of peer death and preserve policy reservation order. Gate is deliberately nonreentrant; future integration must preserve current explicit callback barriers. | transport.md | implemented2541b673, focused30 pass, integration pending.

2026-10-01 | T09b-D6 | Mailbox close retains active occupancy until owner completion; public subscription shutdown must join/fence delivery in the adapter. | A cancellation-resistant consumer cannot disappear from resource accounting or mutate after a falsely completed close. Four/eight/sixteen primitive scheduling tests are not actual registry capacity proof. | transport.md, gate-adapters.md | limited primitive evidence only; REQ1/2 pending.


2026-10-01 | T09b-D7 | Actual runtime reserves one of8 writer/ACK positions for STOP, admitted from actual opcode before reservation; ordinary capacity7, total8. Already prepared policy batches precede all later reservations, including STOP, and active immutable writes finish or fail on their captured link. | STOP cannot evict issued correlation or rewrite existing sequence; existing reentrancy/preparation guards remain. | transport.md M14 | implemented fe26887; final gates pending REQ3/4.

2026-10-01 | T09b-D8 | ConsumerQueues uses the accepted canonical tuple/bytes ABI,2048+payload per queued/active entry,8 entries/128KiB per context and25 contexts per connection (at most16). Per-subscriber FIFO uses nonreused subscription IDs; mapping shares one FIFO. Empty contexts disappear; aggregate diagnostics remain bounded by live connection keys. | Separate slow cooperative consumers without hidden payload copies, cross-subscriber coalescing or stale/reset mutation. | transport.md, gate-adapters.md | implemented fe26887; actual focused41 pass.

2026-10-01 | T09b-D9 | Release dropped queued callback references synchronously with mailbox charge on retirement; preserve only the active callback handle/charge through completion, join task before teardown completes. | Reviewer reproduced cancel-before-receive lifetime mismatch; actual runtime tests prove both pre-receive release and active retention. | transport.md M14 lifetime accounting | corrected fe26887; focused41 pass; prior full audit precedes this correction.

2026-10-01 | T09b-D10 | Legacy absent-port characterization must explicitly omit submit_consumer. Real optional health snapshots may coalesce while all critical control evidence stays inline; pending optional callbacks after reset are stale. | Preserve old fixture meaning with independently passing setup migration rather than weaken identity fences or reinstate synchronous production subscription behavior. | REQ-T09b-3/-4 | proposed shared fixture/ownership migration; full audit2611pass/6fail, not review.


2026-10-01 | T09b-D11 | Resolve prior-network contention characterization with exactly7 ordinary plus1 reserved priority slot; migrate only approved expected counts, preserve all cancellation/assignment/replacement checks. | Main342d5ba explicitly granted the exact two assertions; actual runtime STOP/ACK tests already prove the changed policy. | REQ-T09b-4 | implemented c36be52827a399bb5491fe02f5a638d0b3710254; network290 pass.

2026-10-01 | T09b-D12 | Confirm network consumer contexts preserve cross-topic survivor FIFO and one mapping FIFO across A/B/C, while rejecting invalid bounded values before scheduling and retaining true original receipt. | Actual adapter tests cover byte/context limits, eager arming, current-generation retirement/replacement fences and real mapping owner ordinals. | transport.md M14 | network290 pass; production unchanged this resumption, final fullhost/all12 wait REQ3/M15.


2026-10-01 | T09b-D13 | Submit the completed host-only queue/capacity/priority integration with all four exact requests resolved and independently compatible historical fixture setup. | Final unchanged product/test source40030d9 passed2696host/16warnings, all12 dummy-only firmware builds, coordination30 and ownership9. Only task-local ROADMAP status mismatch remains for integrator synchronization. | transport.md/M14, REQ3 M15, REQ4 exact scope | REVIEW; no physical, arbitrary blocking isolation or persistence claim; existing Q015/T13b/T15a limitations retained.
