# T02m decision proposals

Append-only task inbox. Integrator appends accepted decisions to the canonical log with provenance.

No implementation decisions yet.

## T02m-D1 — One bounded network executor and one outgoing sequence stream

Bind the protocol-owned header policy directly in the existing fleet network
owner. Network-owned static storage admits borrowed dispositions before any
producer reuse or socket drain, executes actions in list order, and fences
version changes/resume behind all outstanding bytes. A failed encode, callback,
write, selection, or conflicting pending action batch stops/closes and erases
retained state. Empty default dispositions avoid clearing the owned arena.
Network assigns every admitted outgoing frame's sequence/time before policy
encoding, so policy sends, events, measurements, and legacy ACK/log traffic share
one stream. Encoding observes that assigned sequence for policy correlation.

The fixed RX backing holds the maximum contract envelope, but policy state
selects admission (default 76 bytes), header size, and decoder. TX remains 8192.
Default malformed command identities/opcodes still go through CommandGuard's
STOP and error ACK rather than strict-envelope disconnection. No negotiated
features or advertisements are enabled by the default policy.

## T02m-D2 — Owner callbacks, exact acquisitions, and session-fenced completion

The four-callback fleetBegin symbol remains, forwarding to an optional typed
FeatureHooks overload. Application composition binds control config/authority/
motion, navigation reservations, control revision/config/coherent STATE lookup,
and sensor metadata lookup. Control/navigation receive the same outbound typed
emitter; their default implementations are inert. Deferred completions must keep
the request's robot/boot/session identity; fleetEmitFeature reports a stale drop
if the connection has changed rather than rebinding the event.

Network attaches a stable per-startup random boot identity to local contexts,
independent of selected wire version and retained across TCP reconnects. T06a
still owns diagnostic boot reporting. STATE uses one control-owned snapshot and
validates PWM before narrowing. ToF lookup uses the sequence actually encoded at
raw payload offset 2; IMU uses its explicit sequence argument. Lookup misses are
counted drops for selected v2 and never fabricated metadata. Defaults retain the
original v1 payload/callback path and create no acquisition metadata.

## T02m-D3 — Explicit policy mode governs deferred negotiation deadlines

The existing 2000 ms pre-WELCOME deadline applies unchanged to explicit legacy
mode. A policy disposition's negotiating/active mode delegates its bounded
connect deadline to policy.tick and the validated context budget. Tick remains
reachable while an owned action batch awaits partial writes. An empty tick can
update mode but cannot resume deferred legacy work across the barrier; a terminal
tick closes/erases pending work, while a conflicting new action batch fails
closed. The default tick/mode is unchanged. Actual motor/config/typed-control
callbacks invalidate stopped evidence until the next output snapshot; STOP
establishes stopped state, preventing stale evidence within a coalesced receive.

## T02m-D4 — Actual caller proof and resource bounds

Native tests compile the production network source with fake SDK calls and both
the real default policy and a header-only replacement policy. The replacement
uses only the existing protocol seam, demonstrating that T21b needs no network or
runtime ownership. Existing application characterization now exercises the
optional hooks while retaining its original callback/order assertions and a
typed cast for the original ABI overload. ASan/UBSan, per-function static stack
reports (1536-byte ceiling), fixed owned-object size assertions, and undefined
symbol checks for allocator calls cover software storage behavior. Build RAM
figures and simulated tests do not claim physical stack, timing, radio, thermal,
calibration, or motor validation.
