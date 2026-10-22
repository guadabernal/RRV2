# Host navigation evidence and operations

Start the service with an explicit host evidence file and a v2 protocol mode.
`--navigation-evidence PATH` enables host path and reservation negotiation. The
legacy default is unchanged. The evidence file supplies the existing source-bound
Timing owner. It does not create a second device clock.

Run one persistent headless server with an explicit workspace and a trusted local
control socket. Create the socket directory with mode 0700. Supply actual timing
and robot coverage evidence in the initial policy, with an empty `maps` list.
The workspace JSON uses the existing `Workspace`, `Source` and `Alignment`
fields. Sources name a capture directory, capture identity and decimal watermark.
Alignments name a robot, source frame, target frame, SE(2) pose and authority.

```sh
python -m rrv2.runtime.launcher --headless --protocol require-v2 \
  --config configs/public-profile.json --capture-dir data/capture \
  --navigation-evidence data/physical-policy.json \
  --navigation-workspace data/workspace.json \
  --navigation-socket data/local/navigation.sock
python -m rrv2.runtime.navigation_supervisor --socket data/local/navigation.sock status
python -m rrv2.runtime.navigation_supervisor --socket data/local/navigation.sock reload \
  --evidence data/enrollment.json --expected EXACT_TARGET_TOKEN
python -m rrv2.runtime.navigation_supervisor --socket data/local/navigation.sock reenroll_unchanged \
  --evidence data/enrollment.json --expected NEW_EXACT_TARGET_TOKEN
```

Use the `ok.target.token` returned by `status` as the exact expected token.
The result includes current map/source facts, required historical transforms and
posteriors, live Identity/OriginScope values, missing evidence and policy expiry.
Status does not assert that physical bounds have been validated. Supply the
calibrated bounds and references independently in the evidence file. The shown
paths are operator-supplied inputs, not bundled calibration files.

The socket uses a four-byte big-endian JSON length with a 65,536-byte limit,
four concurrent connections and a two-second request deadline. Each evidence request
owns one subprocess for file access and parsing, with a 1.75-second work deadline
including process creation, and the remaining request budget reserved for kill/reap
and reply. Cancellation waits for observed child exit and closed pipes. An OS-level
spawn or reap stall can delay final settlement. Nonregular
files are rejected before open and checked again after nonblocking open. Timeout,
cancellation and close retire the reader and revoke its pending evidence. Policy
publication rechecks the current target on the FleetServer loop; superseded
requests cannot publish. The directory
must belong to the process user and exclude group/other access. The public
client API has no enrollment command. All commands act on the same running
FleetServer. A restarted server has a different live origin.

An occupancy-only successor requires a new explicit `reenroll_unchanged` command.
It accepts the previous complete evidence file and the new token only while the
original physical applicability, configuration, live origin, transforms, graph
nodes and posteriors remain unchanged. Source watermarks and occupancy may advance.
It preserves physical bounds, references and expiry, then binds the new exact map
and source facts. Save its `ok.evidence` object as canonical JSON using sorted keys
and separators `(',', ':')` for the next re-enrollment. Old operations remain held.
Changed applicability requires new evidence through `reload`. Invalid replacement
files revoke navigation evidence. Timing bounds must match the running owner.

The file is a JSON object of at most 65,536 bytes with exactly these fields.

- `version` is integer `2`. `status` is `validated`. `reference` identifies the
  calibration record. `expires_utc_ns` is a decimal uint64 string, at most 31 days
  ahead at load. The owner converts this expiry once into its monotonic domain.
- `timing` has `min_rate` and `max_rate` as integer numerator/denominator arrays
  in host nanoseconds per native microsecond. `horizon_ns`, `quantization_us`,
  `capture_uncertainty_us`, and `scheduling_margin_ns` are decimal uint64 strings.
- `robots` contains at most 16 records. Each has decimal `robot_id`, exact
  `revision` with `config_epoch`, `calibration_revision`, and hexadecimal
  `active_hash`, and a `coverage` object. Coverage contains `beam_radius_m`,
  `range_margin_m`, `position_error_m`, `yaw_error_rad`, and decimal `max_age_ns`.
  The radius is an evidenced free-volume radius around each calibrated projected
  beam, a finite cylinder from the sensor origin to the range-trimmed endpoint.
  It is not the nominal field of view or a capsule with rounded end extensions.
  Hard pose/transform uncertainty and the cell circumradius erode both the
  cylinder radius and its two axial ends. Range margin additionally shortens
  the far endpoint. Missing coverage calibration refuses motion.
