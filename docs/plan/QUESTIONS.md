# Restructuring questions and physical validation

The integrator collects questions here without interrupting runnable work. No hardware operation or validation is implied by completed software cards.

## Open questions

None collected yet. Recorded hardware unknowns will be linked after T01a review.

## Execution policy

- User authorized autonomous integration on 2026-09-30, including merging plan/setup. No remote push, main reset, secrets access, or hardware operation.
- Each foundation card gets one task_worker session, serially; no post-foundation worker starts before T02g is done.
- Failed submissions receive one correction attempt; a second failed review blocks the card with evidence.
- Runtime supports three child workers alongside the integrator (four active agent slots total); after the foundation schedule up to three distinct eligible lanes, within the requested maximum of four workers.
- Physical inventory, radio, stopping distance, and thermal outcomes remain pending human evidence.
