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
tracker through host loss remains unfinished navigation/coordinator work; a fake grant is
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
residual slew geometry. Historical software verification is summarized in [HANDOFF.md](../../HANDOFF.md);
physical qualification remains pending.

## Resource measurements

The performance correction reduced total static RAM to 193,484 bytes on Plus/BNO085,
190,580 on WT901, 193,196 on CAM and 188,572 without camera. These are linker totals,
not runtime heap or stack margins. Current timing and physical resource validation
remain pending; see [performance corrections](firmware-performance.md).
