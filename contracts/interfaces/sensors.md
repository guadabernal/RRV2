# Acquisition service and bus ownership

Control owns `include/sensors/service.h` and `src/sensors/service.cpp`.
Existing `bind(const Hooks&)`, `begin()`, `serviceTofBringUp()`,
`retryTofIfAbsent()`, `serviceSensorPower()`, `pollImu()`,
`acquire(uint32_t&)`, `collecting()`, `online()`, `present(int)`, `sequence()`
retain current ordering/power behavior. `configuration()` and `primary()` are
mutable synchronous USB-only compatibility adapters, never new consumer APIs.
`lastImu()` is a borrowed legacy reference, not an immutable concurrent snapshot.

T05b/T11b add owner-local `sensors::setDemand(const Demand&)->Result[None]`,
`releaseDemand(uint64_t consumer_id)->void`,
`snapshot(SensorSnapshot& out)->bool`,
`configure(const ConfigSnapshot&,const ResetBarrier&)->Result[None]`,
`requestRecovery(uint8_t sensor_id)->Submit`.
`Demand(consumer_id:U64,kind:DemandKind,expires_us:DeviceUs,min_rate_hz:U16)`;
`DemandKind` = safety|mapping|recording|calibration|viewer. ≤8 consumers,
max expiry bounded by configured TTL, aggregate maximum requested rate bounded
by compiled driver/config. Disconnect removes only that consumer's demand;
idle/stopped does not remove independent mapping/recording/local-safety demand.
Expired entries are removed on owner tick. Drivers and power transitions have
exactly one owner task per bus; callers enqueue bounded safe commands, never
perform I2C or configure a driver concurrently.

`SensorSnapshot(revision:Revision,samples:tuple[Sample,...],health:tuple[SensorHealth,...])`
contains ≤3 ToFs and ≤1 IMU. `Sample(stamp:Stamp,sensor_id:U8,
kind:state|tof|imu,payload:bytes)` owns/copies the original complete STATE/ranging/IMU payload
≤4096 bytes, preserving all configured targets/quality/status; no parsed pointer
outlives the snapshot. `SensorHealth(sensor_id:U8,state:absent|starting|ready|stale|
recovering|failed,last_good_us:DeviceUs|None,failures:U32)` distinguishes capability
from current success. Firmware implementation may copy selected samples into
caller-supplied bounded storage; if insufficient, returns false without partial
publication. Latest value per sensor is coalesced with loss counters. Sampling
IDs increment at acquisition, before telemetry enqueue; acquisition timestamps
cannot be replaced by serialization time.

Configuration/recovery commands run at explicit acquisition boundaries. Consumers
observe either complete old or new Revision, never mixed extrinsics/samples.
Backpressure in networking/recording cannot block the acquisition owner. Buffer
counts and full allocation size must fit validated internal/PSRAM budgets; do not
allocate large snapshots on timer stack. Scheduling changes and independent demand
wait for their cards; T02g only preserves bind/lifecycle adapters and documents
where these owner-local methods will attach.

Stable wire sensor indices map explicitly to physical compiled ToF slots:
0→A, 1→B, 2→C, matching legacy A/B/C wiring; CAM has A/B only. Config manifest
sensor IDs and calibration IDs must match those slot IDs exactly for this adapter;
array order is irrelevant. IMU uses stream `imu` with sensor_id=0 in its separate
kind namespace and matches the single compiled IMU ID. A generalized arbitrary-ID
manifest must supply an explicit reviewed slot map before activation; absence,
duplicate slot, mismatched ID/driver or advertised nonexistent slot is rejected,
never guessed from list position. Mapping/control consume the same binding.

REQ-T02j-1 clarification: STATE samples use sensor_id=0 in the separate `state`
stream namespace and carry the exact legacy STATE payload under the common Stamp.
They describe the coherent control-owned encoder/output acquisition; they are not
an additional physical sensor in SensorSnapshot's three-ToF/one-IMU limit. The
protocol/host routes them to estimation and mapping as specified in gate-adapters.md.
This type clarification does not activate v2 or manufacture acquisition metadata.

REQ-T02j-3 stream identity clarification: Sample stamps use exactly `state`,
`imu`, or `tof:0` / `tof:1` / `tof:2`. A ToF label must match sensor_id and the
fixed 0=A, 1=B, 2=C slot mapping; configuration array order cannot change it.
STATE and IMU use sensor_id=0 in their respective separate stream namespaces.
Thus equal per-sensor acquisition IDs on different ToFs remain distinct under
(robot, boot, stream, acquisition_id). This labels metadata only; it changes no
wire field, clock policy or existing legacy sampling behavior.

