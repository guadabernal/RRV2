# Fleet protocol v2

The v2 codecs and opt-in runtime negotiation are implemented. Legacy mode remains
the default. Capabilities advertise only supported features; reserved payloads and
interfaces do not imply an available end-to-end consumer. See [current status](../../STATUS.md).

## Envelope and strict codecs

V1 is exactly the existing 26-byte `<2sBBHQIII>` header, kinds 1–7 and payload
≤4096 bytes. Version 2 keeps these offsets but changes byte 2 to 2 and appends
`boot_id:u64` at offset 26 (header 34 bytes). Kinds 1–7 retain names; 8 NEGOTIATE,
9 CONFIG_TRANSACTION, 10 AUTHORITY, 11 HEALTH, 12 RESERVATION, 13 REPLAY, and
14 LIFECYCLE are v2-only.
`robot_id:u64`, `session_id:u32`, and v2 `boot_id:u64` are nonzero. Sequence and
uptime may be zero. Robot identity is the factory chip ID, never IP/name/order.
The device generates a random nonzero boot ID once per boot, a fresh random
nonzero session ID per connection, and avoids immediate reuse. Neither is an
authenticator. Host messages echo the device's session and boot IDs.

Python `rrv2.protocol.contracts.Frame(...).encode()` and
`decode_frame(raw: bytes, *, allow_v2: bool=False) -> Frame` are pure exact-frame
codecs; `Frame` is frozen and owns immutable payload bytes. `ContractError`
contains categories, not packet values. Python integers exclude bool/coercions.
C++ `fleet_contract::{Frame,encode,decode}` in `protocol/contracts.h` use fixed
unsigned field types; callers must range-check wider/signed inputs before
conversion. Decode leaves output unchanged on failure. Encode sets written=0 on
failure and does not write bytes. C++ payload views borrow input storage until
it is reused/freed; asynchronous users must copy within their byte budget.
Payload schemas/authentication are separate from envelope validation. Default
decoders accept v1 only; explicit opt-in is not proof of completed negotiation.

## Safe upgrade, version offer, and capability meanings

No new kind or extended HELLO is sent to a legacy reader. The opt-in state machine is:

1. Device sends **unchanged 84-byte v1 HELLO**. Hardware bits 0–3 keep legacy
   semantics; bit 4 means compiled camera support (not current health). Bit 31
   means this authenticated device implements the upgrade exchange. Legacy
   devices never set it; old hosts ignore it and continue normal v1 WELCOME.
2. New host authenticates HELLO and completes ordinary v1 WELCOME/ACK.
   Protocol negotiation composition defers controller creation, CONFIG, SENSORS and automatic
   exploration resume while upgrade is selected; it sends authenticated STOP
   and waits for its ACK before the offer. No legacy ACK handler may auto-start
   a mission during this state. If bit 31
   is absent, or host policy selects legacy, remain v1. Never probe an old peer
   with an unknown opcode/version. A policy requiring v2 refuses motion and
   closes a legacy session rather than weakening its requirements.
3. With bit 31 and explicit host v2 policy, send v1 COMMAND opcode **6**:
   `<B32sBBHQQ>` (53 bytes): opcode, token, Offer. Offer is `<BBHQQ>` (20 bytes):
   min/max version, reserved=0, supported feature mask, required feature mask.
   This upgrade path requires min=max=2. Generic Offer codecs accept 1–255
   ordered version ranges for inspection, not unsupported negotiation.
4. Device checks token, identity, fresh sequence, welcomed/stopped state and
   feature intersection. Required bits must be contained in supported bits.
   Local and peer required bits must both be in the selected intersection.
   Unknown optional bits are preserved when decoding but never selected;
   unknown required bits or disjoint versions reject with v1 ACK INVALID.
   No switch occurs on rejection. Host closes on rejection/timeout; no
   automatic fallback after an attempted authenticated upgrade.
5. On success, device drains the matching v1 ACK OK, then sends first v2
   NEGOTIATE carrying a 20-byte Offer with min=max=2, supported=selected known
   intersection, required=union of both peers' requirements. Its header supplies
   boot ID. Host verifies selection against its offer, echoes the same Offer
   and boot ID in v2 NEGOTIATE. Device then sends v2 ACK for that sequence.
   No other message is accepted during the switch. Both remain disarmed until
   this ACK, matching active config and fresh authority. Timeout/partial switch
   closes the connection. Byte-stream parsers switch only at these exact frame
   boundaries, not per TCP read. Per-direction sequence counters continue.

