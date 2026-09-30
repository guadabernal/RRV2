# Configuration v1 contract

T03a defines a dormant contract. `rrv2.config.schema` validates detached JSON
values and computes hashes; no runtime imports it. The legacy `Profile`, flat
fleet loader, firmware defaults and mapper defaults retain their behavior.
T03b implements resolution/migration; T04a/T04b implement exchange/persistence
and activation. These rules are requirements for those consumers, not claims
that they already run.

## Documents and identity

The four entry schemas in `contracts/config/` use JSON Schema Draft 2020-12
with closed objects at every depth and a shared local `common.schema.json`.
All documents require exact `schema_version: 1` and their exact `kind`.
Unknown fields or versions fail; there is no guessing, partial acceptance,
implicit migration or fallback to a different robot's geometry.

| Kind | Required content | Authority |
|---|---|---|
| hardware | ID/revision, evidence, compiled manifest, complete policy defaults | Reviewed build artifact; immutable physical/driver constraints |
| robot | ID/revision, exact hardware ID/revision, identity, complete calibration, explicit policy overrides | One provisioned physical robot |
| experiment | ID/revision, exact hardware and robot ID/revision, policy overrides | One experiment applied to that robot |
| resolved | Identity, all three source ID/revision pairs, hardware evidence/compiled manifest, complete calibration and policy | Detached result of resolving the named inputs |

`id` is a versioned document identifier, not a device address. `identity.robot_key`
is the lowercase nonzero unsigned chip/wire identity formatted exactly as the
legacy codec does: `format(value, "012x")`, 12–16 hex digits (minimum width 12;
no unnecessary leading zeroes above that width). `identity.name` is the nonempty
human display name retained from `Profile.name`. Neither filenames nor names
bind a robot. T03b must reject duplicate identities after normalization; T21a
negotiation must compare authenticated logical identity and compiled manifest
before considering configuration. A key alone is not authentication, and shared
fleet credentials cannot prove unique per-device identity. Stronger binding
requires separately provisioned credentials; none are contained here.

IDs/references are ASCII and bounded to 64 characters; revisions are positive
integers through 2,147,483,647. Reusing a source ID/revision for changed content
is forbidden. The resolver must retain the named input documents alongside the
resolved bytes/hash for audit. A resolved document alone cannot prove that the
source documents were correctly applied; `validate_document` explicitly does
not check provenance against unavailable source content.

## Resolution and override algebra

Resolve exactly **hardware defaults → robot overrides → experiment overrides**.
Validate each input first, require exact reference equality (no latest-version
lookup), and verify robot calibration matches the hardware sensor inventory.
Start from a detached copy of hardware defaults, apply robot overrides then
experiment overrides, and validate the entire result including cross-field
constraints. An absent experiment is represented by an explicit, versioned
empty-overrides experiment document. No implicit source/revision is invented.

Only `overrides` participates in the merge. Its top-level keys are the known
policy sections. For ordinary policy objects, recursively replace the supplied
leaf keys and preserve omitted keys. An empty override object is a no-op. A
supplied `evidence` object is complete. **`radio` is an atomic replacement**:
when present, it must contain a complete radio policy; nothing inherits inside
it. Thus replacing static/pinned radio policy with a DHCP/scanning policy that
omits `static_ipv4`/`bssid` clears both. These keys cannot be patched in isolation.

Arrays are ordered, complete replacement values, never concatenated, deduplicated,
merged by index/ID, or interpreted as patch operations. V1 authorizes no array
inside an operating-policy override: sensor inventories, transforms, and
calibration arrays can only change through a complete hardware/robot revision.
An empty required array cannot delete required elements. Null, delete markers,
JSON Pointer patch keys, arbitrary extension keys, and arbitrary pin overrides
are rejected. A later schema adding an overridable array must retain whole-array
replacement semantics. T03b must test this algebra against the fixed resolved
fixtures; T03a supplies fixtures, not a production resolver.

The resolved identity/calibration comes wholly from the selected robot;
compiled manifest and hardware evidence come wholly from hardware. Construct
`sources` from actual input identities/revisions. There are no hidden defaults
in the resolved schema. All sensor roles and transforms must be explicit for
each robot, even if nominal hardware is shared.

## Compiled constraints, calibration, and coordinates

