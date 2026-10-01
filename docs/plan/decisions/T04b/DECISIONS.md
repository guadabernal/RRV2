# T04b decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-10-01 | T04b-D1 | Request an additive active-snapshot argument on the existing runtime activation callback; keep the native full configuration owner-local and use existing typed request/revision interfaces. | Epoch-zero source validation is not durable device activation; runtime must atomically publish the correlated active snapshot to its existing domain owners. | REQ-T04b-1; contracts/protocol/config-transaction.md and host runtime callback | proposed, blocked pending contracts merge.

2026-10-01 | T04b-D2 | Size admission against the installed 20 KiB NVS partition and declared internal workspace; do not assume the 65,536-byte wire maximum fits. Use a fixed non-evicting per-boot ledger with fail-closed admission. | Both default_8MB.csv and default_16MB.csv allocate only 0x5000 NVS bytes; the installed nvs_set_blob API documents a partition-dependent limit and possible space exhaustion. Concrete capacities remain implementation work, not a tested claim. | configuration transaction budgets | proposed.