Upgrade uses one total `connect_timeout_ms` negotiation budget (example 5000 ms),
measured from upgrade selection through final ACK, independent of short motion
leases and ordinary command ACK timing. STOP, offer, drain and confirmation all
consume this shared bounded budget; no fresh timeout per packet or retry loop.
Several-second network delay may complete inside that budget while motors remain
stopped. Transport timeouts remain independent of motion freshness. An upgraded connection cannot revert to v1; reconnect restarts the
handshake. Capability changes require a new session. Host policy requiring v2
persists across reconnects; authenticated negotiation is not downgrade protection
against an on-path attacker on plaintext TCP.

| Feature bit | Contract enabled (all require v2) |
|---:|---|
| 0 | Boot-aware acquisition stamps and time-domain metadata |
| 1 | Configuration transaction / active hash |
| 2 | Command authority epochs and grants |
| 3 | Typed health and diagnostic events |
| 4 | Camera health/service metadata |
| 5 | Bounded observation replay with acquisition identities |
| 6 | Bounded path segments through local safety |
| 7 | Reservation/partition authority |
| 8 | Independent acquisition demand |
| 9 | Transport-only post-startup keepalive |
| 10 | Native retained observation and gap carrier (kind 13) |
| 11 | Native lifecycle time, reset, and status |

Features describe supported implementations, never readiness, calibration or
permission to move. Features 1–8 require bit 0; 2 requires 1+3; 5 requires 1;
6 requires 1+2; 7 requires 1+2+6; 10 requires 0+1+5; 11 requires 0+1+2+3.
Camera feature requires hardware camera bit;
local motion features require motors+encoders and applicable configured sensing.
Protocol negotiation enforces dependencies before selection. Shared token authenticates fleet
membership only: a holder can impersonate another chip ID. Strong device binding
needs provisioned per-device credentials/authenticated transport in a later
approved contract. Neither a hash nor boot ID supplies that property.

## Reserved payload layouts for subsequent codec owners

These fixed prefixes are frozen requirements. The configuration codec implements the configuration
transaction payload APIs and retry/reset rules in [config-transaction.md](config-transaction.md);
the other payload APIs remain assigned to their subsequent codec owners.
Lengths count bytes after the envelope. Bounded variable suffixes consume the
remaining payload; no implicit padding/extensions. SHA-256 is 32 raw bytes on
wire, 64 lowercase hex in JSON. Tokens appear only in HELLO and authenticated
host command payloads and must be removed before logging.

| Kind | Exact v2 payload |
|---|---|
| HELLO | Not sent after upgrade; v1 HELLO is the only discovery record |
| NEGOTIATE | Offer, 20 bytes as above |
| STATE / TOF / IMU | Measurement prefix `<QQII32s>`: acquisition_id, acquired_us, config_epoch, calibration_revision, active_hash (56 bytes). Selected bit 11 appends native_epoch:u64, making 64 bytes. The exact v1 body follows. |
| ACK | `<IB>` legacy command sequence/result, 5 bytes; config uses dedicated transaction ACK below |
| COMMAND | `<B32sQQIQ32s>`: opcode, token, owner_id, authority_epoch, config_epoch, observed_state_id, active_hash (93 bytes), then opcode-specific body: WELCOME/STOP empty; DRIVE `<bbH>`; DRIVE_SPEED `<hhH>`; SENSORS `<BH>` demand/run and TTL_ms. Legacy CONFIG and opcode6 forbidden after upgrade |
| LOG | UTF-8, ≤1024 bytes, validated/redacted before enqueue; binary error details use HEALTH |
| CONFIG_TRANSACTION | The configuration codec subtypes below |
| AUTHORITY | `<B32sQQIH32s>`: action (0 acquire/1 renew/2 release), token, owner_id, authority_epoch, config_epoch, lease_ms, active_hash; 87 bytes. Owner nonzero; epoch zero only for acquire; result uses HEALTH/control event with correlated command sequence; no grant inferred from plain ACK |
| HEALTH | `<BBHiQQI>` category, reason, flags=0, signed SDK code, event_id, occurred_us, body_bytes; 28-byte prefix plus body validated by `feature_wire` |
| RESERVATION | `<BQQQQI>` action (0 request/1 grant/2 release/3 deny), coordinator_epoch, grant_id, owner_id, expires_device_us, body_bytes; 37-byte prefix plus zone/path identity body (reserved; navigation unavailable) |
| LIFECYCLE | Fixed time, reset, status, and epoch subtypes in [native lifecycle](lifecycle.md) |