`compiled.variant` names a build variant, not an inventory robot number. The
v1 production variants are `rrv2` (BNO085), `rrv2_wt901`, `rrv2_cam` (OV3660)
and `rrv2_cam_nocam`. OTA counterparts share their production variant manifest.
Plus variants expose three ToFs and one IMU; CAM variants expose two ToFs and
no IMU, with a camera only when compiled in. Sensor IDs are unique and stable
within the manifest. Pin-map and flash-layout revision IDs identify compiled
artifacts: they do not carry editable GPIO assignments. Available drivers,
flash/PSRAM capacity, and internal/PSRAM application envelopes are declared by
the trusted build. A JSON file cannot grant a missing capability or alter a
partition table. Consumers must compare declarations to the actual build.

Calibration has an overall revision and evidence, per-sensor revisions and
evidence, drive geometry/signs, a conservative circular footprint (radius and
height), and explicit sensor-role references. Any changed geometry, sign,
role, transform, ToF zone model or footprint increments overall calibration
revision; changed sensor data also increments that sensor's revision. Mapping
and control consume the same resolved hash and overall calibration revision,
not independently reconstructed defaults. An omitted left/center/right role is
absent; supplied roles must reference a calibrated ToF ID. No numeric index or
robot-1 mounting fallback is allowed.

Lengths are metres, speed m/s, acceleration m/s², angles radians, angular rate
rad/s, frequency Hz, durations integral milliseconds unless suffixed `_s`,
capacity bytes, temperature °C, transmit power dBm, and PWM percentage points.
Encoder counts are counts per full wheel revolution. Positive chassis wheel
speed is forward; each encoder/motor sign is exactly +1/-1. `swap_sides`
permutes raw hardware channels into chassis left/right before applying signs.
`imu_yaw_sign` corrects the reported yaw's sense, independently from its mounting.

Frames are right-handed: base x forward, y left, z up, positive yaw left.
`base_from_sensor.translation_m` is the sensor origin expressed in base;
`rotation_xyzw` is the unit quaternion rotating sensor vectors into base:
`p_base = R(q) p_sensor + translation`. Squared norm must differ from 1 by no
more than 1e-6; validation never silently normalizes. The opposite quaternion
sign describes the same rotation but remains distinct configuration content.
There is no degree/radian inference. World/map/odom composition remains T21a.

ToF sensor x is forward, y left, z up. The horizontal index is the selected
row/column axis, and the vertical index is the other axis. Center both indices
at `(n-1)/2`; multiply each by its sign and its FOV/n to obtain azimuth/elevation.
Positive angles point left/up. `exclude_bottom_rows` removes the lowest-elevation
bands after this orientation, independent of raw memory row direction. Grids
are square 4×4 or 8×8; every range is corrected as `raw_m * range_scale +
range_offset_m` and gated by min/max range. Camera transforms describe mounting
only; this v1 contract does not promise metric image projection or calibrated
camera intrinsics. The circular footprint must bound the real swept body before
operation; example values are not measured.

## Policy and resource limits

The machine schemas carry numeric bounds; they are serialization/implementation
envelopes, not validated operating ranges or physical safety certificates.

| Section | Meaning and additional constraints |
|---|---|
| fleet | Admission capacity 1–16, example default four; no claim of measured fleet scale |
| network | Heartbeat/idle/connect/write/ACK/reconnect deadlines and bounded queue bytes; heartbeat < idle, reconnect min ≤ max, reserved control < queue |
| streams | Independent STATE/IMU/ToF/diagnostic rates; no IMU stream when unavailable |
| motion | Remote lease, renewal, local watchdog, sensor freshness, speed/turn/acceleration/stop margin/PWM/disconnected policy; renewal < lease, watchdog ≤ lease, min PWM ≤ max PWM |
| controller | Legacy speed-control/PI gains, cruise/min speed, IMU-heading preference, heading gain/damping, waypoint tolerance/timeout, stall timeout; min ≤ cruise ≤ motion maximum |
| radio | Power-save choice, HT20 bandwidth, bounded TX power, DHCP/static IPv4, channel (0 = scan), optional lowercase BSSID, mandatory dynamic-scan fallback and evidence |
| camera | Enable, independent capture/delivery rates, frame/JPEG/client/request/idle budgets, proposed thermal ceiling and evidence; delivery ≤ capture |
| memory | Grid/observation/camera reservations plus explicit internal/PSRAM envelopes and evidence |

