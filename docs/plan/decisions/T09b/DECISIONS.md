# T09b decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-10-01 | T09b-D1 | STOP must be classified from the actual command opcode before writer/ACK admission; reserve capacity within8 pending correlations and preserve already-reserved sequence order/assigned receipt semantics. | Existing runtime supplies no early opcode; request independent signature compatibility plus actual propagation. | transport.md | proposed, REQ-T09b-1 pending.

2026-10-01 | T09b-D2 | Separate inline safety/estimation admission from bounded cooperative consumer delivery using original detached inputs and exact owner-generation fences. Never defer whole legacy STATE/ToF or manufacture historical pose. | Mapping receive_frame mixes safety publication and integration, requiring a mapping-owner split before actual deferral. | transport.md, gate-adapters.md, mapping.md | proposed, REQ-T09b-1/-2 pending.

2026-10-01 | T09b-D3 | Bound queues by payload plus metadata and queued/in-flight work; preserve default4 while making actual caller capacity up to16. Async queueing does not isolate arbitrary synchronous mapper CPU or Recorder disk blocking, and accepted enqueue is not persistence. | Scope remains host transport/cooperative subscriptions; T13b/T15a retain execution/storage obligations. | transport.md, storage.md | proposed, no execution/durability claim.

2026-10-01 | T09b-D4 | The independent bytes-only Mailbox pins one active delivery until exact-handle completion and evaluates coalescing/overflow admission before discarding old records. It reserves control items/bytes and reports original acquisition IDs in a fixed16 loss history. | Prevent partial-frame mutation, active-budget escape, and oversized replacement destroying useful data; no M14 ABI is presumed. | transport.md approved queue classes; runtime adapter pending | implemented2541b673, focused30 pass, integration pending.

2026-10-01 | T09b-D5 | PriorityAdmission owns bounded unreserved turns only; priority can overtake queued ordinary work but never an active operation. A waiting deadline/cancellation consumes no caller sequence; active cancellation remains caller-owned. | Keep local admission independent of peer death and preserve policy reservation order. Gate is deliberately nonreentrant; future integration must preserve current explicit callback barriers. | transport.md | implemented2541b673, focused30 pass, integration pending.

2026-10-01 | T09b-D6 | Mailbox close retains active occupancy until owner completion; public subscription shutdown must join/fence delivery in the adapter. | A cancellation-resistant consumer cannot disappear from resource accounting or mutate after a falsely completed close. Four/eight/sixteen primitive scheduling tests are not actual registry capacity proof. | transport.md, gate-adapters.md | limited primitive evidence only; REQ1/2 pending.