### Bounded independent demand projection (REQ-T05b-2)

Host control retains at most eight local consumers per captured robot connection.
Consumer ID, kind and requested minimum rate are owner-local, not wire fields.
They aggregate into one SENSORS boolean/TTL demand. For v2 bit8 must be selected;
unsupported peers receive no typed fallback. Existing SENSORS carries only bool
and U16 TTL: on requires 1..5000ms, off requires 0ms. Set owner_id,
authority_epoch, config_epoch, observed_state_id, active_hash and left/right to
zero. ACK of the actual assigned sequence means admission, not physical sampling
or health. Legacy projection retains existing on/off bytes without a wire TTL
guarantee; disconnect retires its existing aggregate.

The owner-local maximum TTL defaults to 5000ms and policy may only reduce it to
1..5000ms. Do not derive it from unrelated network/motion schema fields. Native
storage admits at most eight independent local entries, one separate remote
aggregate, and existing USB/legacy inputs. STOP, takeover, release or expiry
removes only its own contribution. Explicit USB collection and local safety,
mapping, recording, calibration and viewer demand remain independent.

Typed remote admission requires `fleetCurrentSession` (transport.md) to match
RequestMeta.identity and captures its generation. Every collecting/service tick
retires that remote aggregate when the query becomes unavailable/different;
wire identity equality alone cannot preserve it across reconnect. TTL also
bounds lifetime. No bus work occurs in the query/network callback. Mutation stays
on the acquisition owner loop; independent-task synchronization remains T11b.

Validate minimum rate against the existing compiled/configured acquisition rate;
reject unattainable requests rather than promising them or concurrently
reconfiguring a driver. Actual sampling remains at its configured rate. Any live
independent demand prevents idle; empty aggregate retains the explicit existing
one-second debounce, ToF sleep and 250ms IMU idle policy. No physical rate/power
or thread-safety guarantee follows from fake SDK tests.

### Native detached acquisition snapshot (REQ-T11b-1)

The common stamped `Sample` above remains unchanged. A native acquisition owner
also operates offline, before any authenticated fleet binding or applied calibrated
configuration exists. Its local `SensorSnapshot` is a separate owner value, not a
partially invented wire Sample. The sensor owner defines the concrete native types:

- Caller-provided `uint8_t *storage` and `size_t capacity`, four fixed sample
  metadata slots and four fixed health slots, with bounded counts. At most three
  ToFs and one IMU; STATE remains control-owned, never a fifth slot. Each payload
  is at most4096 bytes;16384 bytes of aggregate caller capacity is sufficient.
- Each `SensorSample` has kind+slot, nonzero U64 local `acquisition_id`, checked U64
  monotonic `acquired_us`, detached payload view into that caller's storage, and
  an optional full `protocol::Stamp`. Health is keyed by kind+slot too, so ToF0
  and IMU0 cannot overwrite one another. Keep complete configured targets,
  quality/status and ranging/IMU payload fields, not only reduced ranges.
- A nonzero U64 owner-applied `configuration_generation` identifies one coherent
  local publication. An optional applied/calibrated `protocol::Revision` is absent
  until genuine validated sensor projection/calibration proof exists.

Local acquisition IDs belong to this running owner/boot and stream. Increment only
on admitted acquisition; configuration and recovery never reset them. Never wrap,
reuse or derive them from wrapping wire sequences. Exhaustion fails closed.
`acquired_us` records checked monotonic driver observation/completion time at
acquisition, not later drain/serialization time, UTC or a claimed exposure instant.
A full optional Stamp requires an actual captured fleet binding; a sample cannot
acquire a newer session identity merely because telemetry was delayed. Missing
boot, session or calibrated revision stays explicitly absent. Control's active
hash, a structurally valid ResetBarrier or USB's requested/reporting settings do
not constitute applied acquisition/calibration proof.

Snapshot publication contains exactly one complete applied generation; retire
old-generation samples at the configuration boundary. Latest-per-stream storage
coalesces with bounded saturating loss counters. Readers get detached metadata and
bytes, with no retained driver pointers, driver lock or mutation shared between
readers. Invalid arguments, insufficient capacity or unavailable coherent
publication return false with **all caller metadata and backing bytes unchanged**.
Validate capacity/coherence before copying any visible output. Synchronization is
bounded publication synchronization only; no driver/I2C/send occurs under it.
These fixed bounds still require a compiled/runtime memory budget. Allocate large
caller backing outside timer stacks;16384 is a capacity bound, not a mandatory
stack allocation.