- `maps` contains at most 64 certificates. Each has `workspace`, hexadecimal
  `revision_digest`, `source_frame`, `target_frame`, `pose` with `x_m`, `y_m`,
  `yaw_rad`, a full 3 by 3 `covariance`, separate `position_error_m` and
  `yaw_error_rad` hard bounds, and a calibration `reference`. The digest names
  the exact map revision. For graph maps, node certificates must match the real
  graph result and its posterior covariance. A live odometry certificate must
  identify the current mapping owner's source frame. Each certificate has a
  `source` descriptor. An alignment names `kind: "alignment"` and its frame in
  `key`. A graph source names `kind: "graph"`, the node `key`, and hexadecimal
  `node_revision`. A live source names `kind: "live"`, its frame `key`, exact
  `identity`, and full `origin` with runtime instance, connection generation,
  host origin generation, host odom epoch, native reset epoch and full revision.
  uint64 identity and origin values are decimal strings. Frame names alone
  cannot authorize a live source. Re-enrollment adds an `enrollment` object with
  the previous policy digest and exact target token.

Covariance describes a probabilistic model. The hard bounds require independent
calibration evidence and are not computed as a multiple of standard deviation.
Changing the canonical configuration, source, map, or transform invalidates the
captured operation. Expired evidence refuses new segments. Synthetic test files
identify their bounds as synthetic and establish only software behavior.

`Client.navigation_readiness(robot_id)` returns `source`, `ready`, `reason`,
`map`, `context` and `mapped_pose`. The mapped pose comes from the exact ready
canonical estimate and live certificate. Its `pose`, map `frame`, original
`stamp`, canonical `identity`, evaluation time, acquisition-age upper bound,
receipt age and validity deadline retain original acquisition and receipt anchors.
All uint64 values are decimal strings. Reads never refresh the sample.

`Client.navigate(robot_id, operation_id, expected_source, goal,
expected_context=context)` binds a relative goal to that same estimate and exact
map, certificate, policy, configuration and source. Compute forward displacement
as `(x + d*cos(yaw), y + d*sin(yaw), yaw)` from `mapped_pose.pose`. Send its
`context` unchanged. A newer STATE or expired anchor yields a retained held/STALE
outcome before search. A client can read again under a new operation ID before
any possible send. Retries after possible send retain the original ID and body.
Existing absolute-goal callers may omit `expected_context`.

An operation ID is 32 lowercase hexadecimal characters. Repeating identical input
returns the retained operation; changed input under that ID conflicts. Status uses
`Client.navigation_status` with an independent query ID. Cancellation names the
robot and operation. STOP remains the unconditional operator action. Readiness
never grants a swept corridor or native motion permission.

The public result distinguishes planning, waiting, tracking, held, failed, completed,
cancelled, and ambiguous outcomes. A historical route is a proposal. Each native
segment still requires current swept coverage, stopping space, source timing,
coordinator permission, and native safety. Native completion must include fresh
stopped endpoint evidence with the exact sent segment index, grant and deadline.
Missing original receipt or completion delivered after the segment permission
expires cannot complete the segment. Current ToF coverage requires a ready pose
at acquisition, or two ready interpolation brackets. A later ready STATE cannot
repair uncertain acquisition brackets. Historical mapping keeps its existing
interpolation policy. Held operations do not restart after reconnection,
manual takeover, or evidence replacement.

An admitted manual acquisition permanently retires the captured navigation
operation before any native acquisition wait, even if acquisition later fails.
Release and old operation-ID replay cannot resume it. New navigation and public
assignment exclude manual owners and retained Authority work, including providers
still active after a logical timeout. Readiness reports `ready=false` and
`reason=busy` without a context or mapped pose until that Authority work settles
and the manual grant is released. Occupancy observation remains active.

Retirement cancels the reservation without removing occupied cells or its motion
horizon. The original native request, source, key and possible-send history remain
owned until provider settlement. Concurrent cancellation and close join that
settlement. Close refuses new admissions immediately. Captured CANCEL may proceed
during close after the original provider finishes. The half-second reply wait
starts after the transport send, whose configured write budgets still apply.
Confirmed takeover cancellation reports held/manual_takeover/STALE. Lost CANCEL
or an unavailable original source remains ambiguous. Retry `navigation_cancel`
with the original operation ID to reconcile. Retired status reads do not send
STATUS or restore motion permission. Fresh navigation requires a new operation ID
after manual release and confirmed settlement.

Each segment retains one coordinator intent while waiting, with a fixed maximum
300 ms reservation deadline. Polls refresh original source-bound STATE evidence
and preserve the coordinator's waiting order. Existing authorizations accept
moving occupancy and retain the union of occupied cells. Initial or replaced
authorizations still require stopped evidence. Missing, stale or disconnected
peers never release their occupied region.

A reservation does not grant native motion. After reservation, the selected robot
must supply a fresh anchor, current coverage and stopped evidence within the
original deadline. Changed swept cells must fit the reserved envelope. Assignment
of each native grant and segment rechecks source, map, coordinator permission and
stopped evidence. Waiting counts as active for duplicate admission, cancellation
and shutdown. A terminal hold or expiry requires a new explicit operation.

The integration is under software verification. No physical qualification follows
from an accepted calibration file or a successful synthetic test.
