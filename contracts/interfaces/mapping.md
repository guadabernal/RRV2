# Maps, provenance and queries

Mapping owns `rrv2.mapping.service`, `rrv2.mapping.query` and `state`.
Existing `MappingState.initialize(calibrated:bool)`, `observe_pose(uptime_ms,calibrated,
encoders,pose)`, `record_position(x_m,y_m)`, `receive_frame(data,uptime_ms,now,anchored)`,
`carry_from(previous)` and `reset(calibrated)` stay synchronous legacy adapters.
MapReader exposes only snapshot/render functions; no grid mutation handle.

Frames follow world → map/<robot> → odom/<robot>/<odom_epoch> → base/<robot> →
sensor/<robot>/<sensor_id>. All IDs ≤64 ASCII bytes. Transform parent_from_child
maps child coordinates into parent as in config.md. world is common survey frame;
map correction can jump, odom remains locally continuous until explicit reset.
Do not apply corrected world poses as odometry increments. An origin reset
increments odom/reset epochs under control barrier and pauses active goals.

Planned `create_mapper(config:ConfigSnapshot,storage:Store)->Mapper` (T13b+):
`observe(sample:Sample,estimate:Estimate)->Submit`,
`seal()->Result[Submap]`, `apply_transforms(update:TransformSet)->Result[None]`,
`reset(barrier:ResetBarrier)->Result[None]`.
`Submap(id:Id,robot_id:U64,boot_id:U64,odom_epoch:U64,revision:Revision,
first_observation:U64,last_observation:U64,content_hash:Hash,frame:Id)` immutable;
content change creates new ID/hash, never edits provenance. `TransformSet(revision:U64,
transforms:tuple[Transform,...],confidence:tuple[Registration,...])` is atomic and
monotonic. `Registration(source:Id,target:Id,score:F64,overlap:F64,
ambiguous:bool,accepted:bool)` must reject ambiguity even with a high score.
Maximum transforms/submaps retained comes from explicit configured storage limits;
factory rejects missing budgets. Backend choice remains T14c; no solver dependency
or interface is presumed. Known-start alignment precedes automatic registration.

T15c `create_query(mapper:Mapper,limits:Limits)->MapQuery` has
`readiness(robot_id:U64)->Readiness`,
`occupancy(request:Query)->Result[Occupancy]`,
`tile(request:TileRequest)->Result[Tile]`.
`Readiness(ready:bool,reason:Code|None,revision:U64,frame:Id,age_ms:U32)`;
`Query(frame:Id,revision:U64,x0_m:F64,y0_m:F64,width:U16,height:U16,resolution_m:F64)`;
`Occupancy(query:Query,cells:bytes,transform_revision:U64)` signed8 -1/0..100;
width,height each ≤256 and cell count ≤65536. Query is revision-consistent or
returns stale/not_ready; never mixes corrected and uncorrected fused tiles.
Unknown cells remain unknown, not automatically traversable. `TileRequest(frame:Id,
revision:U64,x:I32,y:I32,size_px:U16)` size≤512; `Tile(request,content_type:Id,
bytes:bytes)` PNG ≤1MiB. Numeric safety/planning never parses rendered pixels.
Display tiles are cached and computed by a bounded worker; expensive rendering
cannot run in network reader callbacks. Corrections invalidate affected tiles and
rebuild from original submaps, not by moving the current robot icon.

One mapping owner serializes updates; read requests snapshot a committed revision.
`Submit` is admission only. All factories receive bounded storage/work budgets;
no unlimited history retained in live mapper. T02g keeps existing reset and pose/
frame callbacks, marks synchronous rendering as legacy, and establishes owner
packages without activating worker behavior.

## Instance-bound gate query port (T02g / D087)

`rrv2.protocol.map_query` defines frozen in-process `Readiness`, `Query`,
`Occupancy`, `TileRequest`, `Tile`, and `MapQueryPort`; these are not wire packets.
Fields and numeric limits are those above. Query width/height are1..256 and
resolution is finite and positive; coordinates are finite, revisions unsigned64.
Occupancy owns immutable `bytes` of exactly width×height; unsigned byte255 encodes
signed int8 -1 unknown, bytes0..100 encode occupancy, all others are invalid.
Readiness has a bool ready, reason=None when ready and a Code otherwise, an ASCII
frame ID1..64, uint64 revision and uint32 age_ms. Tile x/y are signed32, size is
1..512, content_type is exactly the string `image/png`, content is immutable
nonempty bytes≤1MiB. Bytes and strings must have their exact immutable built-in
types; mutable buffers and coercing custom values are rejected. A successful
Occupancy/Tile must carry exactly the supplied Query/TileRequest. Transform
revision is unsigned64 and remains separate from the requested map revision.

