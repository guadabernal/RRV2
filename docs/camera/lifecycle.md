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
| CAPTURING | Getting or delivering one driver frame; reset/off are rejected until return. |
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
30 seconds. Busy reset/off requests fail instead of deinitializing borrowed
memory. Existing JPEG and MJPEG paths remain available. Failed sends return the
frame and do not increment the delivered-frame counter.

`lifecycleState()`, `health()`, `online()`, `detected()`, `sensorName()` and
`framesServed()` read individually atomic values; a sequence of these calls is
not a coherent snapshot. The generation-stamped public health/frame lease API
and full bounded shutdown/drain behavior remain T19b's scope. The current
internal one-frame guard is necessary to make the new reset safe; it does not
provide a public lease interface. `/off` can fail while a frame is being sent;
the normal idle timeout still applies after delivery. HTTP control requests on
port 80 serialize with other handlers on that server, including `/capture`.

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
The contracts-owned foundation suite independently pins exact version-1 boot
and route order and retains its explicit legacy mode.
