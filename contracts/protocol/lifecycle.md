# Native lifecycle exchange

V2 kind 14 uses feature bit 11, which requires bits 0, 1, 2, and 3. Native
negotiation requires bound lifecycle request, acquisition-admission, and
response-admission hooks. Kind 13 and bit 10 remain reserved for replay.
Default firmware and host mode remain v1. Explicit host v2 modes offer bit 11
only with the runtime lifecycle owner and its loaded service-state journal.
The application owns one immutable static `LifecycleHooks` bundle. Copied
`FeatureHooks` borrow its pointer, so the bundle must outlive every binding.

## Exact payloads

All integers are little-endian. `Id` is 16 bytes. Requests require a nonzero Id.
`Revision` is `config_epoch:u32, calibration_revision:u32, active_hash:bytes[32]`.
Each row starts with its subtype byte. There is no padding or optional suffix.

| Subtype | Fields after subtype | Total bytes |
| --- | --- | ---: |
| TIME_REQ, 0 | credential[32], id:Id | 49 |
| RESET_REQ, 1 | credential[32], id:Id, expected_epoch:u64, Revision | 97 |
| STATUS_REQ, 2 | credential[32], id:Id, lookup:Id | 65 |
| TIME_RESULT, 128 | id:Id, received_us:u64, admitted_us:u64, current_epoch:u64 | 41 |
| RESET_RESULT, 129 | id:Id, code:u8, epoch:u64, began_us:u64, completed_us:u64, Revision | 82 |
| STATUS_RESULT, 130 | id:Id, lookup:Id, code:u8, epoch:u64, current_epoch:u64, phase:u8, began_us:u64, completed_us:u64, Revision | 107 |
| EPOCH_EVENT, 131 | current_epoch:u64, phase:u8, began_us:u64, completed_us:u64, Revision | 66 |

Phase values are pending=0, complete=1, and failed=2. Result codes retain the
existing `protocol::Code` ordinals, with success represented as `None` in Python.

| Code | Meaning |
| ---: | --- |
| 0 | ok |
| 1 | invalid |
| 2 | unsupported |
| 3 | unauthorized |
| 4 | stale |
| 5 | busy |
| 6 | full |
| 7 | not_ready |
| 8 | closed |
| 9 | failed |
| 10 | conflict |
| 11 | timeout |

The current authenticated envelope and fresh wire sequence fence requests.
The credential occupies bytes 1 through 32. Responses carry no credential.
Request IDs correlate operations and replies within the captured source.
They are not authenticators. STATUS_REQ's correlation Id must differ from its
lookup Id. A zero lookup requests current evidence.

STATUS_RESULT's `current_epoch` and `phase` always describe current native state.
With a nonzero lookup, `code`, `epoch`, timestamps, and Revision describe that
exact retained operation, which may belong to an older epoch. An unknown lookup
returns `not_ready` and zero evidence fields. Current-epoch coincidence cannot
prove that an unknown operation completed.

## Acquisition and timing

When bit 11 is selected, STATE, ToF, and IMU append `native_epoch:u64` to the
existing 56-byte measurement prefix, before their unchanged bodies. This prefix
is 64 bytes and live measurements require a nonzero epoch. One exception carries
pre-origin raw control evidence: STATE may have epoch zero only with the exact
unconfigured zero Revision. Python decodes it as `PreOriginState`, which has no
`Stamp` and cannot enter estimation, mapping or live sensing publication. Admission
requires fresh authenticated current status at epoch zero, failed/NOT_READY and
zero Revision in the same source generation, with no prior nonzero origin.
It preserves actual sampled counts, PWM and acquisition/receipt times. A failed
reset after configuration cannot use this path. ToF and IMU remain closed.
Without bit 11 the prefix is still 56 bytes. V1 bytes and keepalive ACKs are unchanged.

ToF and both IMU drivers retain the epoch through their original capture ticket.
Resolution reads the captured context rather than assigning the serialization
epoch. STATE captures counts, acquisition time, revision, and native epoch under
the motor mutex. Acquisition counters do not reset or wrap.

