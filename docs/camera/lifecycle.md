# Recoverable camera lifecycle

`camera::boot()` retains the sensor-detection return value used by application
logging. A failed probe still starts the existing viewer/control server on port
80 and stream server on port 81. Successful detection sleeps the sensor before
HTTP startup. `begin()` and successful server startup are idempotent; neither
repeated boot calls nor sensor recovery recreates a live server or mutex.
The header's `RRV2_CAMERA_LIFECYCLE_VERSION=1` identifies this local behavior,
independently of fleet protocol negotiation.

| State | Meaning and next operation |
|---|---|
| OFF | Driver released. A capture request may initialize it. |
| INITIALIZING | One request owns driver initialization. Other lifecycle operations fail busy. |
| READY | Driver initialized with no frame borrowed. |
| CAPTURING | Getting or delivering one driver frame; reset is rejected and off queues a drain. |
| BACKOFF | Start/capture/heap failure. A capture request may retry after 30 seconds. |
| FAULT | Three consecutive start/heap failures. A capture may retry after five minutes; explicit reset clears this longer penalty. Mutex allocation failure also reports FAULT. |

Failures at uptime zero and across the 32-bit millisecond wrap use elapsed
unsigned subtraction. A failed initialization is deinitialized before recording
its retry timestamp. Fewer than 80,000 free heap bytes prevents initialization.
Counters saturate at three, and each subsequent failed fault retry starts another
five-minute cooldown. Successful initialization clears the start-failure streak.
Capture failure releases the driver and begins a new 30-second backoff.

`GET /health` returns the immutable current reason text. `POST /reset` powers down
an idle driver and clears the longer fault penalty. It never initializes the
sensor itself and never erases the most recent failure timestamp: flooding reset
and capture cannot bypass the minimum 30-second spacing. If boot could not
allocate its mutex, explicit reset retries that allocation at most once per
30 seconds. Busy reset requests fail instead of deinitializing borrowed memory. Explicit
off/pause requests queue shutdown and reject new captures until the frame returns. Existing JPEG and MJPEG paths remain available. Failed sends return the
frame and do not increment the delivered-frame counter.

`capture(deadline_us, FrameLease& out)` transfers one borrowed immutable JPEG
view with a globally nonreused lease ID, sensor generation and separate local
successful-driver-observation counter. The SDK provides no sensor sequence;
`acquisition_id` is explicitly the owner's observation identity. Driver frames
rejected for metadata/deadline still consume an observation ID, while only
admitted leases consume lease IDs. Counters fail closed at exhaustion. A restart
increments generation. `release(id)` returns only the current matching frame;
wrong, old or duplicate IDs cannot free a newer lease. A failed capture leaves
its entire output unchanged. Capture refuses a second outstanding lease, uses
no application payload copies and has no pending capture queue. The successful
recipient alone releases its lease. A busy public release leaves ownership with
the caller, who must retry; HTTP returns through its private serialized path.

Compiled admission limits are VGA (640×480), one outstanding lease, and JPEG
sizes up to 65,536 bytes without PSRAM or 262,144 with PSRAM. Driver configuration
retains one DRAM frame buffer or two PSRAM buffers; this implementation adds no driver
buffer or application JPEG allocation. These are bounded framing checks:
JPEG format, positive bounded dimensions, SOI/EOI markers and payload length.
They do not decode entropy data or prove full JPEG semantic validity. Invalid
metadata releases the entire frame; bytes are never truncated to fit a budget.
Local acquisition microseconds come from the checked driver `timeval`, including
nonnegative seconds, microseconds below one million, overflow and future-time
checks. The optional fleet Stamp stays absent: standalone capture never
fabricates robot, boot, session, configuration or calibration identity.

