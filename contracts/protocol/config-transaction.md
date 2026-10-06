# Configuration transaction codec and retry contract

The configuration codec implements pure codecs in Python `rrv2.protocol.config_transaction` and
C++ `protocol/config_transaction.h` (`protocol::config_wire`). The existing
`Frame`, `ConfigRequest`, `ConfigResult`, `RequestMeta`, `Identity` and `Revision`
records remain authoritative. Protocol negotiation enables negotiated dispatch; the configuration service supplies
authenticated staging, schema/build/calibration validation, exact-byte SHA-256,
stopped activation, persistent selection, and retry bookkeeping. These codecs
perform none of those effects and do not advertise capabilities.

## Exact layouts and API

All payloads use the already frozen [fleet-v2](fleet-v2.md) kind9 layouts,
little endian without padding. Every subtype starts with `<BQ>` (subtype,
nonzero transaction ID). Request subtypes then reserve32 credential bytes.

| Subtype | Remaining fields | Exact payload size |
|---|---|---:|
| BEGIN0 | total_bytes:u32, schema_version:u32, proposed_hash:32 bytes | 81 |
| CHUNK1 | offset:u32, data:1..4051 bytes | 46..4096 |
| COMMIT2 | proposed_hash:32 bytes | 73 |
| ABORT3 | none | 41 |
| RESULT4 (no credential) | result:u8, config_epoch:u32, calibration_revision:u32, requested_hash:32 bytes, active_hash:32 bytes | 82 |

Result codes remain0 durable-active,1 invalid,2 unsupported,3 unauthorized,
4 busy-moving,5 hash-mismatch,6 persistence-failed,7 conflict,8 aborted.
There are no positive BEGIN/CHUNK receipt acknowledgments. A decoder returning a
request does not report durable success; COMMIT is still a request. Only the
owner's authenticated RESULT0 states that durable selection and current active
snapshot agree. Codec acceptance of that record cannot prove physical persistence.

Python `encode_request(ConfigRequest)->bytes` and native
`encodeRequest(const ConfigRequest&,uint8_t*,size_t,size_t&)->bool` emit payloads
with zeroed reserved credential bytes. The established private
`Credentials.seal` / `CredentialHooks.seal` callbacks fill those bytes through
`credential_field` / `credentialField`; no secret getter or second credential
store is introduced. The existing frame encoder owns envelope serialization.

Python `decode_request(Frame,Identity,authenticate)->ConfigRequest` and native
`decodeRequest(const Frame&,Identity,bool (*authenticate)(const Frame&),ConfigRequest&)->Code`
validate current robot/boot/session, v2/kind9, exact subtype length, authentication,
nonzero transaction ID, schema1, bounded total/offset/data and unused fields.
Authentication uses the existing synchronous callback and must return literal
True in Python. False, truthy objects, awaitables and exceptions reject without
publishing a request; callback error contents are not exposed. Tokens never
appear in typed records or codec errors. Callbacks must themselves be bounded,
nonblocking and free of hardware effects.

`encode_result(ConfigResult)->bytes` / native
`encodeResult(const ConfigResult&,uint8_t*,size_t,size_t&)->bool` and
`decode_result(Frame,Identity)->ConfigResult` / native
`decodeResult(const Frame&,Identity,ConfigResult&)->Code` handle the reply direction.
An absent active configuration requires all-zero hash/epoch/calibration revision.
A nonzero active hash requires nonzero epoch and calibration revision. Durable
success additionally requires requested_hash == active_hash != zero. Failure
reports the current active revision, never the merely received candidate.
RESULT has no token; authenticated session establishment is the caller's duty.

Python raises `ConfigCodecError` with a redacted `.code` of invalid, unsupported,
unauthorized or stale. Native decoders return the corresponding `Code`; output
is unchanged on failure. Native encoders set written=0 and leave output unchanged
on failure. Encode output must not overlap the source record or borrowed CHUNK
input. Native CHUNK data borrows the input frame until reused; copy it into the
owner's admitted storage before deferral. Codecs allocate no native heap or large
staging arrays. Python bytes and shared frozen records own immutable payloads.