Owner IDs are random nonzero u64 granted to one authenticated client/mission;
config epochs are nonzero u32 monotonic per boot; authority epochs are nonzero
u64 monotonic per boot, allocated only by the robot arbiter. Never wrap an epoch;
exhaustion disarms and requires a new boot. Acquisition IDs are nonzero u64 per
sensor stream per boot; no wrap/reuse. Unknown measurement/config hash must not
silently feed configured estimation. V1 has no invented boot ID or hash: metadata
marks legacy uncertainty instead of fabricating authority.

The configuration codec configuration subtypes (kind 9) share `<BQ>`: subtype and nonzero transaction
ID (9 bytes). Host requests then carry token[32]. BEGIN=0 adds `<II32s>` total
bytes (1..65536), schema_version=1, proposed hash; CHUNK=1 adds offset:u32 and
1..4051 exact bytes (9+32+4+data ≤4096); COMMIT=2 adds proposed hash[32]; ABORT=3
has no suffix. Device RESULT=4 has no token and adds `<BII32s32s>` result,
config_epoch, calibration_revision, requested hash, active hash (82 total bytes).
Result codes: 0 durable-active, 1 invalid, 2 unsupported, 3 unauthorized,
4 busy-moving, 5 hash-mismatch, 6 persistence-failed, 7 conflict, 8 aborted.
At most one staged transaction per robot/session; budget 65536 bytes plus
explicit allocator overhead, never assumed to fit no-PSRAM devices. Reject BEGIN
if unavailable. CHUNK offsets must be contiguous; exact duplicate last chunk
is accepted idempotently, overlaps/conflicting bytes abort. Chunks are streamed
in order with no success ACK; only RESULT after COMMIT proves activation. Device
may send a failure RESULT immediately and discard remaining transaction chunks;
host stops on failure. No chunk receipt or BEGIN is reported as durable-active. COMMIT must
match staged length/hash; hash exact transmitted canonical bytes. Transaction
identity is (robot,boot,transaction), bound to the authenticated session; reconnect
aborts incomplete staging. Completed retries return the same result only for
identical hash/identity. ACK durable-active only after stopped activation and
verified persistent selection by the configuration service. Failure reports current active hash
(or 32 zero bytes/epochs zero if none), never falsely reports staged hash active.

## Time, freshness and queues

Header uptime is **serialization uptime** on device-origin packets, and latest
STATE uptime echo on host packets for legacy compatibility. V2 acquisition time
is device monotonic microseconds since boot; receiver host arrival monotonic ns
and wall UTC ns are separate in-process fields. Wall time is display/audit only.
One sample cannot refresh another stream: IMU liveness is not encoder/ToF
freshness. Device validates observed_state_id in a latest-state cache of at most eight entries,
its local sample age and current epoch/hash before motion; host receipt age alone
cannot authorize a delayed command. Local arbiter clamps to configured leases
(maximum remote 350 ms) independently of 5–10 s link-idle policies.

For v1 32-bit sequence/uptime, delta=(new-old) modulo 2^32; 0 is duplicate,
0<delta<2^31 advances, delta≥2^31 is stale/ambiguous. Never infer an interval at
half range or beyond without a new anchor. Counter extension is scoped to boot
and stream; v1 reconnect uptime heuristic remains legacy-only. Device monotonic
u64 values and epochs never wrap within a boot. Acquisition gaps are counted
separately from wire sequence gaps; packet coalescing never renumbers samples.

All queues have explicit message and byte caps from validated config:
STOP/authority/config ACK are reserved control class (failure disarms/closes,
never evicts partially sent bytes); STATE/health snapshots coalesce latest per
robot/topic; ToF/IMU/live camera drop oldest complete unsent sample with loss
counters; log/replay are bounded best-effort and cannot starve control. Once any
frame byte is sent the entire remainder is retained or the connection closes.
Writers are independent per robot. Subscriber callbacks cannot block transport
or own socket writes. Queue limits and loss counters are enforced by the network implementation.

The shared protocol layer clarifies authority's dependency on HEALTH: bit2 requires bits0|1|3
(mask11) because grants are correlated HEALTH/control evidence. Local mask7 is
invalid. An optional peer mask7 selects only mask3; requiring bit2 without HEALTH
fails negotiation. Transitive path/reservation dependencies include this rule.
No frozen payload bytes change and an ordinary ACK never grants authority.


## Transport-only keepalive

