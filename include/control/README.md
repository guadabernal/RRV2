# Durable configuration owner

`control::dispatchFeature` consumes the existing authenticated, replay-fenced
`ConfigRequest`. It has no credential store and does not authenticate arbitrary
callers. The protocol caller owns current robot/boot/session admission. The
service binds during the existing `bindFeatureEmitter` setup hook, after motor
initialization. This adds no task, thread, network operation or hardware upload.

The owner accepts one complete **canonical resolved** document at a time, up to
**4,608 bytes**, schema version 1. The wire codec's 65,536-byte maximum is not a
device capacity promise. The 32-entry per-boot ledger never evicts an admitted
transaction ID, including aborted or conflicting IDs. When full, new BEGINs
receive unsupported; retained retries still receive their recorded result only
while the recorded active revision remains current. Exact duplicate BEGINs and
the most recent CHUNK are no-ops. Other overlaps terminate staging. Current
session changes retire incomplete staging, while the protocol rejects stale
requests before dispatch. STOP/reset/disconnect through the motor stop callback
aborts incomplete staging; it does **not** identify why STOP occurred and never
erases a committed configuration. Reconnect cannot revive a stage or lease.

## Validation and memory

The generated `config_schema.inc` is derived from the authoritative shared
schema by `host/rrv2/control/generate_config_schema.py`. A regression compares
its exact generated contents; unknown schema constructs or regex patterns fail
generation instead of weakening validation. Native validation rejects unknown
properties, missing fields, duplicate/unsorted keys, malformed UTF-8, noncanonical
JSON escapes/numbers, oversized nesting/token counts and invalid scalar ranges.
Semantic checks additionally validate inventory, calibration coverage/evidence,
quaternions, ToF roles/models, memory reservations, lease relationships, IPv4
subnets and camera budgets. All declared evidence must be validated; this checks
metadata, **not physical truth**. Synthetic tests are not calibration evidence.
Side-swapped drive layouts currently return unsupported; the native encoder and
arbiter adapter for them is not implemented. Float projection that rounds a gain
past its schema ceiling is also unsupported.

The compiled manifest is independent of the request:

- `manifest_revision`: `rrv2-control-v1`.
- Variant/drivers come from actual board/IMU/camera compile flags.
- Flash and usable PSRAM sizes come from the SDK; internal policy envelope is
  65,536 bytes and PSRAM policy envelope is 1,048,576 bytes on CAM, zero on Plus.
- `pin_map_revision`: `pins-v1-XXXXXXXX`, FNV-1a over four-byte little-endian
  configured motor/encoder/I2C/ToF and active IMU/camera pin words, in the order
  listed in `build_facts.cpp`. Pin overrides therefore change the manifest.
- `flash_layout_revision`: `layout-v1-XXXXXXXX`, the same hash over address/size
  pairs for actual `nvs,otadata,app0,app1,spiffs,coredump` partitions in that order.
  An absent partition uses `0xffffffff` for each word.

`build_facts.cpp` supplies both the runtime `Build` and the retained 996-byte
`rrv2_build_descriptor` symbol. Production linking retains the symbol with
`-u,rrv2_build_descriptor`. The exporter requires its allocated, loadable
`.flash.rodata` section. The pinned linker marks that section writable in ELF
metadata even though the descriptor is a constant in mapped flash.
`scripts/config_build.py` generates image settings and the SHA-256 of the actual
`partitions.bin` before compiling the descriptor. Its dependency causes a changed
partition binary to rebuild the descriptor and relink the app.

