# T06a decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-09-30 | T06a-D1 | Retain 16 detached numeric events plus a separate 16-slot single-producer SDK callback ingress; owner-loop drain assigns IDs, precise retention loss and independent ingress-drop counters. | Bounded memory and enqueue-only callbacks avoid network/control effects in the SDK event task; admission order and occurrence time remain explicit. | Implements local diagnostics contract only; no shared/wire changes. | proposed

2026-09-30 | T06a-D2 | Reuse the network boot ID, atomically capture callback session, preserve last-valid RSSI with sample age, and retain numeric SDK namespace/code plus constant allowlisted symbols. | Offline/replayed records preserve original identity and actionable cause without copying credentials or SDK text. | Implements local diagnostics contract; ESP-IDF 4.4.7 names. | proposed

2026-09-30 | T06a-D3 | Attribute connect/WELCOME/send-stall deadlines and authentication/framing/policy failures independently while retaining every original connection decision and deadline. Keep T06a observation local-only; operator export is already assigned to T09a by main0c6f05e/D100/Q004. | Diagnostic evidence should identify the existing failure path without changing recovery policy or inventing wire delivery. | No shared interface change; T21b retains negotiated serialization. | proposed
