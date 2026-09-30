# Goals, paths and replaceable coordinator

Navigation owns `rrv2.navigation.planner` (T16a/b),
`include/navigation/tracker.h` / `src/navigation/tracker.cpp` (T16c), and
`rrv2.navigation.coordinator` (T17a–c). Existing `guidance.Waypoint`, `guide`
and `wheel_speeds` are legacy algorithms; they do not imply obstacle-aware routes.
All new APIs use types.md values and read-only MapQuery/Estimator/Arbiter handles.

`create_planner(config:ConfigSnapshot,query:MapQuery)->Planner`;
`plan(goal:Goal,estimate:Estimate)->Result[Path]`,
`readiness(robot_id:U64)->Readiness`.
`Goal(id:Id,revision:U64,robot_id:U64,frame:Id,target:Pose2,tolerance_m:F64,
reset_epoch:U64)`; `Zone(id:Id,revision:U64,priority:U8,critical:bool,frame:Id,polygon:tuple[tuple[F64,F64],...])`
3..32 vertices, simple nonzero-area polygon with finite coordinates, no repeated
closing vertex. `Path(id:Id,goal_id:Id,frame:Id,map_revision:U64,
reset_epoch:U64,revision:Revision,points:tuple[Pose2,...],valid_until_us:DeviceUs)`
2..64 points per segment; segment payload/in-memory budget checked before accept.
Planner requires calibrated pose and current numeric occupancy; unknown/stale
critical zones fail readiness. Inflate occupancy by shared robot footprint plus
configured margin. Transform/reset changes invalidate incompatible paths.

Firmware `Tracker& navigation::create(const ConfigSnapshot&,Arbiter&,LocalGrid&)`;
`setPath(const Path&,const Grant&)->Result[None]`,
`tick(const Estimate&)->Result[Velocity]`, `cancel(goal_id:Id)->None`.
Tracker emits desired velocity only through `Arbiter.request`; never calls motors
or independently extends remote authority. Invalid/expired path/grant, loss of
required local safety or reservation causes stop/pause. Path wire encoding is
not assigned a packet in T21a: T16c must request shared codec if remote transport
needs one; feature bit6 cannot be advertised until an approved codec exists.

`create_coordinator(config,query:MapQuery)->Coordinator`;
`update(intent:Intent)->Submit`, `reserve(request:ReservationRequest)->Result[Reservation]`,
`release(grant_id:U64,owner_id:U64)->Result[None]`,
`tick(now_ns:MonoNs)->tuple[Decision,...]`, `snapshot()->tuple[Occupant,...]`.
`Intent(robot_id:U64,boot_id:U64,owner_id:U64,pose:Pose2,path_id:Id,
zones:tuple[Id,...],received_ns:MonoNs,uncertainty_m:F64)` ≤16 zones;
`ReservationRequest(intent:Intent,ttl_ms:U16)`;
`Reservation(coordinator_epoch:U64,grant_id:U64,owner_id:U64,path_id:Id,
zones:tuple[Id,...],expires_device_us:DeviceUs)`;
`Decision(robot_id:U64,grant:Reservation|None,reason:Code|None)`;
`Occupant(robot_id:U64,pose:Pose2,uncertainty_m:F64,connected:bool,zones:tuple[Id,...])`.
One owner-loop coordinator serializes grants over ≤16 robots and configured
bounded zones; factory rejects absent capacity. Centralized implementation is
replaceable behind this API; no distributed consensus claim.

Coordinator epoch changes invalidate old grants; grants are bound to boot/owner/
path and cannot outlive local motion authority. Host-clock TTL is converted to
device expiry only with bounded time uncertainty and conservative truncation;
unknown bound denies grant. Disconnected robots remain conservative occupancy
until explicit evidence clears them. Expiry forbids entering/reentering shared
space; predeclared local-safe evacuation policy cannot be improvised after loss.
Deadlock/tie-break decisions are deterministic and recorded; no starvation claim
without T17b tests.

Wire RESERVATION body: path ID length:u8 (1..64), ASCII path bytes, zone_count:u8
(0..16), then each zone length:u8 (1..64) and ASCII ID. No duplicate zones/trailing
bytes; maximum 1106 bytes. Request/deny uses grant_id=0/expiry=0; grant/release
requires nonzero grant_id and matching current coordinator epoch. Deny uses empty
zones; reason is a correlated diagnostic. Envelope supplies robot/boot/session.
No map geometry or mutable planner data rides in this control packet.

T02g creates firmware source discovery and owner package hooks; later navigation
constructs these factories within its subtree. New global activation/wiring needs
contracts ownership, never a private transport bypass.

Goal/zone revisions are nonzero monotonic and immutable per ID; changed content
requires a newer revision. Priority 0..255 orders configured critical-zone policy
(higher first), with deterministic robot-ID tie break; priority never overrides
collision veto, existing valid reservation or localization readiness.
