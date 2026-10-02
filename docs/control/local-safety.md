# Local safety and disconnected operation

This implementation provides software checks and simulator evidence. Physical
stopping distances, sensor mounting, floor classification and cliff response
remain unqualified. Compilation and fake observations are not permission to run
an unattended robot near an edge or around people.

An operator explicitly sends `LOCAL START` over USB after configuration and
fresh sensing/grid readiness. Boot, configuration activation, loop processing,
reconnect and ACK do not start exploration. The actual estimator holds its own
finite acquisition demand before a motion grant; USB need not keep streaming to
supply that demand. A not-ready start returns an error and stays stopped. The
operator may retry after current observations and an encoder anchor arrive.
Ordinary sensor `STOP` retains its established stream semantics: if deliberately
selected, restore the sensor stream with `START` before expecting readiness.
`LOCAL STOP`, `MOT STOP`, authenticated STOP, OTA stop and timer expiry remain
independent stop paths. A successful stop does not automatically restart.

The canonical configuration supplies footprint radius, speed/yaw limits,
acceleration, PWM ceiling, stall interval, freshness bounds, controller watchdog
and disconnected policy. Applied sensor revision/generation, actual boot and
acquisition metadata, current committed revision and odometry epoch must agree.
Each permit ends no later than the checked swept horizon measured from the
actual encoder-pose acquisition time; pose age consumes that horizon. A remote
request with a longer lease is clipped to it. Fresh sensing alone cannot extend
a corridor checked from an older pose. A reset invalidates the previous permit immediately; a fresh STATE alone cannot
make the pre-reset grid usable. Loop-side evidence decoding and geometry happen
outside the motor lock. Permit publication and local commits try that lock once;
contention grants no new output or lease. A bounded release/acquire mailbox retains
a safety veto until the next motor timer/admission/proof entry. Token-specific
local cleanup cannot revoke a replacement remote owner; a separate global veto
cannot be lost behind that cleanup. The existing short independent timer also
continues to expire already issued commands.

Configured remote nonzero commands use the same safety evidence as local
exploration. The continuous swept region tests cell squares, including sparse
obstacles between previous sampling positions. Occupied cells in the initial
footprint veto motion. Unknown cells are vetoes where translation would enter
new space; unknown space already inside the stationary physical footprint is
not asserted free. A straight request need not prove a maximum-yaw turn. Curved
requests use bounded conservative coverage, and may be rejected while forward
travel remains available. A newly narrowed envelope also checks current slewed
wheel rates and requested endpoints; switching the target to straight cannot
hide residual turning. Both wheel targets must be nonnegative. **Reverse and
pivot arrows can therefore be rejected with front-only sensing.** This is not a
promise that every teleop arrow moves the robot.

The controller limits the requested velocity increase; the motor timer also
ramps configured count-rate targets together using one interpolation fraction
and caps PWM. Asymmetric zero-wheel targets remain in that interpolation; an
all-wheel STOP remains immediate. These are commanded limits,
not measured physical acceleration or braking guarantees. Low measured encoder
speed against a sustained command latches a wheel fault; either wheel fault
stops both outputs. Missing floor returns, stale grid/sensors, localization gaps,
changed configuration/generation and a stalled controller prevent renewal.
The software floor check uses calibrated zone directions and a 30 mm plane
residual tolerance. That tolerance is not a validated physical cliff threshold.

A successful explicit stopped `LOCAL START` is also the deliberate wheel-fault
recovery point: it clears the old fault latch under the authority lock before
returning. Failed starts do not clear it, and timer/controller ordering cannot
change a successful restart into an implicit failed grant.

Only an already explicitly started local mode with `local_safe` policy may
continue after ordinary transport retirement. Retirement still revokes remote
grants and aborts session configuration staging. `stop` policy stops local mode;
remote manual/waypoint authority always expires or is revoked. Native reserved
path tracking is currently unsupported and fails closed. Running a real reserved
tracker through host loss remains deferred T16c/T17 integration; a fake grant is
not evidence of reservation safety.

