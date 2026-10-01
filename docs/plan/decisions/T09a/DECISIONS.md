# T09a decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.


## T09a-D1 — bounded queue checkpoint (proposed, implementation not yet accepted)

Use a fixed8192-byte payload arena plus one4130-byte encoded active frame and64 fixed descriptors. Admit at most8192 remaining wire bytes/64 records, with4130 bytes/32 slots unavailable to ordinary telemetry/logs. Coalesce only complete unsent STATE, IMU, and ToF per sensor; rejected replacement leaves prior record intact. Control is FIFO/first at frame boundaries; active bytes and sequence survive EAGAIN/partial sends. Real device policy emits sequence0 templates; assign the next transport sequence at selection. Any explicit nonzero sequence must already match the next sequence and keeps its uptime; never silently rewrite a protocol reservation. Payload correlation/acquisition stamps remain byte-exact. Exhausted control storage fails closed instead of silently losing required replies.

## T09a-D2 — retained local diagnostics over existing LOG (proposed)

RRD1 numeric-only records retain original robot/boot/session/event/time/category/reason/source/detail/code/reset/metrics and optional timestamps inside the body. A loss interval is boot-scoped/session0 and explicitly reports retained event-ID loss plus ingress/eviction totals. The current envelope never supplies historical identity. One pending replay LOG, at most one admission per250ms, cursor advances only after full socket handoff; reconnect restarts retained replay, intentionally permitting identifiable duplicate boot/event IDs. Active partial records remain pinned. At most four noncontrol selections precede a queued diagnostic service opportunity; urgent control always wins. Replay may evict whole unsent telemetry/ordinary LOG to gain admission, counting drops without creating recursive diagnostic events. `delivery_dropped` is a separately named current delivery-side counter, never a rewritten historical metric. This is bounded best-effort operator delivery, not durable host receipt or an unnegotiated HEALTH extension.

## T09a-D3 — strict shared characterization migration requested

REQ-T09a-1 asks the existing contracts owner to migrate only the foundation completion final-position assumption under explicit queue version1. Exact completion bytes, copied producer storage, correlation, control order, contiguous sequence and stale-session rejection remain mandatory. No shared assertion or provider interface changed by this lane. Full regression/build acceptance is pending provider resolution and author completion.


## T09a-D4 — final replay representation and scheduling limits

The final formatter follows shared metric bit semantics: IDs11–13 print unsigned U64; other IDs print signed64. Extreme-value actual replay tests preserve original event identity, optional timestamps, code/reset and all16 metrics within the1024-byte bound. An explicit nonzero outgoing reservation keeps both its sequence and uptime; an incompatible next sequence fails closed. Real device-policy sequence0 templates receive the transport sequence at selection, without touching payload acquisition/correlation fields.

Control precedes all unsent noncontrol records at each frame boundary. STATE then has strict priority over ToF/IMU/ordinary LOG, except a pending diagnostic record receives service after at most four noncontrol selections. This is diagnostic progress/control reservation, not sensor-stream fairness: a sustained slow link can repeatedly serve fresh STATE and replay before ToF. Optional future throughput tuning must preserve frame atomicity, reserved control and visible acquisition gaps; it is not a new prerequisite or a hardware throughput claim.

REQ-T09a-1 is resolved by accepted M11 mergef1858adf1be860215305c5fddcc2db520ec3f9ef. The actual version1 declaration and control completion path now pass the unchanged strict shared provider tests; no assertion was waived.


## T09a-D5 — final source gate and exact remaining fixture requests

Actual target storage is16464 bytes for arena+Queue (64x64-byte descriptors and4130-byte active buffer included), plus1412 replay scratch/cursor/timer bytes. All12 firmware and two opted-in actual builds pass; maximum checked static image RAM151568/327680 bytes (CAM mode2), without claiming hardware heap/radio qualification. Final host gate2257pass/8fail exposes only exact heartbeat final-frame and old queue/backlog fixture assumptions, recorded as REQ2/REQ3. Preserve their authenticated heartbeat/no-control-effects, diagnostic event identity and5s progress-deadline assertions; migrate only the explicit queue-dependent ordering/coalescing/setup assumptions through their owners. No green-review claim until those provider/grant resolutions and full rerun.


## T09a-D6 — exact granted queue/progress migration completed

Under grantb5d858b, diagnostics queue scenario distinguishes strict0/1 behavior while retaining first-drop/high-water/disconnect evidence; latest-only records mean2026 queued bytes/four coalesced losses. Progress scenario pins one actual byte before its unchanged six3s advances and5s deadline edge. This proves progress against immutable pending bytes rather than assuming an unsent ordinary LOG cannot be reclaimed. Only those two test scenarios changed; 94 focused tests pass. Existing shared heartbeat REQ2 still awaits accepted M12 before full verification.


## T09a-D7 — final verified submission

M12 merge475eabe resolves REQ2; REQ1/M11 and REQ3/granted migration are also resolved. On source7d76dca/base97ed554, fullhost2369pass/16warnings, all12 firmware +actual Plusmode1/CAMmode2 and coordination30 pass. Strict authentication, zero heartbeat control effects, exact completion bytes/correlation and5s progress deadline checks remain exercised. Current rebased maximum static image RAM is175376/327680 bytes; fixed queue/replay allocation remains17876 bytes. Host existing LOG receipt exposes original-identity RRD1 text; no new wire capability or current-session HEALTH relabeling. All proposals are submitted for integrator acceptance, with hardware/per-stream fairness limits stated above.