The exact frozen port has synchronous owner-loop callbacks:

- `readiness(robot_key:str)->Result[Readiness]`
- `occupancy(robot_key:str, request:Query)->Result[Occupancy]`
- `tile(robot_key:str, request:TileRequest)->Result[Tile]`

Keys are canonical lowercase `format(nonzero_u64, '012x')`,12..16 characters.
Map queries do not imply motion permission. The owner must return a committed
revision or an explicit stale/not_ready result. It cannot run storage I/O,
rendering or unbounded planning inline; future T15c serves committed/cached
results and owns its bounded work policy.

Mapping owns the exact factory in `rrv2.mapping.query`:
`create_query_service(lookup:Callable[[str],MapInput|None],
inventory:Callable[[],Result[tuple[str,...]]])->MapQueryPort`.
`MapInput(identity:LegacyIdentity,generation:object,connected:bool,state:MappingState)` is a
frozen mapping-only input. State is borrowed mutable state of that same mapping
owner; it never crosses to navigation/API. The identity supplies robot/session,
not an invented boot ID. Generation is an opaque retained local object identifying
this connection/reset boundary, not a numerical/wire reset epoch. The factory
must be side-effect-free, keep its input lookup scoped to this instance, and
look up current inputs at each operation instead of retaining an old map. It
receives no Session/socket/control state, and cannot use a global singleton.
Inventory supplies a sorted immutable tuple of canonical robot keys for this
FleetServer, including disconnected retained maps: at most16 keys, FULL instead
of truncation if the limit is exceeded, CLOSED after teardown. Lookup returns
the current retained mapping input and an immutable connected bool; mapping
decides offline readiness/age policy rather than transport hiding static maps.
A connectivity transition during one guarded call invalidates its result.
T14a/T15c can enumerate this runtime's current map/submap sources and inspect
their mapping-owned state through lookup, with no global registry. Keys are
a membership snapshot; owners must recheck every contributing source's
generation/config/map revision before publishing a fused revision if their own
callback permits reentrant mutation. The runtime guard additionally fences the
requested robot; it does not claim an atomic multi-map transaction. Eviction
removes only current inventory; durable historical submaps remain store-owned.
Default callbacks return Error(UNSUPPORTED) without consulting lookup or inventory.

Runtime `bind_queries(lookup,inventory,closed)` constructs that mapping factory once during
the FleetServer's first successful start path, after listener startup and before
optional service factories. It binds `FleetServer._map_query_input`, which returns
only the current retained session's mapping input. `RuntimePorts.map_query`
receives the resulting guarded port, shared by the three services of this server;
other FleetServer instances get distinct factories/ports even for the same robot
ID. Runtime retains ownership of instance selection and fences; T15c replaces
only the mapping-owned factory implementation and needs no API/runtime edit.

Input errors return INVALID before invoking the owner. Closed runtime returns
CLOSED; absent initial input returns NOT_READY. An initially disconnected retained
input is still passed to the mapping owner, which decides its readiness/age policy. Before the callback,
runtime captures input identity, opaque generation, MappingState, current map
object and immutable config snapshot. It rechecks all before publishing a result:
removed/replaced input, a connectivity transition, reset, map replacement, or a different config
snapshot (even equal content/revision) returns STALE; closure returns CLOSED.
The control-mediated reset rotates generation before its legacy effects, so even
None→None and failed resets invalidate a pending result. The token has no physical
meaning and does not modify legacy reset policy. Ordinary in-place map revision
updates are the mapping owner's responsibility: it must supply exactly the
requested revision or STALE, never mixed cells. The guard verifies echoed request
identity and bounds; it does not invent revision history or inspect grid internals.

A successful readiness result for an absent map is allowed only when ready=False;
successful occupancy/tile or ready=True with no map returns NOT_READY. Default
UNSUPPORTED is preserved. Errors are validated and their detail is stripped.
Malformed results, mismatched echoed requests, callback exceptions or awaitable
returns produce FAILED; returned coroutines are closed without execution.
Reentrant queries return BUSY. No owner result retains mutable map state or
exception text. Factory construction failures use existing startup cleanup and
close the listener/services/recorder. Closing the FleetServer closes the port.

Legacy `MapReader(snapshot,render_png)` and legacy payloads are unchanged.
`RuntimePorts` adds `map_query:MapQueryPort|None=None` as the fifth field so old
four-positional construction still works; real FleetServer optional services
always receive the port. `None` denotes an old manually built ports value, not a
fallback global map query. Native local grids separately wait for T11b's bounded
sensor snapshots before T13a (D088); no sensor acquisition behavior is added here.