Decoded `meta.command_seq` contains the received frame sequence. RESULT
correlates a configuration request through transaction ID and requested hash,
not through reuse of the request sequence as the device's outgoing sequence.
The network writer continues to assign its single per-direction sequence.
Codec decoding deliberately does not enforce replay freshness or transaction
history; Protocol negotiation/The configuration service enforce those policies before effects. Duplicate logical
requests use a fresh transport sequence within the authenticated session.

## Bounds and retries for configuration transactions

- At most one staged transaction exists per robot/current authenticated session.
  BEGIN total is1..65536 bytes, schema1; each CHUNK is1..4051 bytes and its
  offset+size is at most65536. The owner must further enforce the declared total.
  The complete resolved bytes must be valid canonical RRV2-PYJSON-1 JSON whose
  SHA-256 matches both BEGIN and COMMIT. Codecs treat chunk bytes/hash as opaque;
  a shorter, correctly framed chunk is distinguishable from missing bytes only
  through final length/hash validation.
- Before BEGIN admission, reserve the entire declared staging budget, allocator
  overhead, validation workspace, and one transaction-history entry. No claim
  that65536 fits a no-PSRAM device is implied. The configuration service must declare/test concrete
  staging and history capacities against its compiled/runtime memory budget.
  Unavailable capacity rejects BEGIN as unsupported, before partial allocation
  or any change to active configuration. Never silently evict old admitted
  transaction identities and permit them to execute again.
- Keep a bounded, non-evicting per-boot ledger of admitted transaction identities,
  their proposed content identity and terminal outcome. An aborted incomplete
  transaction consumes a tombstone too. Capacity exhaustion fails closed for
  new transactions; retries of retained identities remain distinguishable.
  Bookkeeping stores no credentials or complete old configuration copies.
- Identity is (robot,boot,transaction), additionally bound to the authenticated
  session while staging. Identical BEGIN metadata for an existing staged ID is
  a no-op; it never clears received bytes. Same ID with a different total,
  schema or proposed hash is conflict and terminates staging. A different BEGIN
  cannot replace another staged transaction without explicit termination.
- Accept only the next contiguous CHUNK offset. Repeating the exact most recent
  chunk's offset, length and bytes is a no-op; all other overlaps, reordered
  chunks and differing duplicate bytes terminate staging with conflict. Do not
  append duplicate bytes, reset deadlines or extend any motion authority.
- COMMIT requires complete length and both hashes. A hash mismatch terminates
  staging with hash-mismatch; a missing transaction is invalid. A valid COMMIT
  only hands a complete candidate to the stopped/persistence owner. Moving is
  busy-moving: receipt must never stop or arm a robot implicitly. ABORT discards
  staging, retains its tombstone and reports aborted with unchanged active
  configuration. The requested hash is the known proposal, or zero when none
  is known; staged bytes are never described as active.
- An identical completed retry returns the recorded outcome only for the same
  identity/hash and while its reported active revision is still current. If
  another activation changed the current revision, return conflict with the
  current active hash/epochs; never describe a historical hash as currently
  active. Conflicting retries do not reactivate old content. Persisted candidate
  selection and publication, not request receipt, determine durable-active.

## Disconnect, reset and reboot

Disconnect aborts incomplete staging and leaves an admitted-identity tombstone
for the rest of the boot. A newly authenticated session on the same boot may
retry a completed transaction under the rules above, but may not resume an
incomplete transaction or bypass its tombstone. Resend a fresh transaction ID
for a fresh candidate. Old session requests/replies fail the codec identity
fence even when their credential bytes and proposed hash are otherwise correct.

A control reset between receipt and activation invalidates staged work and
records its termination before another transaction may begin. The owner must
coordinate reset/COMMIT through its activation barrier: delayed work cannot
publish success after the reset fence. A reboot discards volatile staging and
its ledger, generates a different nonzero boot identity, and selects only the
verified committed supported configuration or known-good fallback while
remaining disarmed. It may not manufacture a completion RESULT for a merely
received old transaction. Old-boot frames fail the codec identity fence.
A new-boot active report uses that boot's revision/epoch; reconnect/ACK never
resumes an old motion command. The configuration service tests interrupted storage/activation and
actual retry execution; The configuration codec tests only the representable wire records and
identity fences, not power-loss recovery or physical behavior.

## Compatibility and conformance

The50-byte v1 CONFIG `<B32sbbbbfffB>`, opcode4, its native CommandGuard and old
Python packer remain unchanged. It conveys legacy speed gains/signs, not a
resolved active hash. Kind9 is never sent on a legacy connection; legacy CONFIG
is not reinterpreted as a v2 transaction or admitted after upgrade.