Driver-applied legacy settings and successful readback advance only the local
configuration generation. `configuration()` becomes a loop-owned completed-result
reporting mirror; workers do not read it as a concurrently mutable input. Typed
`configure(ConfigSnapshot, ResetBarrier)` returns NOT_READY until an actual
validated sensor projection and control-issued stopped authority exist. Consumers
requiring calibrated/configured data must reject missing proof; truthful offline
acquisition alone does not grant mapping/navigation readiness. T11b implements
and tests real owner buffers, clocks, generation boundaries and bus ownership;
provider synthetic tests prove none of the physical acquisition claims.

### Optional bounded USB owner commands (REQ-T11b-2)

`usb::bindSensorCommands(const SensorCommandAdapter&) -> protocol::Result` binds
once for the boot, before polling/worker start. Adapter function pointers are
`submit(const char *verb,const char *args)->protocol::Result` and
`takeReply(SensorCommandReply&)->bool`. `SensorCommandReply` contains a nonzero
U64 `ordinal`, `char text[256]` with a NUL within the array, and `bool success`.
Success text starts `ACK `, failure text starts `ERR `; neither contains CR/LF.
No code retains a borrowed input or reply pointer. Calls are nonblocking,
synchronous and nonreentrant on the main loop; task synchronization and copied
command storage belong to the acquisition owner. Partial/missing callback binding
fails closed; later binding attempts return CONFLICT and cannot restore fallback.

The bound path routes exactly SHARP, ORDER, MODE, INTEG, FREQ, RES, TAG, START,
STOP and IMURST, including invalid arguments, before any legacy driver handling.
Uppercase the verb only; preserve TAG case and original argument bytes. The
accepted complete input line is at most96 bytes. Owner copies borrowed strings
before returning success, reserves reply capacity before acceptance, and validates
commands serially against applied state in FIFO order. Existing clamps, setters,
restart/readback, error/success text and START/STOP/TAG semantics remain owner
obligations. At most four commands plus completed replies are outstanding in total.
Queue full/busy/closed or any failed admission produces no hidden completion,
configuration mutation or success count. Admission never means applied readback.

Both parties start accepted-submission ordinals at1, increment only on exact valid
successful admission, and never reset/wrap/reuse them. Four expected FIFO ordinals
are the USB side's entire correlation storage. Reaching U64_MAX closes further
admission while allowing the already-reserved final completion to drain. No
unbounded identity history or ID allocation is introduced. Each accepted command
has exactly one FIFO completion; unsuccessful application still returns its matching
ordinal with failure text. `takeReply` transfers one complete result and updates
only the loop's completed reporting mirror. Returning false means no completion.

One poll drains at most four replies. Only a matching admitted FIFO head with a
valid terminated reply can retire its slot; success calls the existing ACK/count
path once, errors never increment the count. Unsolicited, duplicate, out-of-order,
malformed reply, invalid Result or reentrant callback permanently faults the bound
adapter; never consume another command's slot, infer success or call direct sensor
drivers as fallback. CFG/BANNER report the last completed loop mirror, and IMU
inspection uses coherent cached diagnostics without bus I/O. Other commands retain
their existing behavior. Unbound USB retains the exact legacy synchronous path.

App selects this binding only from the actual public sensor header's integer
`RRV2_SENSOR_COMMAND_QUEUE_API`: absent/0 is legacy,1 declares implemented
`sensors::submitUsbCommand` / `sensors::takeUsbReply`; malformed/unknown declarations
fail compilation. The provider does not declare1 for an unimplemented owner.
Synthetic-owner tests exercise actual USB/app dispatch independently; T11b must
prove real copied inputs, reserved capacity, applied readback and single bus owner.

### Acquisition-time LED capture and deferred main-loop effects

When bound, `captureFrameLed` captures the tiny cache's last confirmed physical
drive and pending transition at the successful primary A acquisition boundary, consumes that
transition flag, then requests the next blink. The request is a single coalesced
boolean: repeated captures while the loop is stalled cannot grow a queue or claim
unapplied transitions. Main LED commands and physical completion update the cache
under the same tiny synchronization; disabling blink cancels pending intent.
Main polling performs the deferred hardware toggle and failure logging, then
publishes confirmed cache state. No lock covers LEDC/I2C/Serial/network operations,
and worker capture performs none of them. Failed toggles cannot be represented as
successful drive changes. No one-toggle-per-acquisition or physical timing guarantee
is claimed. Capture fields are never recomputed at delayed telemetry serialization.
Unbound mode retains the exact legacy immediate capture-before-blink behavior;
RRV2's hardware-absent LED behavior and frame field meaning remain unchanged.