Deadlines use absolute boot microseconds and admit at most five seconds of
capture budget. They are checked before and after initialization/capture. The
SDK call cannot be preempted by this adapter: an over-deadline returned frame is
returned once and never exposed as success. The driver mutex protects get,
return and shutdown; it is released before HTTP sends, client waits or stream
pacing. Stream continuation also checks its original generation under the
mutex, so a paused stream cannot initialize a replacement sensor session.

`requestOff()` (and HTTP GET/POST `/off`) queues one coalescing shutdown request.
It reports acceptance, not completed power-off; a request during an active SDK
operation can fail busy. Accepted requests reject new captures immediately.
Repeated requests cannot extend the two-second drain budget. `service()` checks
the deadline; release checks it again so a late return is reported even without
an intervening service tick. Timeout reports failed/timeout once and retains the
borrowed frame and driver. Only its eventual correct release permits shutdown.
A later capture can recover after this drain completes. The adapter never frees
memory still used by a stuck client. HTTP shutdown is bounded in admission and
timeout reporting, not a guarantee that an unresponsive SDK/client can be
forcibly reclaimed. Idle shutdown still measures 30 seconds since frame return;
an outstanding frame never triggers idle deinitialization.

`snapshot()` returns one coherent `CameraHealth` value: state, generation,
power/detection, in-flight count, admitted-frame/failure totals, last acquired
time and typed reason. The state vocabulary additionally exposes `stopping` and
`absent`. Snapshot publication copies only fixed atomic 32-bit words inside a
short sequence epoch, with no driver call or wait inside that epoch. Readers
make at most three attempts and never take the driver mutex. On contention,
**failed + generation zero + last_reason busy means unavailable**: callers must
check this marker before interpreting the other zero fields. It is not a
sensor-failure/off observation and does not change lifecycle state or counters.
`frames` counts admitted captures; legacy `framesServed()` counts successful
HTTP deliveries. Legacy `lifecycleState()`, `health()`, `online()`, `detected()`,
`sensorName()` and `framesServed()` remain individually atomic observations.
HTTP control requests on port 80 serialize with that server's `/capture` handler.

The application loop never initializes the sensor during recovery and takes
its camera mutex with zero wait. It handles the existing 30-second idle sleep
and retries only missing HTTP servers at 30-second intervals. Sensor operations
have no network/fleet reset dependency. SDK initialization/capture duration is
not claimed to have a hard deadline; it runs on boot or HTTP tasks, outside the
fleet service loop. The 5 ms standby delay during idle shutdown remains.
`boot()`, `begin()`, `startServer()` and `service()` belong to the single app
setup/loop caller; HTTP tasks use only serialized lifecycle helpers and reset.

Camera-disabled builds expose OFF, no sensor, zero frames, false boot/reset,
and allocate no mutex, driver or HTTP server. No hardware, thermal or live fleet
qualification was performed. Fake SDK allocation accounting and sanitizer tests
prove software admission/cleanup paths, not the behavior of a damaged sensor or
all vendor-driver allocation failures on physical hardware.

Validation is in `host/tests/camera/test_lifecycle.py` and
`lifecycle_harness.cpp`, which compile the actual production translation unit
with AddressSanitizer/UndefinedBehaviorSanitizer. They inject startup/capture,
heap, mutex and either HTTP-server failure, timestamp wrap, driver contention,
borrowed reset/idle, send failure, PSRAM/no-PSRAM and disabled configurations.
The native regression suite independently pins exact version-1 boot
and route order and retains its explicit legacy mode.

`test_buffer_ownership.py` and `buffer_harness.cpp` additionally exercise actual
production code under ASan/UBSan in PSRAM and no-PSRAM modes, plus a ThreadSanitizer
snapshot reader/writer stress run. They test immutable borrowed bytes through
pause, queued off and timeout, stale/double releases across reinit, every stream
send-failure stage, late and invalid metadata, exact byte bounds, counter
exhaustion, unchanged failure output, and bounded snapshot-unavailable handling.
The old lifecycle harness and all its behavior assertions remain unchanged.