### Sample delivery receipt versus domain acceptance (T21d M1)

For authenticated, captured-session typed Sample delivery, runtime translates only
estimation/mapping `Error(NOT_READY)` into nonfatal transport receipt `Ok(None)`.
The original domain outcome remains unavailable/unprojected: this receipt does
not mean a pose was estimated, a map was updated, configuration became active or
an owner became ready. Initial IMU, staged STATE and ToF outside usable pose/history
may therefore be followed by valid observations on the same connection.

STATE still reaches raw control admission first, with the existing current
identity/session checks before and after its await. Control's own NOT_READY and
other errors are never translated. An estimator NOT_READY never supplies a
fabricated Estimate or invokes mapping; STATE invokes mapping only with an actual
Estimate. ToF retains the existing snapshot path, including None, so mapping may
truthfully reject missing history. Other errors, malformed results, exceptions,
UNSUPPORTED compatibility and transport/session fences retain their prior behavior.

### Optional atomic legacy reset preparation (T21d M3)

`MappingState.prepare_reset(calibrated:bool)->Callable[[],None]` prepares a fresh
map, trajectory and cleared frame/history/observation state without live mutation.
Its synchronous non-failing/non-reentrant allocation-free commit pairs with
estimation.prepare_legacy_reset. Runtime prepares both before either publication
or query-generation rotation. Preparation failure preserves all old pointers,
history, quality and generation. Both absent retains the exact old reset path
(including its historic generation behavior); a partial pair fails closed.
This optional pair supersedes the earlier rotate-before-effects rule only for
owners that implement it. No success/reset event is published on failed preparation.

Unknown legacy displacement suppresses observe_pose, trajectory append and ToF
projection, while raw telemetry remains available. Mapping.receive_frame receives
anchored=False; it may retain the unprojected observation but cannot manufacture a
pose. Explicit reset removes old origin/history together and does not resume motion.

### Detached legacy observation work (T21d M14)

`MappingState.admit_frame(decoded, uptime_ms, now, anchored) -> Result[MappingWork|None]`
validates bounded decoded ToF slot, unsigned32 device time, finite bounded host
receipt,16/64 zones and consistent1–4 target arrays before latest/safety mutation.
Distance/status retain their signed16/unsigned8 wire values: a negative range or
bad measurement status is valid observation data, not a malformed transport frame.
Strings, booleans, ragged targets, mismatched metadata and arbitrary values are
invalid. It then detaches the original observation and immediately updates latest
per-slot frame/receipt and safety-visible ToF fields. Older host observations are
STALE. No map yields Ok(None), meaning retained observation only.

Optional projection requires anchored=True and actual finite strictly increasing
existing pose history bracketing original esp_millis, with bracket span<=250ms.
Missing/single/outside/gapped/backward/wrapped history yields NOT_READY after
retaining the observation; no extrapolation, host-age proof, world alignment or
wire identity is invented. `LiveMap.capture_alignment` captures interpolated
odom pose and segment turn-rate classification once. Original frame, acquisition
time, receipt, pose and that classification reside in immutable canonical bytes
<=65536 in frozen `MappingWork(payload:bytes)`; no mutable map/grid/Session crosses
this boundary. The host local work token/generation is not a robot boot identity.

`apply_frame(work) -> Result[None]` checks owner issuance, nonreused u64 generation/
ordinal and current map/config/geometry/settings/grid context before integration.
A fixed32-byte owner-local integrity key seals the bounded canonical work; this
prevents altered/cross-owner work without retaining an unbounded work ledger.
It is not wire authentication or calibration evidence. A scalar applied ordinal
rejects duplicates/reordered older work; dropped work need not be retained.
Generation/ordinal exhaustion fails closed without reuse. Reset, map/config
replacement and relevant in-place settings changes retire old work. Apply uses
captured pose/time/turn classification only and never rewinds latest safety data
or rereads a newer pose. One attempt is consumed before integration; a failing
callback must not be blindly retried. Matching/integration math is unchanged.

The synchronous `receive_frame` compatibility adapter retains its exact original
successful outputs and immediate behavior, including legacy `odom_at` clamping;
that path is explicitly **legacy-unverified** and does not gain bounded acquisition
alignment from this provider. Typed receive_feature/projected-frame paths remain
inline and retain existing geometry, reset, gap and record semantics. The new
port supplies cooperative deferral for actual legacy ToF integration only, not a
worker/thread, CPU isolation, map reset policy, freshness provider or algorithm.
