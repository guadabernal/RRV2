# T02l decision proposals

Append-only task inbox. Integrator appends accepted decisions to the canonical log with provenance.

## T02l-D1 — Proposed serial ownership/policy prerequisite

Pending REQ-T02l-1: split bounded native deep-copy storage and policy from the real network/application executor. The former can be validated without altering live firmware; the latter then proves actual caller reachability and compatibility. Preserve every cumulative T02l criterion before T02g. This is a sizing proposal only, not authorization or implemented behavior.

## T02l-D2 — Resolved split and explicit policy configuration projection

REQ-T02l-1 was approved on main `fcc6dcfd4e72455376f0dcabb353a46174bdfe3c`.
This supersedes the pending state of D1: T02l implements the native header-only
policy/ownership prerequisite; T02m proves actual caller binding and ordered drain
behavior. PolicyConfig is a bounded protocol projection of robot/revision/readiness/
connect budget, not a second full configuration model. Active requires nonzero
config epoch, calibration revision and hash; absent stays absent. Contexts use the
owner-provided budget or an explicitly labelled5000 ms fallback without changing
legacy deadlines. Local stable boot identity and wire-version selection are
independent. Exact interface documentation is updated under the approved grant.

## T02l-D3 — Deep ownership uses fixed aligned metadata and an independent byte arena

OwnedDisposition/OwnedReplies enforce eight items and4096 full encoded bytes,
validate all items before mutation, then copy only active records and rebase every
view. Native metadata arrays are aligned Id/Metric slots; their memory overhead is
separate from the encoded budget. Objects cannot copy/move and reject any source
record/backing alias into themselves atomically. Callers keep them in static/owner
storage; two-pass admission avoids a second large stack container. Payload arenas
are erased on replacement, clear and destruction with volatile writes. Tests trap
allocation and poison/reuse all producer view types, including maximum metadata
arrays. Sanitizers and compiler stack reports verify the software bounds.

## T02l-D4 — Preserve legacy rejected-command framing and isolate credentials

The v1 receive wrapper intentionally retains zero/wrong robot/session IDs and
unknown opcodes in accepted command-sized frames for CommandGuard's existing
STOP+UNAUTHORIZED ACK path. Strict fleet_contract::decode would reject those
before that path, changing behavior; no such runtime change is authorized.
Identity/token/replay checks and owner transition ordering remain T02m caller
obligations. Selected version stays1, capacity76, and typed dispatch/version changes
remain unsupported. Private credential callbacks use protocol-owned reserved
layouts; encode rejects altered envelope/non-token bytes before writing. No secret
bytes enter context/events or remain in policy state. Real network reachability
and partial-write execution are explicitly not claimed by this prerequisite.
