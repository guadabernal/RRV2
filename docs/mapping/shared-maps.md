# Historical shared maps

Optional [bounded pose graphs](pose-graphs.md) register exact submap evidence
and publish corrected maps through this same owner.

`FleetServer(..., shared_workspace=workspace)` binds one explicitly registered
workspace to the authenticated API and navigation's `MapQueryPort`. Omitting it
preserves the existing per-robot query binding. Registration is a server-side
Python operation. Clients cannot supply filesystem paths.

`rrv2.mapping.shared_values.Workspace` contains a workspace name and directory,
`Source` tuples, supplied `Alignment` tuples, a named frame, and grid bounds.
Each source identifies its directory, persisted capture identity, and committed
watermark. An alignment names the robot, source frame, target frame, SE(2) pose,
and authority. Its pose maps source coordinates into the target frame.
Relative frames support display without asserting world alignment.

Every external source must be cleanly sealed. A build records its directory and
database identities, capture, epoch, mutation counter and verified raw maximum,
including sources with no historical bundle references. The current recorder's
source instead uses its certified Prefix. Append-only Prefix advance preserves
existing membership; epoch or mutation changes revoke it. Missing legacy facts,
ambiguous paths and dependencies outside the selected sources cannot authorize
external reads or publication.

```python
from rrv2.mapping.shared_values import Alignment, Source, Workspace

workspace = Workspace(
    "study", workspace_directory,
    (Source("first", capture_directory, capture_identity, committed_watermark),),
    (Alignment(1, "odom/r1", "relative/study", (0., 0., 0.), "operator"),),
    "relative/study")
```

Use genuine recorded poses. Missing pose or alignment leaves evidence
unprojected. Automatic registration, graph optimization, native outage pose
reconstruction, and current navigation readiness require their separate owners.
This implementation always returns historical readiness with `available=True`,
`ready=False`, and `age_ms=4294967295` after publication. New receipt or replay
time never makes historical data fresh.

## Evidence and publication

The worker reads every selected observation through the frozen watermarks.
A physical observation ID contributes at most once across captures. Different
immutable content quarantines that ID as `conflict`. Different recorded pose,
frame, gap metadata, or geometry with equal immutable content quarantines it as
`projection_conflict`. Neither case silently chooses one source.

Canonical replay records actual mapper integration and pending replacement,
keyframe skip, pose-settle discard, frozen, missing-pose, and rejection outcomes.
State and IMU records do not vote occupancy. Pending ToF records retain their
identity through seal. Saturated cells still retain exact physical membership.
The worker reprojects integrated rays in physical-key order with float64 sums,
clamps log odds to [-8, 8], and encodes unknown cells as 255. Occupied/free
conflict remains blocked in diagnostic cost output.

Changing an alignment or source selection builds a complete replacement.
Old cells are never subtracted from a clipped grid. `shared_maps.notice(name,
watermark)` coalesces append-only changes behind a frozen build. That build
publishes before its successor starts. Use `retracted=True` when previously
selected evidence becomes invalid. Retractions immediately revoke cached
results and fence in-flight publication. `select(workspace)` also fences changed
selection, transforms, and decreasing watermarks.

Membership streams in checked pages through the existing sole durable writer.
Repeated page commits repair derived indexes from verified canonical bytes.
Corrupt canonical files still fail the write. Revision commits authenticate
every page, its order, and the total membership count before advancing the head.
Exact revision retries verify durable support without moving a newer head backward.
The writer commits all transforms, grid bytes, source watermarks, membership
page references, capture completeness and loss counts, and diagnostics with one
head transaction. The service publishes
only after its durable receipt. `storage.shared.read_membership(directory,
revision)` yields validated pages. Explicit workspace startup checks the newest
two stored revisions, including candidates with unavailable chunks. Each candidate
must contain a typed shared revision whose workspace, number, and digest match
the retained index. Malformed records are skipped within that same two-candidate
limit. Graph records require a validated snapshot, matching successful result and
complete poses, a 32-byte plan digest, and a bounded source prefix. The plan digest
identifies the original request and may differ from the current requested plan.
Explicit historical support prefixes remain valid after observations are appended.
Before publishing either, it rechecks eight physical
memberships per worker turn against the registered sources. Stored watermarks
prove original contribution membership. Current selected watermarks bound
same-key conflict checks, including records appended to another selected capture
after the stored watermark. Identical and unrelated additions preserve eligible
historical revisions. Explicit older selection bounds exclude later event rows,
but retained conflicts on included rows remain authoritative even when their
arrival did not advance an observation watermark.
Chunk reads reject invalid stored lengths before opening a file. Decompression
and decoded-container failures make a page unavailable. Retained validation
continues to later authenticated pages for contradictions, while strict recovery
still requires complete membership.
An invalid head cannot become a fallback. Recovery
remains unavailable until an eligible complete revision is checked or rebuilt.
It restores no live origin or motion permission.

