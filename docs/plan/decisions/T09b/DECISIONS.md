# T09b decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-10-01 | T09b-D1 | STOP must be classified from the actual command opcode before writer/ACK admission; reserve capacity within8 pending correlations and preserve already-reserved sequence order/assigned receipt semantics. | Existing runtime supplies no early opcode; request independent signature compatibility plus actual propagation. | transport.md | proposed, REQ-T09b-1 pending.

2026-10-01 | T09b-D2 | Separate inline safety/estimation admission from bounded cooperative consumer delivery using original detached inputs and exact owner-generation fences. Never defer whole legacy STATE/ToF or manufacture historical pose. | Mapping receive_frame mixes safety publication and integration, requiring a mapping-owner split before actual deferral. | transport.md, gate-adapters.md, mapping.md | proposed, REQ-T09b-1/-2 pending.

2026-10-01 | T09b-D3 | Bound queues by payload plus metadata and queued/in-flight work; preserve default4 while making actual caller capacity up to16. Async queueing does not isolate arbitrary synchronous mapper CPU or Recorder disk blocking, and accepted enqueue is not persistence. | Scope remains host transport/cooperative subscriptions; T13b/T15a retain execution/storage obligations. | transport.md, storage.md | proposed, no execution/durability claim.
