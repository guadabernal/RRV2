# In-process contract vocabulary

All interfaces in this directory are specifications for the named owner cards,
unless marked **existing**. They are not wire schemas or implemented services.
Wire layouts live in `../protocol/fleet-v2.md`. Types below are language-neutral
records: Python future implementations use frozen dataclasses/tuples; firmware
uses fixed-capacity value structs/views with explicit lengths. An immutable view
never conveys permission to change another owner's object. No broad Session,
socket, mutable config/map/grid, or GUI object crosses a service interface.

Scalar names are exact domains: `U8/U16/U32/U64` unsigned widths (bool excluded),
`I32/I64` signed32/signed64, `F64` finite binary64, `Hash` 32 bytes, `Id` ASCII 1..64 bytes,
`Text` UTF-8 ≤256 bytes, `MonoNs` host u64 monotonic ns, `DeviceUs` boot-scoped
u64 microseconds. Python bytes are immutable. `Result[T]` is either
`Ok(value:T)` or `Error(code:Code, detail:Text)`; detail is redacted.
`Code` = invalid|unsupported|unauthorized|stale|busy|full|not_ready|closed|
failed|conflict|timeout. No exception may escape a firmware callback; Python
programming errors can raise, but ordinary rejection uses Result.

Common value records (field order shown is not a serialization layout):

- `Identity(robot_id:U64, boot_id:U64, session_id:U32)` all nonzero for v2;
  `LegacyIdentity(robot_id:U64, session_id:U32)` explicitly has no boot continuity.
- `Revision(config_epoch:U32, calibration_revision:U32, active_hash:Hash)`;
  zero epoch/hash denotes unconfigured and cannot arm.
- `Stamp(identity:Identity|LegacyIdentity, stream:Id, acquisition_id:U64,
  acquired_us:DeviceUs|None, serialized_ms:U32, received_ns:MonoNs|None,
  utc_ns:U64|None, uncertainty_us:U32|None, revision:Revision|None)`.
  Legacy acquisition identity is scoped to session and labelled inferred.
- `Pose2(x_m:F64,y_m:F64,yaw_rad:F64)`, `Velocity(v_mps:F64,w_radps:F64)`.
- `Transform(parent:Id,child:Id,translation_m:tuple[F64,F64,F64],
  rotation_xyzw:tuple[F64,F64,F64,F64],revision:U64)` uses config.md direction.
- `Grant(identity:Identity,owner_id:U64,epoch:U64,expires_us:DeviceUs,revision:Revision)`.
- `Loss(topic:Id,first_id:U64,last_id:U64,count:U64,reason:Code)`.
- `Submit(accepted:bool,replaced:U32,dropped:U32,reason:Code|None)`; accepted
  means queued/copied only, never applied/persisted/delivered.
- `Limits(max_items:U32,max_bytes:U32)` positive, checked before allocation.
- `Subscription.close()->None` idempotently releases ownership; no callback
  after close completion. `Subscription.next(deadline_ns:MonoNs)->Result[T]`
  is awaitable on host; one waiter and bounded queue per subscriber.

Factories take explicit config/dependency handles. Composition constructs one
owner service per domain/robot as indicated, retains service handles and closes
them in reverse order after stopping submissions. Binding occurs before start;
callbacks execute on the declared owner loop, cannot synchronously reenter
mutation or block on disk/network. Host cross-thread callers schedule onto that
loop. Copy on enqueue; never retain borrowed driver buffers. Queue budgets count
payload plus metadata, not just item counts. No-PSRAM firmware rejects allocations
outside its validated internal envelope. Runtime creation of queues, new threads,
subscriptions or authority remains the later behavior card's work.