TIME_RESULT records `esp_timer_get_time()` after authenticated dispatch and
immediately before successful bounded queue admission. A held socket does not
change these values. They are device monotonic microseconds, not TCP departure
or physical exposure times. Original acquisition and host receipt times remain
separate. This exchange alone supplies no oscillator-rate or exposure-age bound.

## Reset and delivery

The native owner retains eight operation requests and results per boot. Identical
requests return retained evidence. A changed expected epoch or Revision under
the same Id returns `conflict`. After eviction, a request with an old expected
epoch returns `stale`. One reset can be pending. Pending results use `busy` and
have no completion cutoff.

Accepted reset begins under stopped motor proof, retires capture, and consumes
a distinct native lifecycle epoch. Estimation prepares sensor configuration,
grid, and odometry. Completion follows their actual committed replacement.
Ordinary `control::finishReset` releases a cancellation or failure barrier.
Only estimation's prepared completion path can publish successful evidence.
Local and configuration-driven resets use the same lifecycle. None starts motion
or grants authority. Epoch exhaustion refuses another reset.

Capture retirement rejects pending old observations at selection. Already
selected bytes remain immutable and finish before the completion event, or the
connection closes. New typed output stays closed until completion evidence enters
the control queue. New acquisitions must have the completed epoch and satisfy
`acquired_us > completed_us`. Failed control admission closes the connection.
Reconnect requires admitted status before typed output, including when wire
identities repeat under a new connection generation. STOP remains available.

Completion proves the native reset epoch, begin and completion cutoffs, and
configuration revision. It carries no native odom epoch, native pose, encoder
reset anchor, or host-to-native pose transform. A subsequent STATE has later
counts and acquisition time. Consumers cannot treat those fields as a reset-time
anchor.

## Host composition

The runtime binds one owner to the host runtime identity, transport generation,
and native robot/boot/session identity. Its timing policy explicitly supplies
finite rational rate limits, evidence identity, horizon, timestamp quantization,
capture uncertainty and optional scheduling margin. There is no physical default.
Missing policy leaves timing and Planner freshness NOT_READY while reset/status
remain available. At most four anchors bound the native timestamp using exact
outward integer rounding; this does not qualify physical exposure age.

The canonical Planner provider retains at most 128 actual STATE-produced stamp
objects. IMU or copied stamp values cannot refresh a pose. A later STATE ages an
older retained anchor without changing its source. General timestamp conversion
uses the source clock independently of that pose-provenance ledger.

Reset closes sensing, estimation, mapping and planning admission before STOP.
Current authenticated raw STATE still reaches control for stopped proof. The
runtime prepares replacement estimator/map state, preserves acquisition floors,
and retires the old mapper child within its existing bounded slot inventory.
Publication and prepared barrier release are synchronous after settlement and
source validation. A reset does not restore a grant.

The configured capture directory holds explicit `lifecycle.sqlite` service state;
startup never scans capture runs. Its separate disk budget is
`min(capture_quota_bytes, 2 MiB)`, alongside each capture's existing quota.
SQLite main pages reserve equal rollback capacity plus 64 KiB overhead; main,
rollback, WAL and SHM sizes count toward the journal budget. DELETE journaling,
FULL synchronization and parent-directory fsync precede the write receipt.
The existing sole capture child and its 256-entry/4-MiB queue own all journal IO.
There are at most 16 unresolved and 128 terminal rows, each at most 8 KiB; read
replies cap at 1 MiB. Unresolved rows retain the confirmed canonical configuration
at the native 4608-byte limit; terminal rows drop it.

Exact source/revision/body/operation evidence is durable before reset send.
Timeout or restart preserves the operation ID for an explicit status query;
neither restart nor status retries reset. Configuration recovery for that loaded
unresolved operation requires canonical schema/hash validation, exact current
native lifecycle evidence and a fresh stopped STATE in the same binding and
revision. Recovered configuration evidence is distinct from an activation
transaction. Native exact completion and prepared host publication are both
required; current-epoch coincidence cannot complete an unknown operation.
