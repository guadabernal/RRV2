# Native live observation provenance

The application binds explicit ToF and IMU delivery callbacks. Each successful
SDK acquisition retains its boot-lifetime uint64 ID and device acquisition time.
A four-byte capture ticket travels with those fields and the payload through the
existing publication slots and IMU rings. Legacy sequence wrap does not affect
identity. BNO component reports must belong to the same ticket as the admitted
rotation vector before the combined observation can receive v2 provenance.

The loop publishes one capture context only when the authenticated v2 connection,
committed configuration, applied sensor calibration, sensor generation, control
reset epoch, and native lifecycle epoch agree. It reads the broker state before gathering those
proofs. Publication compares that exact state, so an old proof or worker Input
mailbox cannot reopen a retired context. Driver reads bracket the SDK exchange
with the ticket. A spanning read has no ticket.

Network transitions, committed configuration publication, admitted reset, sensor
commands, recovery, and driver resets retire capture before exposing their new
state. Retirement performs one word CAS. A failed retirement CAS or exhausted
serial permanently disables typed capture for that boot. Ordinary publication or
resolution lock contention rejects only that operation. Capture retirement never
waits for the broker lock, performs I/O, allocates, or calls another owner.

Resolution compares the exact current tuple under the broker lock. Disconnected,
unconfigured, or retired observations cannot acquire a later session or revision.
The old sequence-based FeatureHooks callback remains an inert compatibility field.
Legacy senders never consult it. V1 retains its payload format and defaults.

Pending network records retain the capture ticket. The network owner discards
retired pending records before admission or frame selection and counts them as
invalid metadata. This includes IMU samples waiting for the 25 ms batch flush.
Frame selection first encodes an unpublished candidate into the inactive buffer.
After encoding and credential sealing succeed, one same-value broker CAS against
the candidate's ticket commits selection. This CAS and retirement share the atomic
state's modification order. Retirement first rejects and erases the candidate;
selection first preserves its original bytes. Only infallible queue bookkeeping
follows the CAS. No callback or encoding remains after that point.
Rejected preparation consumes neither a wire sequence nor a scheduler turn.
The encoder and credential sealer do not reserve sequences. The network owner
advances its sequence only for a committed frame. Retirement never waits for
selection, and selection adds no broker lock or permanent-disable condition.
Control reserve, queue limits, coalescing, and capacity counters remain separate.
The 8192-byte arena uses 16-bit record offsets, so the ticket fits without
increasing the target record or queue object size.

A selected frame is immutable, including after EAGAIN before its first byte.
It finishes with its original stamp before the queue selects a later configuration
RESULT or lifecycle event. Bytes already selected or delivered cannot be revoked.
Selected lifecycle bit 11 adds a captured native epoch to measurements and
requires completion evidence before new typed output. Reconnect requires status,
even with repeated wire identity. See [native lifecycle](../../contracts/protocol/lifecycle.md)
for the exact cutoff and result rules. Public reset still needs the host ingress
barrier and origin publication. This implementation does not establish that host
contract and does not implement outage replay.

`host/tests/control/test_native_capture.py` composes the real application,
network policy and queue, control configuration/reset owner, sensor service,
and both IMU drivers with fake SDKs and sockets. It negotiates through packets,
applies synthetic canonical configuration, and inspects emitted frames.
The BNO fixture drives the production SPI exchange and report parser directly;
its task scheduling and physical sensor behavior remain outside this test.
Existing scheduling tests cover the owner task and driver admission separately.
`host/tests/control/test_native_lifecycle.py` adds actual estimation and checks
authenticated time, reset completion, duplicate and unknown operations, partial
selected bytes, full control queues, reconnect, and both IMUs.
Target stack-usage output is compiler evidence only. Hardware stack high-water,
heap, timing, radio, thermal behavior, and physical calibration remain unqualified.
