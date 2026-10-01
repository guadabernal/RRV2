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
