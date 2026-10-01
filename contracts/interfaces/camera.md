# Camera lifecycle, health and latest-frame fanout

Camera owns `include/camera/camera_stream.h`, `src/camera/camera_stream.cpp`,
`rrv2.camera.worker`, and `rrv2.clients.camera`. Existing `camera::begin()->bool`,
`startServer()->void`, `service()->void`, `online()/detected()->bool`,
`framesServed()->u32`, `sensorName()/health()->const char*` are legacy APIs.
Current runtime starts HTTP only after successful begin; T19a changes this policy.
T02g must add **`bool camera::boot()`** to camera header/implementation and route
existing app setup through it. Its gate implementation is exactly
`bool ok=begin(); if (ok) startServer(); return ok;`; T19a can then start control HTTP regardless of
sensor detection entirely within camera ownership. Gate does not enable recovery.
No wire negotiation is needed for local health/recovery/control HTTP.

T19a/b add `CameraHealth camera::snapshot()`,
`protocol::Result camera::capture(uint64_t deadline_us, FrameLease& out)`,
`protocol::Result camera::release(uint64_t lease_id)`,
`Submit camera::requestOff()`. `CameraHealth(state:State,generation:U64,
detected:bool,powered:bool,inflight:U16,frames:U64,failures:U64,
last_frame_us:DeviceUs|None,last_reason:Code|None)`;
`State` = absent|off|starting|ready|capturing|stopping|failed.
`FrameLease(id:U64,generation:U64,acquisition_id:U64,acquired_us:DeviceUs,
stamp:Stamp|None,jpeg:borrowed_bytes,width:U16,height:U16)` belongs to the camera
owner until exactly one release. Native `stamp` uses the existing
`protocol::Optional<protocol::Stamp>`; shared Stamp validity rules are unchanged.
Native capture returns the existing status-bearing `protocol::Result` and writes
the complete caller-owned `FrameLease& out` only on success. Every failure leaves
`out` unchanged; no native `Result<T>` storage or implicit buffer allocation is
introduced.

Local camera capture works before fleet authentication and configuration.
`acquisition_id` is a required nonzero camera-owner-assigned successful capture
observation counter, monotonically increasing within this boot and never reused
or wrapped. It is not a claimed hardware sequence counter: camera_fb_t supplies
a timestamp but no sensor sequence. It is independent of lease ID/generation
and HTTP delivery count. `acquired_us` is required and copied
from the driver's boot-local framebuffer timestamp, converted to microseconds
with checked seconds/microseconds arithmetic. It is acquisition time, not the
HTTP send, lease-return, request, or serialization time. Invalid driver metadata
fails capture rather than fabricating a timestamp.

`stamp` remains absent unless a later explicit owner integration supplies a valid
immutable fleet Stamp. Standalone operation must never invent robot/session/boot
identity, active hash, calibration revision, or an authentication event. If bound,
the Stamp's acquisition ID and acquisition time match the local lease fields;
identity/revision metadata reflects only what that binding actually knows.
Optional Stamp does not relax validity of a present Stamp. T19b owns local lease
metadata and buffer lifetime; this clarification adds no app wiring, fleet
negotiation, or global Stamp variant.
Lease ID/generation prevent stale/double returns. Off/reinit enters stopping,
rejects new leases, waits with a bounded deadline for in-flight releases, and
never deinitializes a driver with borrowed buffers. Failure remains recoverable;
a timeout is reported, never frees memory still used by HTTP.

No HTTP callback holds lifecycle lock while waiting/sending. Camera owner alone
calls driver get/return/deinit. Copying JPEG for host/network ownership requires a
separate reserved buffer and bound; a borrowed lease never survives shutdown.
Maximum JPEG bytes, dimensions, frame buffers, clients and capture deadline come
from validated config/compiled memory. Reject oversized/corrupt JPEG whole; never
truncate it or assume PSRAM. Capture workload and delivery rates are distinct
metrics. Thermal limits remain unmeasured configuration/evidence, not guarantees.

T20b host `create_camera_worker(config,request:CaptureClient)->CameraWorker`;
`update_address(identity:Identity|LegacyIdentity,url:str)->Result[None]`,
`subscribe(robot_id:U64)->Subscription[Jpeg]`, `health(robot_id:U64)->CameraHealth`,
`async close()->None`. `CaptureClient` is
`async capture(url:str,deadline_ns:MonoNs,max_bytes:U32)->Result[Jpeg]`;
`Jpeg(identity,frame_id:U64,received_ns:MonoNs,width:U16,height:U16,
content:bytes)` immutable bounded complete JPEG. Exactly one capture task per
robot; one cached frame and one latest-only slot per subscriber (configured
client cap). Slow consumers replace whole frames/count loss, never create another
robot request. Request errors/backoff/retry preserve worker responsiveness and
address generation fencing. Registry updates current address on authenticated
session replacement; obsolete cleanup cannot revert it. URL is discovery state,
not physical identity. Host fanout starts only when explicitly activated.

T02g must preserve legacy HTTP/stream endpoints and add the owner-local boot seam;
future health/frame APIs live in camera-owned files. No default camera capability
bit or protocol payload changes before T21b. Independent JPEG delivery replaces
stream policy only in T20a/b, not in the gate.
