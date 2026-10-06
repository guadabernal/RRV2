# Opt-in protocol implementation

`session.create_policy(credentials)` and a default native `SessionPolicy` retain
v1. Negotiation is selected per instance with immutable Python
`negotiation.PolicyOptions(mode, supported, required)` or native `PolicyOptions`.
Modes are `legacy`, `prefer_v2`, and `require_v2`. Legacy requires zero feature
masks. Optional unknown peer bits are ignored; required unknown bits, missing
required dependencies and incompatible versions reject the exchange. Supported
bits describe implementations supplied by the caller, never physical readiness.
Path bit6 remains unavailable because its wire layout is unassigned; dependent
reservation bit7 cannot be selected yet, although its frozen payload codec exists.

`feature_wire` on both sides implements strict motion/authority/reservation,
measurement, ACK and diagnostic payloads over the existing shared typed records.
Configuration uses the configuration transaction codec. Credential fields encode as zero reservations
and only the private existing seal hook fills them. Full layouts and identity are
validated before decoded requests reach owners. Python authentication accepts
literal True only and sanitizes failures. Decoded views/values contain no token.
Neither parser success, a feature mask nor plain ACK establishes a grant or
persistent configuration. Domain owners still enforce active revision, authority,
lease, configuration readiness and safety before execution.

The host defers legacy startup before WELCOME, sends authenticated STOP only after
WELCOME ACK, waits for its matching ACK and fresh stopped evidence, and then
sends the offer. It measures one total budget from selection to final ACK, with
no fallback after an attempted upgrade. During the stopped v1 portion it still
permits legacy telemetry to establish stopped evidence. Once the offer ACK is
received, only the v2 selection is accepted at the next complete frame boundary.
The final confirmation establishes the selected connection identity. It never
replays held legacy CONFIG, sensor or exploration callbacks after upgrading.
The existing `resume_start` action releases runtime deferral only when
`ConnectionServer.negotiated_identity(session)` proves this exact current, live,
confirmed v2 connection. It discards held ACK/sensor/exploration continuations,
leaves readiness false and starts no legacy controller. Later control-owner
readiness is visible; selection preference and diagnostic retention are never
completion evidence. Typed owners separately establish usable configuration and
authority. The publication adapter is specified in [config-transaction.md](config-transaction.md).

The device permits ordinary v1 for an old host in prefer mode. Require mode
allows only WELCOME/STOP before upgrading and closes at its bounded connection
budget. It accepts an offer only after authenticated WELCOME and stopped evidence.
The successful v1 ACK drains before parser selection and the v2 offer; the final
v2 ACK drains before activation. A second validated set_version action marks this
last drain boundary without changing version again. Disconnect, partial switch,
wrong identity, invalid phase or timeout never resumes pending motion.

Host transport owns outgoing sequences; the policy observes actual successful
encodings to allocate subsequent actions/typed requests. Native transport assigns
its own outgoing sequence to every frame. Incoming wraparound follows the v1
half-range rule; duplicates and half-range/stale values do not advance. Native
motion requires a matching observation in the fixed eight-entry STATE cache,
current owner-reported active revision/hash, and device age at most the existing
500ms command-age ceiling. Control applies its stricter configured freshness and
lease limits independently; this transport check cannot grant motion. STOP needs
no observation, lease or active hash. Separate stream acquisition IDs never
advance merely because another stream or a reconnect produced a packet.

## Native memory and lifetime

Opt-in callers provide one static/application-lifetime `NegotiatedState` to
`SessionPolicy.configure(options, storage)`. The state must outlive the wrapper
and may bind only once to one wrapper. Reconfiguration and sharing fail; copying
an opted-in wrapper cannot use or reset the original's state. Close clears
connection identity, negotiation phase, cache and payload bytes while retaining
its explicit options/binding for the next connection. Default policy stays
within96 native bytes and does not allocate. Negotiated state is bounded by12288
native bytes, including its4096-byte payload arena, eight replies/actions,
metadata scratch and observation caches. Keep it off callback stacks.

Native feature codec output views borrow input/scratch until its next use;
encoded frame views borrow policy storage until the next encoding/policy action.
Existing network OwnedDisposition/OwnedReplies make their required copies before
producer reuse, enqueue or any drain barrier. Decode leaves its output unchanged
on failure; encode clears written and validates capacity/fields before writing.
Caller output must not overlap its input record, payload or scratch storage.

## Production selection

Host callers pass `FleetServer(..., protocol_options=PolicyOptions("prefer_v2"))`
or `require_v2`; `None` retains the original default factory and v1 behavior.
Each connection receives its own policy from that server's local factory. No
process-global protocol setting or credential exposure is introduced.

Native application builds select `RRV2_PROTOCOL_MODE`:0 (the default) preserves
the five-argument fleetBegin call;1 chooses prefer_v2;2 requires v2. Other values
are compile errors. Opt-in builds alone allocate static negotiation storage and
use the startup-only configuration callback. Successful configuration advertises
HELLO bit31 and, when CAMERA_OV is compiled, camera bit4; failed configuration
advertises neither and starts no networking. The application combines implemented protocol and control capabilities; unsupported
features must never be advertised.
The public six-argument fleetBegin callback also supports programmatic selection
using caller-owned storage and truthfully chosen owner feature masks.

`host/tests/fixtures/wire/peers.py` provides version-aware synthetic envelopes and
an in-memory writer. The native caller fixture compiles actual app/network/policy
sources with fake SDK and domain owners, checking legacy modes, required-version
failure, partial writes/reads, both drain barriers, timeout, wrong boot, replay and
failed configuration. Fixtures never claim physical readiness.

The native app also consumes the optional control-owned
`RRV2_CONTROL_CONFIG_FEATURES` declaration: absent means zero, present bits are
ORed into supported features in explicit opt-in mode only, and required stays
zero. Current control declares mask `0x10f` (stamped measurements, configuration,
authority, health and sensor demand). This does not establish end-to-end native
ToF/IMU emission: the missing acquisition-stamp provider is documented in STATUS.md.
