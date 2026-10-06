# Host camera fanout and viewer

The camera service adds an explicitly activated camera service to the existing fleet runtime.
The default factory remains inert: no camera subscription, task, HTTP listener or
robot request. Enable it when launching your configured host with
`RRV2_CAMERA_FANOUT=1`, then open `http://127.0.0.1:8081/`. The installed entry point
is `rrv2-fleet`; source checkouts can use `python host/fleet_server.py`. Keep using
the existing separately provisioned fleet credentials and host configuration.
This change adds no product dependency and performs no motion/sensor commands.
With the host package available, `python -m rrv2.clients.camera --port 8081`
explicitly opens that local page in the default browser. Importing the client
does not open a browser. The camera service owns HTTP serving and the page asset;
domain modules never import the browser client.

`RRV2_CAMERA_VIEWER_PORT` optionally changes the local viewer port (0 chooses an
OS-assigned port exposed through `RuntimeService.viewer.address`). It always binds
127.0.0.1; there is no external-bind option. `RRV2_CAMERA_CAPTURE_PORT` changes the
robot capture port, default80. It applies to current registry IPs and always uses
`/capture`, not the legacy port81 MJPEG stream. Invalid enabled options fail startup
with fixed messages and partial-start cleanup. `RRV2_CAMERA_FANOUT` accepts exactly
0 or1. These are host-local options, not device configuration activation.

The runtime admits robots that advertise the shared compiled-camera capability,
or whose existing profile explicitly has a camera URL for older firmware. It
uses the **current authenticated registry peer IP**, never that profile's old IP,
URL credentials, hostname, or stream path. An active bound device configuration
that disables camera suppresses admission. Current public runtime snapshots do
not expose negotiated boot identity, so this adapter truthfully passes
`LegacyIdentity(robot_id, session_id)`. A direct worker caller with an established
`Identity` can pass it without losing it. Neither path claims that the separate,
unauthenticated camera HTTP content is authenticated by the registry connection.

## Capture ownership and recovery

`create_camera_worker(CameraConfig, CaptureClient)` creates an inert manager.
`update_address(identity, url)` admits one serial loop per robot on the owning
asyncio event loop. No HTTP capture starts without a subscriber. The default
completion-based interval is1000ms (1fps); explicit `CameraConfig` permits500–1000ms
and a500–5000ms request deadline (default2000). The default body cap is262144 bytes,
client cap8, and retained robot cap16; hard limits are262144,16,16 respectively.
The robot inventory is bounded for the service lifetime: new IDs at capacity
return `full`; existing associations may reconnect. No unbounded offline history
or unsafe eviction of a subscribed robot is performed.

The loop starts one independent HTTP request, publishes only a complete checked
JPEG, and waits before starting another. Eight viewers share that request and
immutable frame; a slow consumer does not initiate additional robot work. With no
subscribers, the loop becomes idle after retiring any current bounded request.
Failures retry after1,2,4,8, then30 seconds indefinitely while demand remains.
One successful frame resets the failure streak. There are no catch-up bursts,
queued capture requests, or automatic physical reset commands. Retry/error state
is independent per robot; slow camera I/O does not await on a fleet callback.

Every admitted registry registration/address replacement allocates a nonreused
host-local generation, even if identity, wire session ID, address and receipt
timestamp repeat. The runtime relies on inline ordered registry publication and
rechecks the current snapshot; timestamps are not generation tokens. Old
`connected=False` callbacks cannot retire a currently connected replacement.
Over-cap or unreadable registry evidence invalidates existing associations and
clears pending frames instead of continuing against a stale address.

Replacement/disconnect clears cache/subscriber slots and cancels the old capture
inside the same loop. The replacement cannot start until that coroutine retires;
pre-start cancellation and repeated no-yield updates are handled too. Publication
requires the same captured identity/address/generation binding and an increasing
local camera frame ID. Old completions cannot change current health or publish.
The concrete HTTP client aborts its socket on every success/error/cancellation.
This bounds host ownership; it cannot preempt robot SDK work already executing or
retract bytes already accepted by a viewer's socket. Custom CaptureClient adapters
must honor deadlines and cooperative cancellation; arbitrary noncooperative
collaborators cannot be forcibly preempted by asyncio.

## Bounded framing and storage

