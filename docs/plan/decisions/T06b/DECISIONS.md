# T06b decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-10-01 | T06b-D1 | Use the approved distinct immutable HostEpoch/HostEvent/HostHealth contract, exact legacy or negotiated identity, host monotonic time and independently increasing connection/measurement epochs. Capture receipt time before awaited callbacks but admit measurements only after valid policy/payload acceptance. | Avoid fabricated boot continuity, stale completion/reset contamination and invalid-frame gap inflation without altering network policy. | REQ-T06b-1 resolved main c61cfa44bbbc30faf0f6de800c99ed9439949797. | proposed

2026-10-01 | T06b-D2 | Bound retained epochs/events/write anchors/correlations with conservative Python storage charges; expose retention and tracking loss, and keep a lifetime outgoing sequence high-water fence for ambiguous ACK correlation. Start one explicit per-transport scheduler probe, not one per robot. | Stalled writers cannot suppress observations; resets preserve live queue gauges and reject old measurement completions. Unknown latency is preferable to a false stale-ACK match. | Local host diagnostics only; no device metrics or wire changes. | proposed

2026-10-01 | T06b-D3 | Provide the approved generic per-instance policy factory and startup-only native configurePolicy callback with existing types and unchanged legacy defaults. | T21b can later configure negotiation without global monkeypatches or overlapping network edits; callback rejection has no radio/socket/OTA startup. | REQ-T21b-1 ownership/acceptance amendment main cd4c4510fe1c2bc7a663580983d3ebdab6899fb6. | proposed
