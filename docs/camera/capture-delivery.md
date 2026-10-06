# Independent JPEG delivery

`GET /capture` returns one complete `image/jpeg` response, with HTTPD's exact
Content-Length and no-store caching. The firmware keeps one borrowed driver
frame through the send and returns it exactly once on success, disconnect or
failure. No application JPEG copy or pending capture queue is allocated. Firmware
admission shares one active delivery slot across capture and legacy MJPEG.
A concurrent/too-early request gets 429 with Retry-After: 1; other unavailable,
invalid, stale or failed captures fail the request. Fleet sockets, authority and
reconnect state are not touched by camera failures.

The shipped page uses independent captures. It reads at most the declared body
length (capped at 262,144 bytes), validates complete JPEG framing, asks the browser
to decode, then replaces the displayed image atomically. Interrupted, oversized,
invalid or undecodable responses retain the last complete image. There is one
capture request at a time, one displayed URL and at most one replacement URL;
obsolete URLs are revoked. Pause/page exit aborts the request and fences late
completion before requesting sensor shutdown. Pause reports a request, not a
physical power-off guarantee. Four short retry delays are 1, 2, 4, 4 seconds;
after five consecutive failures the page probes once every 30 seconds, with one
request and no backlog. The failure counter saturates at five. A successful
complete frame resets the streak and restores normal pacing. This bounded-rate
probe continues through the sensor lifecycle's 30-second or five-minute recovery
cooldown without requiring Play. Pause/page exit cancels it. Play starts a fresh
retry/identity window.
The last complete image remains visible on pause. A device reboot may restart
local IDs; press Play to reset the page's local freshness window.

Headers use unsigned decimal integers, with exact 64-bit parsing in the page:

| Header | Meaning |
|---|---|
| X-Camera-Frame-Id | Nonreused local driver-observation acquisition ID within this boot, not a hardware sensor sequence or fleet identity. |
| X-Camera-Generation | Driver initialization generation. |
| X-Camera-Acquired-Us | Checked SDK framebuffer timestamp, in device boot microseconds. |
| X-Camera-Deadline-Us | Absolute device deadline established before sensor acquisition. |
| X-Camera-Interval-Ms | Current 500 or 1,000 ms delivery interval. |
| X-Camera-Timeout-Ms | Request's configured 500–5,000 ms budget; default 2,000. |

The six header values have separate caller-owned storage through the actual
send because HTTPD borrows header pointers. Together with Content-Disposition
and Cache-Control they use its default eight custom response-header slots.
The device timestamp cannot be compared to the browser clock. The page applies
the relative budget from its own request start, initially capped at five seconds.
It bounds body reading/decode wait with cancellation and suppresses late display.
The browser's event loop/network/decoder may finish later than a requested timer;
this is not a hard real-time deadline.

Firmware accepts a frame only if its timestamp is at most one second old and
strictly newer than the previous frame admitted for delivery. Even a subsequently
failed send consumes that freshness position. At most one stale buffer is returned
and retried, within the original request deadline and driver generation; two stale
observations fail. This is bounded latest-frame delivery, not a promise that a
continuous sensor generated no intermediate frames. The existing capture checks
reject oversized frames, invalid metadata and JPEG SOI/EOI framing; they do not
perform a full JPEG decode. A failed or partial HTTP body is never resumed or
retried in that response. A later independent request can recover with a fresh
frame and its own budget.

`configureDelivery(DeliveryConfig)` is a camera-owner-local API. It accepts max_fps
1 or 2, request_timeout_ms 500–5,000, and optional single_buffer/on_demand settings.
On-demand requires single-buffer. Configuration changes require the driver off,
no borrowed frame/drain and no active delivery. Invalid/busy requests do not mutate
configuration. There is no fleet configuration activation or new schema in this
implementation. Default rate is 2 fps. Three consecutive failed requests or requests lasting
at least 400 ms reduce it to 1 fps; five consecutive faster successes restore the
configured maximum. Pacing measures starts, applies across both endpoints, has no
accumulated tokens/bursts, and does not delay the lifecycle's exact sensor-backoff
retry boundary when the sensor itself remains unavailable. Browser retries remain
bounded in rate and memory through long sensor recovery: cooldown probes continue
until success or explicit Pause/page exit.

`deliverySnapshot(DeliveryStats&)` copies coherent counters under a zero-wait
mutex acquisition, leaving output unchanged on busy/unsupported/not-ready.
Counters saturate at UINT64_MAX: completed SDK sends, failures, rate rejections,
stale discarded frames and deadline overruns. The interval and active flag are
copied in the same snapshot. Counts describe the local SDK/adapter observation,
not proof that a remote browser displayed a frame.

Both HTTP servers have a two-second SDK send-wait timeout. Absolute deadlines
are checked before/after capture and before each body/chunk start; the adapter
cannot preempt an already running SDK call. A returned-late capture is rejected
and returned once. A complete SDK-successful send that finishes late is still
counted served/completed, with a separate late_requests increment and pressure
feedback: already accepted bytes cannot be retracted. Partial/failed sends count
failed and not served. Legacy `/stream` remains available at the same adaptive
rate, ends after a failed/late frame, and never starts another chunk/frame once
the deadline is observed. No lifecycle mutex is held across HTTP waits/sends.
The prior queued-off drain and idle-since-return rules remain unchanged.

Default allocation stays two PSRAM driver buffers or one DRAM buffer with
CAMERA_GRAB_LATEST. Optional single_buffer selects one buffer and
CAMERA_GRAB_WHEN_EMPTY. Optional on_demand also deinitializes after each attempt,
only after any borrowed frame returns; the next admitted request initializes
again. Tests verify configuration and exact ordering in DRAM/PSRAM fakes. These
modes trade buffering/continuous acquisition for initialization latency and may
increase request latency or reduce useful throughput. SDK/frame timing, sensor
power, image quality, temperature and reconnect behavior need physical evidence.
Lower HTTP delivery rate alone does not establish lower capture workload or heat.
Defaults are retained until such evaluation; this implementation makes no thermal claim.

`host/tests/camera/test_capture_delivery.py` compiles the real source with
ASan/UBSan SDK fakes and runs the actual embedded page script with Node.js. The
fake HTTP server borrows header values until send, and every send asserts the
lifecycle mutex is released. The page harness models complete, partial, failed,
slow and cancelled response/decode paths; it is not a physical browser/sensor
qualification. Node absence fails clearly instead of skipping coverage. The
author used `/opt/homebrew/bin/node` v26.5.0; reproducible CI provisioning belongs
in the maintenance handoff.
