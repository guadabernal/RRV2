# T02k decision proposals

Append-only task inbox. Integrator appends accepted decisions to the canonical log with provenance.

## T02k-D1 — Protocol-owned policy, transport-owned bounded executor

Use create_policy with private Credentials and immutable ProtocolContext; keep
header/decode/encode, typed codecs, selected-version changes and transition
choices protocol-owned. The host executor binds actual framing, authentication,
identity/replay checks, ordered write/drain and stop/defer/resume/close effects.
Default dispositions remain legacy, with identical v1 bytes and I/O deadlines.
A negotiating read retains its pending buffer across tick deadlines so T21b can
implement its total budget without a transport patch. Failed actions stop/close
and fixed errors prevent credential-bearing exception text from escaping.

## T02k-D2 — Hold mission effects without changing Session shape

Store deferral and bounded ACK replay state dynamically. Send WELCOME once;
hold controller creation and successful WELCOME/CONFIG effects. Private successful
WELCOME evidence permits STATE observation while ordinary readiness remains
false; fresh stopped PWM evidence is separate from carried mission intent.
Resume replays owner effects once in their original order. The Session dataclass,
default clock sequence and pure prepare/non-failing config commits stay intact.

## T02k-D3 — Authenticated typed routing and captured-session outbound callbacks

Bind protocol FeatureHooks to only control, estimation, mapping, navigation and
allowlisted health consumers. Share the exact Sample, immutable ConfigSnapshot
and detached Estimate; keep owner defaults unsupported/None. Validate callback
results and reply budgets. Outbound typed requests/completions retain a captured
identity/session and recheck after every asynchronous encoding boundary, including
immediately before writing; replacement returns explicit stale loss, never a
retargeted send. Preserve health boot/session identity and source clocks; route
control-category health to its authority owner as well as passive diagnostics.

## T02k-D4 — Preserve characterization intent across the read seam

The existing fake transport characterization patched wire.read_packet and passed
no reader. Policy-selected framing replaces that call. Move only its injection
target to ConnectionServer.read_frame and convert its identical Packet inputs to
Frame; retain every deadline/order/state assertion. New real-reader tests cover
fragmentation, coalescing, bounds, selected headers and pending-read ticks. The
integrator explicitly acknowledged this migration during implementation; no
acceptance assertion or legacy behavior was waived.
