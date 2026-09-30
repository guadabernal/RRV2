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