`ConfigSnapshot(robot_id:U64,revision:Revision,canonical:bytes,
resolved:ReadOnlyJSON,readiness:ConfigReadiness)` is a deep immutable validated
resolved document, not a Profile or mutable dictionary. `ReadOnlyJSON` means
scalar/tuple/read-only string-key mapping recursively. `ConfigReadiness` =
unconfigured|validated|staged|active|mismatch|failed; validation alone never means
active. T03b supplies `rrv2.config.snapshot.from_resolved(resolved:dict)->ConfigSnapshot`
with epoch=0/readiness=validated and canonical bytes/hash; only activation ACK
constructs an active Revision. Its namespace is contracts-owned. Device equivalent
holds bounded parsed fields plus exact canonical hash; it need not retain a host
Python tree. Firmware-created Stamp has received_ns/utc_ns=None until host ingress.
`Reason` denotes the diagnostics Reason enum; `QueueClass` is defined in
transport.md. Public callbacks named Config/ConfigSnapshot accept this record
unless an existing legacy signature explicitly specifies Profile.

Python namespace mapping (T02i): shared `Revision`, `Ok`, `Error`, `Code`,
`Result`, `ReadOnlyJSON`, `freeze_json` and `thaw_json` live in
`rrv2.protocol.types`. `ConfigSnapshot` lives in `rrv2.config.snapshot`;
`RuntimePorts`/`ServiceEvent` in `rrv2.api.client`, and `ServiceCommand` in
`rrv2.control.mission`. These are in-process values, not wire serialization.

REQ-T02j-1 canonical native vocabulary lives in `include/protocol/types.h`;
Python common values extend `rrv2.protocol.types`. Feature requests/events,
Sample/Estimate, sample/state metadata and FeatureHooks live in
`include/protocol/features.h` and `rrv2.protocol.features`. These are shared
contracts-owned records; domain owners must not define incompatible private copies.

T02j concrete names: Python `BootIdentity`, `Identity`, `LegacyIdentity`, `Stamp`,
`Pose2`, `Velocity` and `Submit` join the existing common values in
`rrv2.protocol.types`. Native common names live in namespace `protocol`, including
`IdentityValue` (the tagged identity alternatives), `Optional<T>`, `Hash`, `Id`,
`Bytes`, `Text`, `Code` and `Result`. Native Result is the status/error-detail value
used with typed output parameters; Python retains its existing `Ok`/`Error` types.

The two feature modules provide `RequestMeta`, `ConfigRequest`,
`AuthorityRequest`, `MotionRequest`, `WireReservation`, `CommandResult`,
`ConfigResult`, `SampleStamp`, `StateSample`, `Sample`, `Estimate`, `Metric`,
`Event`, `FeatureRequest`, `FeatureEvent`, `FeatureReplyBuffer`, `Action`,
`Disposition` and `FeatureHooks`. Native declarations also use namespace
`protocol`; their tag enums distinguish the same closed alternatives. Python
`event_size` and native `encodedSize` name the bounded wire-size checks, not codecs.

REQ-T02l-1 native policy projection (T02l): `protocol::PolicyConfig` lives in
`include/protocol/features.h`. It contains `robot_id:U64`, `revision:Revision`,
`readiness:ConfigReadiness`, `connect_timeout_ms:U32` (100..60000 inclusive),
and optional detached `radio:Optional<RadioConfig>` (REQ-T10a-1).
Native `ConfigReadiness` uses the six names above. Robot ID must be nonzero;
`active` additionally requires nonzero configuration epoch, calibration revision,
and active hash. Context construction requires the projection's robot ID to
match its identity. Other readiness values do not imply activation, authority or
motion permission; the projection cannot prove persistence or safety. A schema
validation result must never be relabelled active. Absent data remains absent.

This is a detached, bounded protocol input, **not** the full device equivalent of
ConfigSnapshot. Full resolved fields, calibration consistency and activation
remain owned by configuration/control; later projection expansion is a contracts
change. `FeatureHooks.read_config(PolicyConfig&)->bool` defaults to false without
changing its output. `read_revision` keeps its existing independent meaning.
`ProtocolContext.config` is an optional by-value projection. Its connect budget
is the validated projection value when present, otherwise the explicitly named
5000 ms policy fallback; this fallback changes no existing runtime deadline.

