# Firmware performance corrections

This correction follows the reported 1,300 versus 10,000 loop passes/s, 105 versus
250 kB free internal heap, and 344 apparent dropped frames in 26 seconds. Those
reported values are hardware observations supplied by the user, not measurements
reproduced by these tests. No robot was operated or flashed.

## Work per loop

Network diagnostic event ingress is drained every pass. Heap, minimum heap and
RSSI enrichment is sampled once per second, including a fresh sample if the
monotonic clock regresses. Event occurrence/session identity remains captured at
ingress; an event never acquires a future RSSI observation. RSSI age remains
explicit. Existing 20 Hz STATE production and transport/motor deadlines are
unchanged.

The local safety supervisor caches only mounting trigonometry (rotation matrix
and row/column sine/cosine terms), keyed by the exact direction inputs and config
revision. It still decodes every current observation and checks sensor health,
boot, generation, acquisition times, grid identity, freshness, corridor and permit
expiry on each call. It does not cache authority or refresh an old acquisition's
expiry. New configuration/mounting terms invalidate the cache.

Grid snapshot reads now request atomic sensor health/revision/generation only,
without recopying all sensor bodies. Ordinary detached `sensors::snapshot()` still
copies payloads with its unchanged all-or-nothing failure behavior. The additive
`snapshotHealth()` returns no samples and never writes backing bytes; stale health
is evaluated at the current time, including when no new acquisition arrives.

## RAM

The public sample maximum remains 4,096 bytes. Internal acquisition slots and the
two producer/delivery staging buffers use the actual compiled producer bound:
`22 + 32 + 64*9 + 64*targets*10` bytes (1,270 with one target, 1,910 with two).
Compile-time assertions also cover the 45-byte IMU payload and the public bound.
The estimator retains its full supported 3,190-byte-per-ToF format allowance;
its unused 4,096-byte IMU allowance is reduced to the actual 45-byte producer.
The safety trig cache and explicit counters consume a small part of these savings.

The corrected WT901 native build uses **190,580 bytes static RAM**, versus
**210,324 bytes** in the preceding accepted build: **19,744 bytes recovered**.
The full host suite passed3,475 tests (16 warnings), and all12 firmware environments built.
Production variant static RAM is193,484B (Plus BNO085),190,580B (WT901),
193,196B (camera), and188,572B (camera without capture). The historical verification is recorded in [HANDOFF.md](../../HANDOFF.md). These linker
numbers do not prove runtime heap, stack high-water or physical thermal behavior.
The retained mapping, safety, protocol and configuration features still require
more memory than the original monolithic firmware; this does not promise 250 kB.

## Queue policy and counters

Control byte/record reserves, immutable encoded in-flight frames, bounded storage,
STATE priority and reconnect clearing are preserved. Small IMU bursts can queue
together during the existing 25 ms flush interval. When capacity is reached,
older pending IMU records are replaced by the newest sample before unrelated
telemetry eviction. ToF/STATE keep their existing newest-wins replacement policy.
This avoids routine IMU loss caused solely by the 10 ms producer/25 ms flush
cadence while still bounding congestion backlog.

`fleetDeliveryStats()` and the USB profiler expose separate saturating since-boot
counters:

- `coalesced`: deliberately replaced pending records (including STATE/ToF, and
  IMU replacement under pressure).
- `capacity`: rejected non-replay admissions plus pressure eviction of other
  pending records; this is not exclusively a sensor counter.
- `invalid_metadata`: rejected measurements lacking valid authentic v2 metadata.

`fleetDroppedFrames()` and historical diagnostic `delivery_dropped` remain the
legacy aggregate for compatibility. They must not be interpreted as queue-full
sensor-frame losses. Coalescing and invalid metadata no longer emit `queue_drop`
events. Replay's own admission retries remain silent to avoid recursive events.
The actual v2 sensor stamp provider remains unavailable and fail-closed; this
change diagnoses that limitation rather than fabricating boot/session identity.

## Profiler and hardware comparison

The old `tof reads` field was an unused accumulator after sensor reads moved to a
worker. It is replaced by measured main-loop `sensor delivery` time; independent
`estimation` and `safety` time appear alongside network time. These are elapsed
wall times spent inside the named loop services, not CPU utilization or the
acquisition worker's I2C time. Delivery counters are cumulative since boot.

For a physical comparison, keep board/IMU/camera variant, config/protocol mode,
sensor rates, host demands and link conditions identical. Record at least three
10-second intervals after warmup, loop rate/worst pass, named service times,
heap trend, and differences between each cumulative delivery counter. Repeat
with an idle healthy link and controlled host read stalls. Verify STOP/lease
expiry, sensor freshness vetoes and post-reconnect recovery separately. Actual
loop-frequency improvement, heap trend, radio congestion, motion safety and
thermal behavior remain pending human hardware validation.
