# T21b decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-10-01 | T21b-D1 | Preserve default legacy SessionPolicy and select negotiation with immutable per-instance PolicyOptions; generic production hooks land under T06b first. | Global option mutation or test monkeypatching cannot provide isolated production policy selection. Shipped native opt-in initially advertises no owner feature support. | REQ-T21b-1/2, negotiation.py/policy_options.h | proposed.

2026-10-01 | T21b-D2 | Native opt-in borrows explicit fixed caller-owned NegotiatedState; SessionPolicy remains <=96 bytes and allocates no heap. | Existing static/stack budgets remain meaningful. State is bound once, cannot be shared or reconfigured, outlives the policy, and clears connection/cache state on close. Copied opted-in wrappers fail closed rather than sharing state. | session.h/device_policy.h | proposed.

2026-10-01 | T21b-D3 | Keep host legacy startup deferred after successful upgrade, and preserve final native ACK drain inside the total negotiation budget. | A successful exchange cannot replay held legacy CONFIG/sensor/exploration effects or grant motion authority; typed feature owners still prove current configuration, grant and safety. The native final set_version confirmation acts as an existing drain barrier before active/resume. | negotiation policy/actions | proposed.

2026-10-01 | T21b-D4 | Resolve REQ-T20a-2 with only three additive shared camera SDK interfaces. | send_wait_timeout, CAMERA_GRAB_WHEN_EMPTY=0 and an assert-false unused httpd_resp_set_status stub compile current T19b independently without changing any startup/route/sleep/default-buffer assertion. T20a retains delivery behavior ownership. | exact shared test_firmware_lifecycle_seams.py; scope authorization2b5126ffdfa6edbd8f65224fff646907e0053bbc | proposed.

2026-10-01 | T21b-D5 (supersedes host deferral portion of D3) | After successful v2 confirmation, release runtime deferral through existing resume_start only with exact current negotiated identity; discard held legacy effects and remain unready. | Permanent deferral would hide later legitimate owner readiness. Diagnostics capacity and configured preference cannot serve as completion evidence. Native final drain rule in D3 remains unchanged. | negotiation.py, transport/server.py exact query, runtime/server.py | proposed.

2026-10-01 | T21b-D6 | Extend runtime active snapshot publication while preserving no-argument behavior; typed publication uses fresh protocol_stopped and exact current identity, never legacy ready as a prerequisite. | Device activation must be publishable while the host intentionally remains disarmed. Pure two-owner preparation followed by non-failing swaps preserves atomic identity; reentrancy and obsolete callbacks fail closed. Control retains durable result/transaction/reset/arming ownership. | REQ-T04b-1; config-transaction.md/runtime adapter | proposed.

2026-10-01 | T21b-D7 | Recognize only the approved T21b/contracts/exact transport/server.py ownership exception after an explicit completed T06b prerequisite. | Generic lane and shim rejection stays intact; synthetic negative cards verify the exception cannot authorize another card, lane, path, directory or an incomplete/missing provider. | REQ-T21b-4, test_phase0_boundaries.py; scope c6d7c5110585d3074176fe0d1e2f0375f7b99398 | proposed.