V2 feature bit9 (`KEEPALIVE_FEATURE`) is independent of control, configuration,
and acquisition features. Selecting it does not prove readiness or authority.
Native opt-in app modes1/2 declare this implemented protocol feature separately
from the control owner's mask; mode0 and all existing payload layouts are unchanged.
Old optional-feature peers select their existing intersection; requiring bit9 from
an incapable peer fails negotiation. Never probe an unselected feature.

After completed v2 startup, a selected-bit9 COMMAND/WELCOME with header uptime0
and the existing93-byte payload is a keepalive only when all fields except its
32-byte credential are zero. Authentication, exact boot/session/robot identity
and fresh sequence checks still precede admission. Native policy emits only a
matching ACK OK; it does not call control, stop motors, renew/acquire/release a
grant, change readiness/configuration/sensor demand or refresh a STATE/acquisition
anchor. Malformed, unauthenticated, replayed and wrong-identity inputs retain
existing reject/close behavior; they are never silently accepted as keepalive.
An ordinary capability-off WELCOME retains its prior domain behavior.

Legacy HELLO bit5 (`KEEPALIVE_CAPABILITY`) is reserved for an implemented native
legacy consumer. Its post-welcome keepalive uses the existing37-byte WELCOME
payload and uptime0 with left/right/lease zero and the normal token. First WELCOME retains its existing behavior regardless of the bit. The native
network implementation advertises bit5 and admits canonical, authenticated
keepalives after welcome. These refresh transport liveness without renewing motion.

Old hosts cannot originate this capability-aware keepalive. An old-host/new-native
idle connection can still hit the native 10 s peer-silence deadline and reconnect.
Existing actual-source tests retain that boundary; no sustained idle old-host
interoperability or radio reliability is claimed. TCP keepalive and outbound
telemetry do not renew the native application peer deadline.

### SENSORS acquisition projection

The existing COMMAND SENSORS suffix `<BH>` remains bool demand plus U16 TTL_ms;
no field/layout/opcode change. With selected bit8, the acquisition owner admits
on only with TTL1..5000ms and off only with TTL0. All unrelated generic motion
fields (owner_id, authority_epoch, config_epoch, observed_state_id, active_hash)
and left/right are zero. The host projects at most eight owner-local consumers
into this one captured-session aggregate; consumer IDs, kinds and requested rates
are never encoded. Bounds/admission are acquisition-owner semantics, not a claim
that the structural codec enforces the complete demand policy. ACK is admission
only. Local/remote/USB demand lifetimes are independent and generation-fenced. V1 retains its existing aggregate on/off representation,
with no fabricated wire TTL or authority guarantee.

## Native retention and historical reconstruction

Kind 13 version 1 carries one observation or gap. The authenticated delivery
robot/boot must match its original source; the current delivery session is only
in the envelope. All integers below are little-endian. Unknown fields have clear
presence bits and zero wire bytes. Presence bits 0/1/2 mean revision, sensor
generation and native safety epoch. An authoritative unconfigured revision is
STATE-only: both revision numbers and hash are zero. Present native epoch zero
requires that exact unconfigured STATE. It is distinct from absent provenance.

| Observation offset | Field |
| ---: | --- |
| 0, 1 | version u8 = 1, subtype u8 = 1 |
| 2, 4, 5, 6 | presence u16, kind u8 (STATE 2 / ToF 3 / IMU 7), sensor u8, body length u16 |
| 8, 16, 24, 32 | robot, boot, acquisition ID, original acquisition microseconds (u64 each) |
| 40, 48 | sensor generation, native safety epoch (u64 each) |
| 56, 60, 64 | config epoch u32, calibration revision u32, active hash[32] |
| 96 | original measurement body |

Generic ToF body maximum is 3191 bytes including sensor index (raw decoder body
3190), so the largest valid carrier payload is 3287. The compiled three-sensor
rig emits 1911-byte ToF bodies. The queue's independent payload ceiling is 4028.
STATE retains its complete 20-byte body, with motor fields from one capture and
auxiliary diagnostics sampled at the network's 50 ms cadence. The same acquisition
ID has identical live/retained bytes. IMU bodies are 45 bytes.

Gap subtype 2 is exactly 128 bytes. Offsets 0–5 have the same meanings; byte 6 is
reason (1 capacity, 2 contention, 3 retired context, 4 eviction, 5 coverage loss),
and byte 7 is reserved zero. Robot/boot are at 8/16, generation/native epoch at
24/32, and revision/hash at 40/44/48. Optional first/last acquisition IDs occupy
80/88; first/last acquisition times occupy 96/104; known count is at 112 and a
boot-scoped nonreused serial at 120. Additional flag bits 3/4/5 mean conservative
coverage, ID bounds and time bounds. Unknown flags/reserved bytes reject.
Exact gaps require contiguous proved missing IDs and matching counts. Conservative
bounds describe coverage, not every intervening sample. Shared STATE counter jumps
alone do not prove loss. Saturated counts are lower bounds and never wrap.