`host/tests/fixtures/wire/config-transactions.json` contains independent struct
layout vectors with synthetic identities and a non-operational token. Complete
chunks reproduce the existing fixed CAM canonical document and its SHA-256.
Native sanitizer-backed decode/re-encode tests cover all subtype/result values,
limits, short/trailing records, unauthorized/incompatible input, current identity
fences, repeated wire values and conflict/failure RESULTs. These are codec
conformance proofs only, not a claim that a retry was executed idempotently.

## Host active snapshot publication adapter

The existing runtime-provided `ControlHandle.activate_config(snapshot=None,
identity=None)` callback preserves the no-argument source-reload path and its
legacy stopped/readiness barrier. The typed path accepts the exact immutable
`ConfigSnapshot` with readiness `active`, nonzero config epoch and this robot ID,
plus the current authenticated, fully negotiated `Identity`. Identity without a
snapshot is invalid. A configured protocol preference, staging value, ACK or
obsolete session cannot authorize publication.

The typed path requires fresh stopped evidence from `protocol_stopped`, both
motor/encoder capabilities, no pending command or held exploration continuation,
and the exact current live registry/policy binding. It deliberately does not
require legacy `Session.ready`: activation can occur while negotiation has left
the session disarmed. Publication itself never sets readiness or starts motion.

The callback runs synchronously without an await. It rejects reentrancy, including
service publication callbacks, with BUSY. Existing `Session.bind_config` first
performs pure estimator/mapper preparations; only after both succeed do their
non-failing pointer-swap commits publish the identical snapshot to all three
owners. Preparation failure returns FAILED without partial mutation; invalid,
obsolete and not-stopped inputs return INVALID, STALE and NOT_READY respectively.
The no-argument path retains its prior preparation exception behavior. Owner
preparation must remain pure and its returned commit must not fail or reenter.
A delayed control completion holds the original callback/identity and therefore
cannot publish to a replacement session, even if a wire session number repeats.

Control/The configuration service owns candidate/result/transaction/hash/epoch correlation, including
matching an authenticated durable RESULT before constructing the active snapshot,
reset fencing, persistence and the later activation/arming decision. This adapter
is an atomic host input publication boundary; it does not prove device durability
or grant authority merely because a snapshot was bound.

## Configuration reachability and raw STATE admission

In explicit native opt-in modes, app composition ORs the optional declaration
`RRV2_CONTROL_CONFIG_FEATURES` from `control/service.h` into supported features.
An absent declaration contributes zero; required features remain zero and default
mode0 remains unchanged. The configuration service may declare exactly stamped-measurement/configuration
bits0|1 only when its actual owner implements both, including truthful raw STATE
with zero revision before activation. The provider adds no production declaration
and tests this seam independently with a synthetic declared owner.

`ControlHandle.read("protocol_identity")` returns the immutable current confirmed
negotiated Identity, or None for legacy, negotiating, replaced, disconnected or
closed sessions. It supplies no mutable policy, session or transport object.

Runtime offers authenticated, decoded typed STATE to the existing asynchronous
`control.receive_feature(sample)` before estimation. It captures the session and
sample identity, checks both current transport binding and confirmed identity
before invoking control, then repeats those checks after its await. An obsolete
completion returns STALE before estimation/mapping or success. The control owner
must also recheck its captured identity after its own awaits before mutating its
own storage; runtime cannot undo mutations made inside a callback.

Only `Ok(None)` admits raw STATE. `Error(UNSUPPORTED)` preserves the old estimator
route; other control errors stop routing and are returned. Malformed callback
results and exceptions produce FAILED without exposing exception text. Following
control admission, estimation and mapping retain their existing semantics, except
an estimator UNSUPPORTED may return the prior raw admission as `Ok(None)`. Other
estimator/map errors remain errors. No calibrated Estimate, geometry, chassis
transform, readiness or global Session freshness is manufactured by this adapter.

The configuration service owns bounded raw stopped-evidence storage, acquisition and host-receipt
freshness, identity/revision checks, candidate/RESULT correlation and retrying
active publication only after the matching post-activation STATE. Zero-revision
raw admission establishes neither an active configuration nor motion authority.