The HTTP client accepts numeric IPv4/IPv6 HTTP addresses only, no DNS, userinfo,
redirects, query or alternate paths. One absolute deadline covers connect, write,
headers and body. Header limit is8192 bytes; body Content-Length is checked before
reading. Status200, exact `image/jpeg`, one Content-Length and one nonzero unsigned64
X-Camera-Frame-Id are required. Duplicate headers, transfer/content encoding,
unsupported content types and incomplete bodies fail whole. Untrusted response
headers cannot introduce a device identity, acquisition clock or physical status.

JPEG validation checks bounded baseline8-bit marker/segment structure, scan
presence, dimensions at most640×480 (current firmware limits), and a final EOI
without trailing bytes. It rejects truncated, progressive/nonbaseline and
mismatched-dimension images. This is **structural framing validation**, not entropy
decoding or a claim about image quality. The browser decodes before replacing its
last good display. `Jpeg` is a frozen, slotted value holding exact immutable bytes,
association identity, nonzero frame ID and host receipt timestamp.

`LatestFrames` retains one cache and one latest-only slot per admitted subscriber.
Unread slots are replaced whole and counted as loss; clearing a binding counts
locally discarded cache/slots too. All frame/failure/loss counters saturate at
unsigned64 maximum. `Subscription.next(deadline_ns)` allows one waiter; a second
reports `busy`. Cap rejection produces a subscription reporting `full`. Timeout,
cancellation and idempotent close release waiter ownership. A cleared,
already-woken slot is rechecked; it cannot return an old frame or `Ok(None)`.

The conservative retained payload bound is
`max_robots × (max_clients + 1) × max_bytes`, including shared payloads multiple
times. Metadata is also bounded: at most16 robot records/loops,16 slots and one
waiter per robot subscriber, with no history container. Each active capture adds
one bounded body/parser value and bounded stream buffering. The viewer admits at
most16 connections total; each may hold one immutable frame and a16KiB write
chunk while waiting for its socket. Its HTTP header buffer is8192 bytes and total
request deadline5 seconds. Stream/OS buffer overhead and display decoding are
additional to payload accounting; this is not an exact process-RSS promise.
Values already returned to external subscribers are caller-owned; callers must
release their own old frames.

## Viewer and health

The read-only loopback viewer serves `/`, `/robots` and `/frame/<robot-key>`.
Frame polling uses a host generation/frame cursor so a cached duplicate does not
replace the display. The page has one active poll chain, one retry timer, a6-second
body/decode deadline, a262144-byte body cap and one pending decoded image. Robot
selection, Pause and Play fence old callbacks with a local page epoch. Interrupted
or undecodable images preserve the last good display. Retry intervals are
1,2,4,8,30 seconds, then bounded30-second probes until success or Pause; tests
execute the actual page through a five-minute outage. Closed viewer sockets
release subscriptions by the bounded4-second frame wait at latest; service close
cancels and awaits them immediately. Host/Origin checks, no CORS, a restrictive
content policy and no-store responses keep this interface loopback-only and
read-only; it is not a general authenticated fleet client API.

A random `X-Host-Viewer-Instance` identifies only this local viewer lifetime.
A page can reset its **host** cursor after a host restart without treating that
value as a robot boot identifier. A frame response must match the roster's viewer
instance. Authenticated registry reconnect similarly starts a new host association
window. A remaining limitation: standalone camera headers contain no truthful device boot
identity; a frame counter reset alone never proves reboot or continuity. The
existing standalone device page and its documented limitation are unchanged.

`HostCameraHealth` is an immutable owner-local snapshot containing association,
generation, idle/capturing/backoff/offline/closed state, in-flight/subscriber counts,
saturating frame/failure/loss counts, host receipt/retry times and a fixed shared
reason code. It holds no URL, JPEG history or exception text. Unknown robot is
offline/generation0/identityNone/not_ready with absent timestamps. It never claims
sensor detection, powered state, device-clock acquisition time, thermal safety,
or a physical failure cause.

Synthetic tests exercise actual authenticated runtime startup through capture
and multiple loopback viewers, registry replacement/disconnect, bounded parser
faults, independent retry, generation exhaustion, churn, shutdown and the actual
page's recovery logic. This establishes software behavior only; radio reliability,
physical camera recovery and thermal qualification still require human evidence.