PI gain units retain legacy meaning: kff/kp are PWM percentage points per
count/s (target/error); ki is PWM percentage points per integrated count error.
Their exact domains are `0 ≤ kff,kp < 1`, `0 ≤ ki < 10`. IMU heading remains a
preference with encoder fallback when no fresh supported IMU is available.

Radio is non-secret policy: SSID, Wi-Fi password, fleet token and OTA password
come from separate provisioning. BSSID is an AP identifier, not a credential.
Static IP/gateway must be valid host addresses in the same contiguous-mask
subnet; DHCP forbids retained static fields. Channel/BSSID hints always allow
fallback to dynamic scanning. Driver/regulatory support and actual TX-power
conversion must be validated by T10a; schema validity does not approve an RF
setting or alter network configuration.

Transport idle must exceed the remote lease: the example permits 10 seconds
of link inactivity while remote motion authority expires at 300 ms. An IMU
packet can refresh transport liveness without refreshing encoder or obstacle
state. No transport timeout, ACK retry or reconnection extends motion authority.
Freshness/watchdog checks remain local and independent. `local_safe` disconnected
policy is only a requested policy; it cannot authorize motion without later
local-safety capability and readiness checks.

Memory internal/PSRAM envelopes cannot exceed compiled declarations; the sum of
queue, local-grid, observation-buffer and camera reservations cannot exceed
those envelopes. The envelopes represent application-available budgets after
firmware/RTOS/driver overhead, not total silicon capacity or measured free heap.
No-PSRAM manifests have zero PSRAM allocation. The eventual allocator must also
check each object's memory class, contiguity, actual free capacity and overhead;
this aggregate validation is a necessary contract check, not an allocator proof.
An enabled camera requires positive workload/client/frame/thermal budgets and
camera capability; camera reservation includes every `frame_buffers *
max_jpeg_bytes` plus one retained copy. Disabled cameras require zero rates,
JPEG/frame/client counts and camera memory. Slow delivery cannot hide continuous
capture workload. Unvalidated memory, thermal or motion numbers cannot certify
physical safety.

## Validation, parsing, and hashes