The additive public
`usb::captureFrameLed(uint8_t &state,uint8_t &transition,uint8_t &commandedDuty)`
overload captures all three fields under that same cache lock. The existing
two-output callback ABI is preserved and delegates while discarding duty. The
worker uses the three-output value for primary A's original commanded-duty field
(offset14); it must not read the main-loop `configuration()` mirror or call a
separate uncorrelated getter. Commanded duty is distinct from applied drive duty:
OFF with DUTY255 still captures state0/commanded255 even though applied duty is0.
Later LED commands never rewrite bytes retained with an earlier acquisition.


Auxiliary B/C acquisitions retain zero state/transition fields and use
`uint8_t usb::commandedLedDuty()` for their original commanded-duty byte at their
own successful acquisition boundary. This accessor reads only the synchronized
cache (default255), with or without a bound command adapter. It neither consumes
transition nor requests/clears deferred blink, changes the reporting mirror, calls
hardware/log/send, nor waits for a driver lock. Only A uses the side-effecting
coherent capture; auxiliary successes while A is not ready or fails must not
consume A's transition or trigger blink. B/C retain their observed duty byte for
later serialization, even if a subsequent command changes duty. This separate
observation is appropriate only for auxiliary duty; do not assemble A's coherent
triple from separate reads. OFF+DUTY255 still observes commanded255, not applied0.


### Native configured projection and one finalizer (T11b M1 / T13a)

`control::readLocalConfig(control::configuration::LocalConfig &out)->Result`
returns a detached bounded projection of the genuine current validated active
configuration; failure leaves out unchanged. The control-owned concrete value
in `control/configuration.h` contains robot identity, full Revision, binary64
wheel geometry/signs/side mapping/track width, slot-ordered ToF geometry,
resolution/binary64 ToF rate and calibrated transforms/range parameters, plus
validated local-grid and obstacle-freshness budgets. Projection preserves a
schema-valid zero/fractional ToF rate exactly; only configure decides whether
that requested rate is representable by the actual drivers. Array order cannot replace
physical slot identity. The projection is not a USB mirror, active hash alone,
structural barrier or test calibration issuer. `sensors::ConfigSnapshot` in
`sensors/snapshot.h` contains that copied `LocalConfig local`; no borrowed JSON,
configuration pointer or caller lifetime crosses into the acquisition task.

`sensors::configure(const ConfigSnapshot &,const protocol::ResetBarrier &)`
reserves one copied request/result. BUSY means the same operation is pending;
identical polls are idempotent and cannot enqueue repeated driver work. Competing
or stale requests cannot replace the admitted operation. The loop validates the
genuine current projection, real held stopped barrier and acquisition generation.
Only the acquisition worker applies copied settings and obtains successful actual
readback from every required physical ToF slot. This proves the documented drive/ToF
geometry and actual ToF resolution/rate subset, not unrelated IMU rate or every
JSON policy field. Reject unrepresentable/fractional
rates, missing slots and partial/mismatched readback rather than claim application.
No parser, authority query, control callback, send or proof lock spans driver work.

The loop revalidates current projection, real stopped barrier and generation
before Ok publishes applied calibrated Revision evidence. Pending STOP, config
replacement, USB/recovery boundaries, cancellation or timeout fence late results;
no failed application can leave a fabricated success. There is no hard preemption
or replacement of a live driver owner. One reserved operation/result and bounded
abandonment bookkeeping suffice; memory cannot grow with polls. Failed/pending
abandonment is reconciled through the original captured barrier's legitimate
loop-owned cleanup, without consuming a successor or leaving a barrier held
indefinitely. No rollback of already-applied physical settings is implied.

Ok proves applied/readback/current-configuration settings while the successful
barrier remains held, **not** grid activation or motion authorization. The grid
owner alone calls existing `control::finishReset` once before its prepared
non-failing commit. Current applied calibration may remain true after legitimate
barrier consumption; continued possession of a consumed token is not required.
Publication still retires on configuration/acquisition-generation invalidation.
Physical calibration, sensor timing and mapping correctness require their actual
owner evidence; fake SDK tests provide none of those claims.

Shared sensor SDK tests default to unavailable loop-side readLocalConfig,
readRevision, validateReset and finishReset collaborators with unchanged outputs.
Literal test-only `RRV2_SENSOR_TEST_EXTERNAL_CONTROL 1` omits just those four
fake definitions, requiring explicit harness definitions at link time. Absent/0
keeps the defaults; malformed declarations fail. This does not select production
behavior or authorize a fallback when proof is unavailable.