`observation_buffer_bytes` owns one allocation: zero or less than 6848 allocates
nothing. For enabled budget B, logical bytes A = floor8(B − 64), request A + 4,
and align the interior to eight bytes. With the pinned ESP32-S3 ordinary
MALLOC_CAP_8BIT light-poisoning allocator, the complete charge is query + 16,
bounded by A + 32 and B. Other allocator configurations fail the compile guard.
The logical arena includes a 64-byte header, eight 112-byte contexts, five
144-byte completion mailboxes and thirteen 144-byte gap slots (3552 fixed bytes).
Each record costs align8(40 + body), including wrap padding in occupancy.
The controller is separately bounded by 176 static bytes. Five monotonic
saturating producer loss counters and publisher acknowledgments survive arena
replacement; no payload is kept outside the arena.

The application observes the retention fence before reading source facts and
passes that proof to publication. Reusing a context requires the same token.
Replacing a context retires only the observed token and publishes only its exact
successor. A changed proof refuses publication until a later application pass
collects new source facts.

A producer attempts the owner guard once. A pinned completion uses its bounded
mailbox on contention; unpinned loss retains exact boot/stream ID/time when
available, otherwise conservative counts. Each owner turn drains five mailboxes,
evicts at most eight records. Each application pass offers at most eight candidates
and 4062 wire bytes, including the final rejected candidate. Candidate size is
checked before copying. Rejection, no candidate or insufficient allowance ends
the batch. The existing three payload-copy stages total at most 12186 bytes per
pass; the existing reply buffers are cleared at most sixteen times. Only token
retirement runs under the motor mutex. Replacement waits for pins, frees the old
allocation, then attempts the new one. Failure does not revoke committed config
or local safety. Retention continues without an authenticated connection.

Copied admission advances the connection cursor and retains the source. Failed
admission leaves it unchanged; a new connection retries from retained history.
Replay cannot evict fresh/control frames. Fresh/control may evict complete pending
replay after successful admission. Selected bytes remain immutable through EAGAIN
before the first write. Queue eviction counts delivery loss, separately from
source eviction gaps.

Record scan progress and last-delivered gap serial are independent. When both
are available, accepted offers alternate; failed copying advances neither.
Acquisition order is preserved among retained records. Conservative gap updates
are cumulative coverage snapshots, so counts from successive serials must not
be added as distinct losses.

Host physical identity is robot/boot/stream/acquisition ID. Arrival session,
host generation and arrival time are separate delivery evidence. Native replay
has no original host receipt, serialization time, pose, frame or host odom epoch.
Compatible enrichment fills absent facts and preserves the original known receipt
and primary projection. Known differing source facts conflict. Named projections
include algorithm, explicit origin, calibration, frame and parameters; alternatives
remain separate, and disagreement within one name is retained conflict evidence.

Capture schema version 3 preserves format-1 observation hash semantics; format 2
adds optional native context and named projections. Compatible digest aliases keep
old membership evidence interpretable. Import receipts retain exact original
source/key/digest retry semantics. Enrichment changes the existing ordinal and
emits an evidence-changed notice even when no row is inserted, invalidating
selected-source projections without expanding their explicit watermarks.

Historical reconstruction runs in a bounded mapper child from original STATE/IMU,
proved calibration and an explicit saved origin/checkpoint. It checks encoder
rollover, native epoch, calibration, time intervals and actual gap evidence before
interpolation. Pending ToF is bounded by 128 records and 256 KiB; gap evidence is
bounded by 128 records, with overflow conservatively marking coverage unknown.
Same-source cumulative gaps compact only by complete scope dominance. A preliminary
durable observation pass can discharge a bounded gap only after validating every
physical ID in its interval. Conflicting or corrupt bytes, unknown bounds and
shared-counter jumps cannot prove coverage. Each advance reads at most 32 rows;
no loop enumerates an arbitrary u64 interval. Original gap events remain durable.
Checkpoint plus tail preserves anchors, floors, pose, calibration and pending
interpolation. Missing pose remains unprojected. Retained bytes never update live
estimation, stopped proof, latest publication or authority. Shared maps require
explicit capture selection and authenticated durable membership. Software tests
and compiler bounds do not replace physical qualification.
