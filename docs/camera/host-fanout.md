# Host camera fanout

T20b implementation is in progress. The default runtime factory still starts no
camera work. Capture collaborator/host-health clarification REQ-T20b-1 is pending;
activation, registry binding, retry worker and viewer are not implemented in this
checkpoint. This document describes only the completed independent primitives.

`rrv2.camera.frames.Jpeg` is a frozen, slotted value with the already-declared
identity/frame ID/host receipt time/dimensions/immutable bytes fields. It accepts
an existing `Identity` or `LegacyIdentity`; nothing in a JPEG or HTTP header can
construct or authenticate device identity. Frame IDs are nonzero unsigned64;
host receipt time is unsigned64 host monotonic time, never device acquisition time.

`http_body.read_response` reads one independently framed response under one
absolute host monotonic deadline (at most five seconds). Its caller must configure
the StreamReader with the 8192-byte header limit and close the connection after
this response. It accepts HTTP/1.0 or 1.1 status200, exact `image/jpeg`, one
Content-Length, and one unsigned nonzero X-Camera-Frame-Id. Header names and values
are bounded ASCII; duplicate headers, transfer/content encoding, redirects,
unsupported content types and incomplete bodies fail as whole responses. The
maximum declared body is checked before the body read; the hard ceiling is262144
bytes and a caller can choose a lower ceiling. Cancellation propagates to the
caller; no partial image or arbitrary exception text is returned. The future
connection owner must close the socket on every outcome and enforce its own
bounded stream/connection count; this parser does not open sockets.

JPEG validation checks bounded baseline8-bit marker/segment framing, SOF
dimensions (at most640×480, matching current firmware), scan presence and a final
EOI with no trailing bytes. It rejects truncated segments, nonbaseline/progressive
images and mismatched dimensions. This is **structural framing validation**, not
entropy decoding or a claim about image quality. A display decoder remains
responsible for accepting a decodable image before replacing its last good view.
There is no new image-library dependency in these primitives.

`fanout.LatestFrames` owns one cache plus at most16 latest-only subscriber slots
(default8). Publishing shares one immutable whole frame; replacing an unread
slot increments that subscriber's and the store's saturating unsigned64 loss
counts. There is no frame queue, subscriber callback, capture task or socket.
Admission at the cap returns a closed subscription whose `next` reports `full`.
`Subscription.next(deadline_ns)` permits one waiter, reports `busy` for a second,
and wakes with `closed` on idempotent close. Cancellation releases the waiter.
Clearing an address generation clears cache and pending slots; an already-woken
waiter rechecks state and cannot return an old frame or an empty successful value.

Conservative retained payload charge is `(max_clients + 1) * max_bytes` per
store, even when cache/slots share byte objects. Metadata is also bounded: one
store, one subscriber set capped at16, and one slotted Jpeg/value plus Event and
at most one waiter per subscriber; there is no history container. The owning
worker will additionally cap stores/robots and active requests. Values already
returned by `next` are caller-owned: callers must release their own old frames;
the service cannot bound arbitrary memory retained by external consumers.

These host checks establish neither HTTP authentication nor physical recovery,
radio performance, sensor power state, or thermal safety. Q007 remains relevant:
standalone camera frame IDs are boot-local and contain no authenticated boot ID.
Do not infer a device reboot identity from a sequence reset or clock change.
