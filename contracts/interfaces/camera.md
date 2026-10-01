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
`subscribe(robot_id:U64)->Subscription[Jpeg]`,
`health(robot_id:U64)->HostCameraHealth`, `async close()->None`.
`CaptureClient` is
`async capture(identity:Identity|LegacyIdentity,url:str,deadline_ns:MonoNs,max_bytes:U32)->Result[Jpeg]`;
`Jpeg(identity:Identity|LegacyIdentity,frame_id:U64,received_ns:MonoNs,
width:U16,height:U16,content:bytes)` is immutable, bounded, complete JPEG data.
The collaborator receives the immutable identity copied from the current
host-authenticated registry association for that request and returns that exact
association in `Jpeg.identity`. Use `LegacyIdentity` when the available public
registry evidence does not expose a negotiated boot identity. Never derive boot,
robot or session identity from a URL, HTTP header, frame counter or uptime.
This metadata records **host association only**: it does not authenticate the
HTTP content or prove that an unauthenticated HTTP responder is that robot.

Exactly one capture task per robot; one cached frame and one latest-only slot per
subscriber (configured client cap). Slow consumers replace whole frames/count
loss, never create another robot request. Request errors/backoff/retry preserve
worker responsiveness. Registry updates supply the current address on
authenticated session replacement; URL is replaceable discovery state, not
physical identity. Capture uses a detached identity/address/generation binding.
Each admitted registry/address replacement allocates a nonzero, monotonically
increasing host-local generation, including replacements whose wire session ID,
identity value or URL repeats. Generations never wrap or get reused; exhaustion
fails closed. Cancel/retire the previous bounded capture before admitting its
replacement so an old request cannot create parallel robot capture work.
Before publishing a completion or updating current health, require the exact
current identity, address and host connection/address generation to match the
request binding. Disconnect and replacement fence all earlier completions and
cached/subscriber frames. A stale disconnect callback must consult the current
registry association and cannot clear, revert or retire its replacement. Wire
session equality alone is not that proof. Host fanout starts only when explicitly
activated; this contract adds no automatic runtime registration or HTTP activity.

`HostCameraHealth` is a distinct camera-owner-local immutable bounded snapshot:
`HostCameraHealth(identity:Identity|LegacyIdentity|None,generation:U64,
state:HostCameraState,inflight:bool,subscribers:U16,frames:U64,failures:U64,
dropped:U64,last_frame_ns:MonoNs|None,next_retry_ns:MonoNs|None,
last_reason:Code|None)`.
`HostCameraState` = idle|capturing|backoff|offline|closed. Its counters describe
host observations (published complete frames, failed capture attempts and locally
discarded/replaced frames), saturate at U64 maximum, and never wrap. Subscriber
and retained-frame counts must stay within configured memory/client limits;
health retains no unbounded history, JPEG bytes, URLs or exception text.
All times are host monotonic nanoseconds; `last_frame_ns` is the latest published
frame's host receipt time, never claimed device acquisition time. Unknown frame
time and absent retry deadline are `None`, not zero or guessed device values.
`last_reason` is a bounded shared `Code` or `None`, never an inferred physical
failure cause. An unknown robot returns offline, generation 0, identity `None`,
inflight false, zero subscribers/counters, absent times and `not_ready` reason.
Generation 0 is reserved for that missing association; known generations remain
host-local and confer no boot continuity. Host health never claims native
`detected`, `powered`, sensor state, device-clock time or thermal safety.

The native `CameraHealth`, `FrameLease`, their identities/timestamps and all other
method signatures above remain unchanged. T20b owns implementation and actual
caller tests: exact capture identity propagation, bounded complete loopback HTTP
JPEGs, replacement and repeated-session fencing, stale disconnects, local-only
health, and default-inert explicit activation through existing runtime ports.

T02g must preserve legacy HTTP/stream endpoints and add the owner-local boot seam;
future health/frame APIs live in camera-owned files. No default camera capability
bit or protocol payload changes before T21b. Independent JPEG delivery replaces
stream policy only in T20a/b, not in the gate.
