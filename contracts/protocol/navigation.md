# Navigation v2

Integers are unsigned little-endian; poses are finite IEEE binary64. Struct padding is never transmitted. The authenticated envelope supplies robot, boot and delivery session. Kinds 13/14 remain replay/lifecycle. Kind 12 retains its bytes and cannot command motion.

`Q` (73 bytes): subtype u8, credential[32], request ID[16], runtime instance[16], native link u64. IDs/runtime are nonzero; only INSPECT may use link zero. `E` (43): subtype u8, request ID[16], runtime[16], link u64, native Code u8, Reason u8. A refusal is exactly E with nonzero Code.

`K` (32): operation ID[16], controller generation u64, controller token u64. `Revision` (40): configuration u32, calibration u32, active hash[32].

`S` (336), in order: operation[16], Revision, native reset/odom/sensor u64 each, host origin/odom u64 each, controller/token u64 each, owner/authority u64 each, policy digest[32], anchor ID[16], workspace digest[32], map number u64, selection/manifest/transform-proof digests[32] each, coordinator instance[16], coordinator epoch u64. Every S ID, digest and counter is nonzero. Source equality also includes runtime/link and envelope identity. These generations have distinct meanings.

`P` (32): x/y/yaw binary64, positive speed/tolerance binary32. One through eight vertices. Physical uncertainty and wire rounding are separate bounds, including Euclidean x/y half-ULP, tolerance half-ULP, speed upper half-ULP and yaw half-ULP. Missing evidence refuses execution.

| Kind/subtype | Body after Q | Payload bytes |
| --- | --- | ---: |
| 15/0 bind | operation[16], Revision, reset/host-origin/host-odom/expected-controller/owner u64 each, policy[32], coordinator[16], coordinator-epoch u64, mode u8 | 226 |
| 15/1 anchor | K, Revision, reset/host-origin/host-odom u64 each | 169 |
| 15/2 segment | S, grant[16], index u32, deadline_us u64, count u8, P[count] | 438 + 32N (max 694) |
| 15/3 status; 15/4 cancel | K | 105 |
| 15/5 inspect | empty | 73 |
| 16/0 local start | K, Revision, reset/sensor/host-origin/host-odom/owner/authority/deadline_us u64 each, exclusion-grant[16] | 217 |
| 16/1 status; 16/2 release | K | 105 |
| 17/0 install | S, grant[16], index u32, body digest[32], expires_us u64, zone-count u8, zone IDs[16] each | 470 + 16Z (max 726) |
| 17/1 status; 17/2 release | K, grant[16] | 121 |

Bind modes: path 0, isolated local 1, coordinated local 2. Isolated local requires explicit validated isolation policy and zero coordinator/policy fields. Other modes require policy digest and coordinator. BIND compares expected controller exactly, including initial zero, requires stopped proof, and does not move. Identical retries preserve the original token. INSPECT allocates nothing and proves no readiness.

Segment body SHA-256 covers kind, subtype, Q runtime/link and all bytes after Q. Credentials/request correlation are excluded; identity is compared separately. Grants bind that digest and exact S. Zones are unique, with zero through sixteen entries; even an empty list requires central swept-envelope reservation. Coordinated local grants cover the whole reachable envelope and hash the local-start body with kind 16/subtype 0. They cannot authorize a segment.

Success event subtype is request subtype +128, except INSPECT 15/134. `R` (106): K, original-session u32, phase u8, reason u8, index u32, grant[16], deadline/state-ID/acquired-us u64 each, pose[24]. Inapplicable fields are zero. R reason equals E reason.

| Event | Body after E | Payload bytes |
| --- | --- | ---: |
| 15/128 bound | K, authority/reset/odom/sensor u64 each | 107 |
| 15/129 anchored | K, anchor-ID[16], Revision, reset/odom/sensor/host-origin/host-odom/state-ID/acquired-us u64 each, serialized-ms u32, original STATE[20], pose[24] | 235 |
| 15/130–133; 16/128–131; 17/128–130 | R | 149 |
| 15/134 inspected | controller generation u64, including zero | 51 |

15/133 and 16/131 are unsolicited progress. STATUS query correlation differs from operation ID and may cross delivery sessions for an exact retained robot/boot/runtime/link/K. R.original-session identifies the operation source. Other mutations require the original current source. Stale cancellation cannot stop a successor. Admission is not completion.

Phases: idle 0, bound 1, tracking 2, held 3, complete 4, cancelled 5, local 6. Reasons: none 0, missing-policy 1, stale-scope 2, expired 3, local-blocked 4, deviation 5, takeover 6, partition 7, replaced 8, cancelled 9, stopped 10, missing-anchor 11, grant-mismatch 12, output-full 13, clock 14, conflict 15.

The estimator takes its one-attempt guard and uses one `control::tryCaptureAnchorState` result, including its motor snapshot, original STATE body and acquisition stamp, in the ordinary odometry transition. Anchor capture uses `control::tryCaptureMotorState` with zero wait and returns NOT_READY on motor-lock contention without changing odometry. Periodic estimation retains ordinary blocking `control::captureState` capture. Rejected/duplicate transitions cannot relabel a cached pose. The guard releases before encoding or motor commit. Host integration must ingest this exact embedded sample through its canonical STATE path; a late inadmissible sample requires another anchor.

One binding, anchor, immutable segment, grant and local operation are retained, with eight terminal results and no future queue. Every segment ends stopped, with a deadline at most 350 ms and all tighter evidence bounds. Local execution uses an immutable absolute deadline, at most 60 seconds and configured local policy. Only already committed local-safe exploration may continue ordinary transport loss; reconnect never resumes it. Reset, configuration/sensor/controller/odometry replacement, blocked coverage, deviation, takeover and expiry fence old work. STOP is unconditional.

Optional canonical `policy.navigation` supplies validated relative position/yaw errors (constant, per-second, per-metre), wire errors, braking, response time, anchor age, deviation, endpoint yaw, travel, isolation and finite local duration. The active configuration hash is its policy digest. Missing/unvalidated evidence stays NOT_READY. The canonical document cap remains 4608 bytes.

Bits 6 and 12 require bits 0/1/2/3/11; bit 7 additionally requires 6. Segment execution requires 6 and 7. V1 and feature-off behavior remain unchanged. TX storage remains 8192 bytes, control reserve 4130; the complete incremental adapter allowance is 8192 bytes including owning reply backing.

Host runtime integration must publish a distinct monotonic origin generation within its runtime instance, refusing exhaustion and invalidating prior anchors/plans/grants on replacement. It cannot alias host odometry, reset or connection generations. The protocol codecs do not implement this runtime publication.