T21d adds frozen Python `Grant` and `ResetBarrier` to `rrv2.protocol.types`.
`Grant(identity:Identity,owner_id:U64,epoch:U64,expires_us:DeviceUs,revision:Revision)`
requires nonzero owner, epoch and expiry and an active nonzero config epoch,
calibration revision and hash. The native by-value `protocol::Grant` in types.h
uses the same fixed widths and `valid` checks. These checks are structural: no
clock, connection liveness, safety or authority is inferred by construction.
`ResetBarrier(id:U64,old_revision:Revision)` requires a nonzero ID; old revision
may be unconfigured. Native `protocol::ResetBarrier` uses the same fixed-width
ID/Revision fields and nonzero-ID validation. It contains no stopped proof
(see control.md/estimation.md).

Frozen Python `Record` lives in `rrv2.protocol.features`, with the storage.md
fields. Identity must exactly equal Stamp.identity; revision must exactly equal
Stamp.revision, including None. Payload is immutable bytes of length at most
65536, event is Id (1..64 ASCII), reset epoch is U64. Original absent stamp fields
remain absent. Values carry evidence rather than asserting persistence or reset.


### Native selected reply context (T21d M1)

`FeatureRequest.selected_features` is a native-only uint64_t field, default zero.
Wire decoding resets it to zero; RequestMeta and all wire payloads are unchanged.
After active/current-identity/permission/freshness admission, NegotiatedState
copies the request and overwrites this field with its own current selected mask
before invoking the existing control callback. Input caller values are never
trusted and the input is unchanged. The context is borrowed immutable for that
call; it is not authority, freshness, readiness or proof of a stopped transition.
No binary-layout ABI compatibility is asserted for this additive native record.

An owner may emit HEALTH only when selected bit3 is present. Zero context permits
only replies that require no optional feature. Authenticated STOP admission is
independent of optional capabilities: synthetic provider tests use ACK only on
masks0/3 and correlated ACK+HEALTH on mask15 before any grant. The control owner
supplies actual stopped-state evidence; this provider neither issues that proof
nor infers selection from a previous grant. Direct legacy callers remain zero
unless they pass through trusted policy dispatch. Policies share no selection
state; close and new negotiation replace context even when wire IDs repeat.

### Native requested radio projection (REQ-T10a-1)

`RadioConfig` is a copied native-only value in `protocol/features.h`, with no
credentials, pointers, strings, SDK types or wire layout:

- `RadioPowerSave:U8` = `none(0)`, `min_modem(1)`, `max_modem(2)`.
- `bandwidth_mhz:U8` =20; `tx_power_dbm:F64` is finite requested0..20 inclusive,
  retaining fractional binary64 value without rounding to an SDK power unit.
- `RadioAddressMode:U8` = `dhcp(0)`, `static_ipv4(1)`.
  `IPv4 { uint8_t octets[4]; }` stores address-order octets, with `address`,
  `gateway`, `netmask` values. DHCP requires all twelve octets zero. Static mode
  requires the same contiguous-mask/subnet/non-network/non-broadcast host checks
  as canonical validation; no additional RF or reachability assertion is made.
- `channel:U8` =0..14 (zero means no requested channel hint).
  `Optional<Bssid> bssid`, where `Bssid { uint8_t bytes[6]; }`; absent requires six
  zero bytes. Presence preserves all six canonical bytes, with no inferred AP
  availability or authentication.
- `RadioFallback:U8` = `dynamic_scan(0)` only.

`valid(RadioConfig)` checks this entire closed value; `valid(PolicyConfig)` also
checks it when present. Absence preserves the old projection behavior. Radio
presence never confers active readiness. `RadioConfig{}` is all-zero, not a valid
requested radio configuration until its required bandwidth is populated.
`PolicyConfig` has a minimal C++11 constructor accepting the original four
arguments plus a default-absent fifth radio argument. `{}` zero-initializes all
values and selects unconfigured readiness; old four-argument brace calls remain
warning-clean. These remain standard-layout/trivially-copyable detached values,
not literal aggregates or serialized ABI records. RadioConfig<=48bytes and
PolicyConfig<=112bytes are compile-time bounds; no dynamic allocation is added.