Publication install, matching-edge retries and recovery each obtain fresh source
proof. The writer reconciles any changed workspace footprint in separate bounded
requests before revision lookup. Committed cleanup retains the original receipt.
The current shared algorithm is `rrv2-shared-rays-2`, paired with Submaps version
3 and independent sensor keyframes. Older publications require raw reconstruction;
recovery preserves the durable revision serial. Unsupported checkpoints remain
audit data and are never retagged as current reconstruction.

## Bounds and failure behavior

The default policy admits 16 sources, 16 robots, 64 named alignments, and a grid
of at most 512 by 512 cells at 0.01 through 1 m resolution. One child owns source
reads, scratch reconstruction, projection, cost calculation, and rendering.
Starting and retiring children count until their exit is observed.

Complete historical/shared writer requests and dedicated source-authority phases
each permit at most 32 counted events, including acquisition, failure cleanup and
release. These authority phases are separate from the content bounds below.
External content uses one short source connection under continuously held leases.
Source connections, transactions and statements close before each request returns.
Decoded membership and source pages may span content turns within the bounds below.

Source pages hold at most 128 records and 1 MiB of encoded input. The canonical
ledger and rays use a 64 MiB scratch SQLite file with a 2 MiB page cache.
Replay processes eight records per turn and projection processes sixteen.
Geometry admits at most three sensors with 64 zones each. Membership pages
hold at most 128 rows and 256 KiB, with at most 4,096 page references per
revision. The 2,048-observation limit applies only to a local submap before
seal, never to lifetime workspace history.

The child retains two published revisions and one candidate. The parent keeps
two revisions, at most 16 query misses, and at most 64 cached results totaling
16 MiB. IPC uses the existing 4 MiB frame bound and one shared child job.
The writer keeps its existing 256-job and 4 MiB queue. Workspace history,
staged pages, orphan files, and active scratch count against the recorder's
configured disk quota. The sole writer grants scratch capacity before the child
opens its ledger. The grant is at most half the remaining capacity after a
256 KiB reserve and existing files, rounded down to 4 KiB pages. The independent
64 MiB scratch ceiling still applies. Durable writes charge the full grant until
the child has closed its old build and requests the next grant. Admission also
reserves SQLite main-file, WAL, and shared-memory growth. A pinned WAL prevents
further workspace writes until it can be checkpointed. Failed scratch, page, or
disk admission reports an error through
`shared_maps.inventory` and preserves the last published revision. It never
publishes a truncated prefix. History is not automatically deleted.

Worker turns have a 2 s watchdog and builds have a 60 s watchdog. Up to three
failures per 60 s trigger bounded restart backoff. Shutdown waits for observed
shared-child settlement alongside the mapper children, then drains the writer.
These are software policy limits, not measured radio or motion guarantees.

## Queries

`RemoteClient.map_readiness(robot)`, `occupancy(robot, Query(...))`,
`cost(robot, CostQuery(..., historical=True))`, and `tile(robot, TileRequest(...))`
use the same registered port. Cache misses return `NOT_READY`; full admission
returns `FULL`. Retry the exact request. Evicted revisions return `STALE`.
Synchronous port callbacks do no disk, projection, inflation, or rendering.

Each query, cached result and graph admission requires a fresh parent operation.
An ordered writer barrier acknowledges all earlier queued and in-flight shared
mutations before the parent acquires at most sixteen external source leases.
The child checks the exact manifest through a private channel bound to its live
spawn incarnation and the original 30-second operation deadline. It acquires no
second lease set. A token or cached result alone grants no authority. The parent
checks the current revision, selection and active Prefix immediately before
synchronous release, holding leases through that return. Publication and retirement
resume only after counted lease drain. Dead workers and stale replies revoke proof;
replacement workers must prove the sources again.

Numeric responses hold at most 65,536 bytes. PNGs hold at most 96 KiB, and every
result passes the complete 262,144-byte JSON envelope check. Revision identities
are decimal strings on the wire. Cost uses conservative square inflation,
including unknown coverage and a cell margin. It is a diagnostic historical
cost map and cannot establish navigation safety.