The public API is `validate_document(value, kind=None)` (returns None or raises
`ConfigValidationError`), `canonical_bytes(value)`, and `config_hash(resolved)`.
Validation uses pinned `jsonschema==4.26.0`, `Draft202012Validator.check_schema`
and a registry containing only local schemas. There is no network retrieval.
Schema API and registry design follow the official [validation documentation](https://python-jsonschema.readthedocs.io/en/stable/validate/)
and [referencing documentation](https://python-jsonschema.readthedocs.io/en/stable/referencing/).
Cross-field checks supplement JSON Schema; using a generic schema validator
alone is insufficient. Errors expose field paths/constraint names, not values.

Future parse boundaries must accept UTF-8 JSON only, reject duplicate object keys
before a dictionary loses them, reject BOMs/nonstandard constants/nonfinite
numbers, and enforce depth ≤32 and input size ≤65,536 bytes before parsing.
No YAML/environment substitutions, credential interpolation, float coercion
from strings, or silent truncation is permitted. T03a validates already parsed
values; duplicate lexical keys cannot be detected at that API. The canonical
output is also limited to 65,536 bytes. Finite Python int/float values only are
accepted, with absolute value ≤2^53−1; booleans are not numeric substitutes.
Object keys are ASCII strings; all strings contain Unicode scalar values (no
lone surrogates). All v1 schema keys/IDs are ASCII; display names can be Unicode.

Hash profile **RRV2-PYJSON-1** is deliberately Python-specific, not RFC 8785/JCS:

1. Recursively reject unsupported JSON types/nonfinite/out-of-domain numbers.
2. Convert integral binary64 floats to integers, including −0.0 to 0. Preserve
   other binary64 values; do not round calibration precision or reorder arrays.
3. Serialize with Python 3.12 `json.dumps(sort_keys=True, separators=(',', ':'),
   ensure_ascii=False, allow_nan=False)`, encode UTF-8 with no BOM/newline.
   Nonintegral floats use Python's shortest round-trip representation, including
   its exponent spelling. Strings use that encoder's escaping; no Unicode
   normalization is performed.
4. SHA-256 over the complete canonical resolved bytes; publish 64 lowercase hex
   digits in an external envelope. No embedded/self-referential hash field.

Identity, source IDs/revisions, compiled declarations, evidence, calibration
and all resolved policy participate. Secrets and transport/session/transaction
IDs do not. Numerically equal integral float/int inputs hash alike; q/−q,
array order or evidence/source-revision changes can produce different hashes
by design. Hashes identify immutable content, not authorization or authenticity.

The host sends/stores these exact canonical bytes. Firmware/other receivers
verify SHA-256 over received bytes and persist them without JSON reserialization;
they separately validate supported fields/constraints before activation. A
receiver must not compute its own floating-point serialization and expect byte
identity. T04a defines the wire envelope/chunking; its ACK carries the exact
active hash. The fixed CAM canonical bytes/digest and short float/Unicode test
vector pin the profile; a runtime/encoder upgrade must retain those bytes or
introduce a new hash profile/schema, never quietly change historical hashes.

## Atomic activation and persistence requirements

All v1 updates take the conservative stopped-only path, including radio/camera
policy. Receiving or validating a candidate does not apply it or stop a moving
robot implicitly. Later control/configuration implementations must:

1. Authenticate/authorize against the intended identity, build capabilities and
   schema; validate a detached complete candidate/hash and stage bounded bytes.
2. Obtain the control arbiter's exclusive stopped activation barrier. Invalidate
   outstanding remote leases/authority epochs; prove motor output stopped and
   prohibit concurrent command arming. Readiness includes verified calibration
   and required safety/measurement evidence; `status: validated` text alone is
   not proof. Existing motion requires an explicit stop before this barrier.
3. Persist a checksummed candidate to an inactive slot and verify its readback.
   Keep a known-good previous slot and boot recovery rule; no partial field
   writes become active. Failed write/validation/power-loss leaves the previous
   committed configuration selected, or keeps an unconfigured robot disarmed.
4. Atomically publish one immutable active snapshot/hash/config epoch to control,
   sensors, estimator, mapper and recorder, then commit persistence selection.
   Sampling/revision boundaries must prevent mixing old/new sensor geometry.
   If publication/selection fails, remain stopped and roll back to known-good;
   never ACK a merely staged candidate as active.
5. ACK only after verified durable selection and active snapshot agree. Include
   transaction identity, active hash and revision/config epoch (T04a/T21a define
   wire fields). Retrying the same transaction/hash is idempotent; conflict,
   unsupported capability, stale authority or busy/moving yields a typed NACK.
   Record previous/new hashes and failure category without secrets.

Restart/reconnect/ACK receipt never resumes an old motion command. Re-arming
requires fresh authority against the active hash and required local readiness.
A reboot selects the last completely committed supported configuration or
fallback and starts disarmed. Host source files are not evidence of device
activation; only the authenticated reported active hash is. Hash mismatch must
block motion/config-dependent interpretation until explicitly reconciled.

## Legacy migration and examples

T03b must map every accepted flat `Profile` field explicitly. Wheel dimensions,
counts, signs, swap and nominal full-PWM speed map into `calibration.drive`;
name/key map into identity. ToF role indices map to actual manifest sensor IDs
(with -1 absent), with no inferred mounting transforms. PWM limits map to motion;
speed-control/PI/cruise/min-speed/IMU-heading/heading/waypoint/stall fields map to
controller. `calibrated` alone cannot fabricate sensor calibration/revisions or
validated evidence: missing physical data requires an explicit unresolved
migration diagnostic and disarmed state. Newly required policy/footprint/budget
fields require a named reviewed hardware source, never hidden old defaults.

Legacy `camera_url` is service-discovery/client routing state, not physical
calibration or a permanent IP binding. Preserve the legacy loader's behavior;
new layered migration must either preserve it through an explicitly supported
discovery adapter or reject it with a clear manual-migration diagnostic. Never
silently discard it. Existing `MapConfig`/exploration-specific tuning remains
legacy implementation state until its owning feature card migrates it; this
contract does not change those algorithms or pretend to serialize them.

Every supplied hardware/robot/experiment/resolved example is synthetic and
non-operational. Evidence is `unvalidated` with `synthetic-not-for-operation`
reference. Key `000000000001` is a test identity shared across independent
example bundles; they must not be admitted together as a real fleet. No secrets,
actual device IDs or measured thermal/radio/stopping values are supplied.
Plus ToF yaw examples reflect old nominal mapper angles; CAM uses illustrative
A right 35°/B left 35° and no center role to expose the recorded geometry
difference. None represents an established physical calibration revision.