## Physical qualification procedure (not performed)

1. A human checks wiring, encoder sign/count scale, wheel geometry, footprint,
   ToF transforms and independently accessible stop controls. Start with wheels
   raised and a restrained chassis. Confirm each configured motor direction and
   that STOP removes both commanded outputs before placing it on a surface.
2. In a clear, bounded test area with a spotter and physical containment, record
   firmware/configuration hashes, battery, floor, payload, tire condition, speed
   and synchronized independent motion measurements. Test straight and permitted
   curved commands at increasing configured speeds. Trigger operator STOP,
   controller freeze, host loss, stale sensing and each wheel fault separately.
   Measure command-to-stop delay and displacement with repeat trials and worst
   observed values. Include communication and sensor load; do not substitute
   software timer timestamps for chassis motion measurements.
3. Set conservative speed and margin only from those measurements plus an
   explicit uncertainty allowance. Repeat at relevant battery/load/surface
   extremes. A smaller configured margin must not be inferred safe from passing
   unit tests. Retain failed trials and the rationale for the final limits.
4. For cliff qualification, use a tether or hard barrier that physically prevents
   a fall. Check floor returns and transformed heights over each intended material,
   lighting condition, pitch/roll and mounting tolerance. Introduce a bounded
   simulated edge first; then, under human control and containment, vary approach
   direction and speed. Verify the actual stop occurs before the edge with the
   chosen margin. Test absent/invalid and stale returns explicitly. Never mark an
   unknown region free to obtain a successful run.
5. Document the qualified operating envelope and rejected geometries. Require a
   new explicit start after each fault. Repeat qualification after relevant
   configuration, mounting, sensor, motor or firmware changes.

The accepted exact ray traversal is exercised with unchanged checked-in Plus
sensor geometry: real driver bytes flow through the acquisition owner and
estimator into the cold grid, then explicit local start produces motor commands.
The same geometry is used by the fault/race tests. Synthetic driver measurements
remain labelled simulation evidence; no cells are overwritten to make motion
pass. Separate synthetic public-snapshot tests isolate command timing and
residual slew geometry. Resource measurements and final gate evidence are in the
task handoff; physical qualification remains pending.

## Software resource bounds

The safety owner stores its detached sensor bodies, decoded frame, grid and
behavior state in one fixed workspace capped at18,432 bytes by a compile-time
assertion. It uses no allocation on the tested periodic/start paths. The largest
configured grid accepted by this reader is24×24 cells; larger/unavailable copies
fail closed. Acquisition and estimation keep their separately owned storage.

Final ESP32-S3 builds (Plus BNO085/WT901, CAM, no-camera and OTA counterparts)
measure these selected objects identically with `nm -S -C`:

| Object | Bytes |
|---|---:|
| Local safety workspace | 16,856 |
| Motor-owned detached permit | 136 |
| Cached safety policy | 104 |
| Two aligned mailbox flags and captured token | 16 |

These are selected objects, not total firmware RAM. Main firmware linker RAM is
213,220 bytes on Plus/BNO085,210,324 on Plus/WT901,212,932 on CAM and208,308 on
no-camera, out of327,680. Runtime SDK allocations and task stacks require the
separate physical high-water check; linker headroom is not that measurement.
Local safety storage requires no PSRAM.

With `-fstack-usage`, start/service frames are288/304 bytes, inspection592,
continuous corridor304, its segment helper784 and disc helper224. The largest
compiler-accounted cold validated-config path is3,984 bytes including the USB
caller chain and seven256-byte parser frames; the conservative corridor chain
is smaller. Sensor snapshot's1,104-byte frame and grid snapshot copy paths are
called separately, not accumulated with parsing. Prebuilt numeric/SHA/libm/RTOS
frames and real stack high-water are not supplied by these reports. Reported
bounds do not establish physical timing or the qualified operating envelope.