The offline [provisioning CLI](../../docs/control/persistent-client-api.md#canonical-configuration-provisioning)
regenerates the exact firmware image with pinned esptool 4.11.0 before export.
Configured flash and compiled PSRAM support do not replace SDK capacity checks.
The descriptor contains public facts only. ELF and image hashes remain external
because embedding either would create a hash cycle.

Storage images, history, parser workspace and readback buffers are fixed static
storage, with no BEGIN allocation or allocator overhead. Static assertions bound
the engine to 16 KiB, the parser to 16 KiB, and their combined service/storage
footprint plus a 4 KiB stack allowance to **48 KiB**. This owner uses no PSRAM.
The compiled policy memory envelope describes dynamic consumer reservations;
this statically linked owner's footprint is separately present in the firmware
RAM/build map, not silently allocated from those future consumer queues.

## Persistence and activation

Installed Arduino ESP32 `default_8MB.csv` and `default_16MB.csv` both provide
`nvs` at `0x9000`, size `0x5000` (20 KiB, five 4 KiB pages). The adapter opens only
its `rrv2_config` namespace. It never erases NVS, provisioning settings or a
partition when initialization fails. Admission uses actual SDK free-entry stats,
not an assumption that all 20 KiB are available. For size `n`, reserve
`ceil(n/32) + 8 + 6 + 126 + 8` entries for the new blob/chunks, selector update,
one whole garbage-collection page and margin. Existing namespace use can still
reject admission; write/commit/readback errors fail closed. Owner tests model six
successive maximum-size replacements with 24 preexisting entries and transient
old/new blob allocation. This is a capacity model, not physical flash endurance
or power-cut certification.

Two exact-byte document slots and one 128-byte versioned, SHA-256-protected
selector retain the current and previous committed slot/hash/revision. Only the
selector authorizes boot activation; an unselected candidate is never adopted.
The owner hashes the **received bytes** through the installed SDK SHA-256 API.
It never hashes a device-side JSON reserialization. Before persistence, the motor
mutex proves both outputs, speed targets and controller modes stopped, retires
leases, and excludes drive entry while the selector is changed. A moving COMMIT
returns busy-moving without issuing STOP. The inactive blob is committed and
read back byte-for-byte before publication; durable selector readback must agree
with the published snapshot before RESULT0. Ambiguous SDK errors are reconciled
by reading the selector. A changed/unknown selector with failed publication
makes the active view unavailable until reboot recovery, keeping motion inhibited.

Boot accepts only the selected verified/supported configuration, or its selected
known-good predecessor. A fallback selector is restored before publication.
Unverifiable selection leaves motors disarmed and exposes no invented revision.
Publication/selection failure stays stopped; retries do not apply a second time.

`activeConfiguration()` borrows the complete immutable active bytes and parsed
control values until the next stopped activation. `readRevision`,
`readPolicyConfig` and acquisition-time `captureState` expose the same revision.
Raw motor STATE is captured under the motor mutex even before activation, with
truthful acquisition ID/time and an all-zero unknown configuration revision. It
provides stopped evidence without claiming calibrated geometry. Existing native
sensor/estimator lifecycle stubs do not fabricate stamps or
claim to have reconfigured physical sensing. Future consumer implementations
must read this owner snapshot at their acquisition boundary.

Once a configuration is published, legacy raw/speed/single-wheel/configure entry
points reject motion and configuration mutation. They cannot bypass the future
Motion authority authority checks. STOP remains available, and reboot/reconnect/ACK never
resume motion. Unconfigured legacy operation retains its existing behavior when
NVS recovery proves no selected configuration exists. Unreadable startup NVS is
fail-closed. This owner declares exactly stamped measurement/configuration bits
0|1 through `RRV2_CONTROL_CONFIG_FEATURES`. The actual app advertises them only
under its explicit protocol opt-in; default mode0 remains legacy.

## Host integration and verification

`host/tests/control/test_config_activation.py` compiles the actual owner sources
under address/undefined sanitizers. The transaction harness injects storage,
validation and publication failures/power cuts. Separate tests compile the actual
NVS adapter, motor and service code with SDK fakes; the host crypto provider
implements the fake SDK SHA call. Firmware builds link the real SDK. Tests cover
canonical/schema/board/calibration rejection, bounded history, exact retries,
all interrupted activation boundaries, fallback, capacity and motor isolation.

The independent host `ConfigTransactions` core retains at most 16 current peers,
one 4,608-byte candidate per peer, and 32 non-evicting transaction ID/hash entries
per current session. The aggregate admission budget is 8 MiB of logical retained
charge: 4 KiB peer/ledger overhead plus twice the canonical byte length and 512
bytes per tree node, at most 1,024 nodes. This bounds owner storage admission;
it does not claim to bound interpreter RSS. Retired replies are admitted only
for retained identities and matching hashes (or a failure reporting the protocol's
zero unknown-proposal hash). They never mutate the replacement transaction.
History exhaustion rejects new transactions; disconnect/replacement retires only
the captured identity and cancels its one owned pending send.

Publication requires a correlated durable-active RESULT and fresh authenticated
stopped STATE with the exact hash/config/calibration revision, received no earlier
than COMMIT submission. Raw STATE is independent of calibrated estimation and
never invents poses. The result may precede local write drain; authoritative
RESULT plus matching STATE wins a later local drain error. The default operation
deadline is ten seconds, configurable from 0.01 to 60 seconds. Send waiting is
bounded, and receipt/status calls expire reply waiting. Explicit same-ID retry
resends COMMIT only; it never replays ambiguous partial chunks. A failed partial
stage can be explicitly aborted and replaced with a fresh transaction ID.

Valid operation NACKs, reply timeouts and temporary publication failures are
operation status, not transport rejection. `status` and `begin` expose typed
outcomes while correctly correlated delivery returns `Ok(None)`. Malformed,
unknown or stale-identity input still returns a typed rejection. Publication is
a synchronous callback; awaiting/throwing/malformed callbacks cannot activate the
owner. `matches` provides only configuration eligibility and grants no motion
or authority.

`MissionControl` now receives typed
STATE/RESULT through the real runtime, binds bounded captured control handles,
and calls the synchronous typed publication callback. Both wire identity and
captured control ownership must remain current across sends; reusing wire IDs in
a replacement session cannot mutate its configuration. Disconnect retires only
the captured owner. A control map/origin reset cancels pending activation proof,
retains transaction/acquisition history, and requires a fresh transaction plus
fresh raw STATE. It neither erases nor changes committed device storage. Once raw
evidence exists, stale or reset evidence cannot fall back to legacy freshness.
The legacy no-argument publication path retains its existing behavior.

The explicit host caller is
`await control.configure(robot_key, session_id, transaction_id, candidate=None)`.
Supply a validated immutable `ConfigSnapshot` to propose a different document;
omitting it selects the current bound document (an active document becomes an
epoch-zero proposal for an explicit new transaction). The caller supplies a
nonzero transaction ID unique within the device boot; repeats of the current
completed operation return its active snapshot without another write. Service
consumers can invoke `ServiceCommand(key, "configure", transaction_id,
{"action": "begin"})`, or `"status"`/`"abort"` for that same ID. Empty legacy
payloads remain unsupported. Status/abort for a different ID return conflict,
so an old UI action cannot abort a replacement operation. These calls require
explicit host negotiation options selecting supported mask3, a currently
negotiated peer and fresh stopped evidence. Default server/firmware modes never
start a transaction automatically. The authenticated persistent API provides configuration admission and status.

Configuration success leaves readiness false and does not start a controller.
Negotiated motion checks require matching active revision and also require current authority and local safety. Actual runtime tests send wire BEGIN/CHUNK/COMMIT,
NACK/RESULT and stamped STATE through negotiation/transport; they prove identical
Session/estimator/mapper publication, connected retry recovery and no calibrated
Estimate invention. A native sanitizer harness links actual app, network, policy,
control, motors and NVS adapter with synthetic SDK operations: the real owner
feature declaration negotiates mask3, zero-revision STATE precedes activation,
and persisted active RESULT/STATE agree afterward. It verifies retry idempotency
and inhibited legacy drive. No physical calibration or robot operation has
occurred.
