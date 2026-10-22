# Host mapping and capture

For supplied-transform historical fusion, exact streamed membership, durable
shared revisions, and authenticated queries, see
[historical shared maps](../../docs/mapping/shared-maps.md).

`FleetServer` binds mapping before session configuration. Typed and legacy ingress
admit copied observations to a spawned mapper and a separate capture writer.
Live estimation, raw STATE/control delivery, publication and latest ToF remain on
the service loop. `MappingState.receive_feature_offline` is the explicit
synchronous adapter; production does not call it.

## Values and ownership

`rrv2.mapping.values` defines immutable `ObservationId`, `Observation`, `Delivery`,
`Submap`, `MapRevision`, `Checkpoint`, `Loss` and `CloseResult`. Native physical
identity is robot, boot, stream and acquisition ID. Delivery session/generation
does not change that identity. Legacy observations use a persisted host source
UUID and ordinal, with native boot/acquisition/reset provenance absent.

Acquisition microseconds, serialization milliseconds, original receipt,
optional UTC and uncertainty remain separate. Replay arrival belongs to
`Delivery`. Native reset is absent in the current wire contract; a host odometry
epoch is a host frame label, not proof of a native reset boundary. Unknown world
alignment remains `None`.

Each mapper owns one active grid, one reference grid, at most two sealed grids,
128 poses, 300 path points, three pending sensor frames, 128 recent identities,
16 source cursors and 128 loss details plus a total loss count. Default grids
span 6 m at 2 cm; configured sensor reach can grow the grid to 380 cells per side.
Larger reach remains unprojected. Submaps recenter before an edge and assign each
observation once. An observed-cell mask distinguishes unseen cells. Published
grids and PNGs are immutable bytes created in the mapper.

Live `MapRevision` is provisional (`durable=False`, source watermark zero).
Durable checkpoints and sealed history are available through `HistoryReader`;
live revision handles do not claim durable completion. Slot exhaustion,
source-cursor exhaustion and dropped work are explicit degraded outcomes.
For native boot-scoped per-stream acquisition counters, a jump after an observed
counter records `source_gap` with source identity and inclusive missing interval.
The total counts missing observations, saturating at uint64 maximum; the latest
128 loss details remain in the checkpoint. No gap is inferred before the first
counter, across boots, or from shared legacy import ordinals. Native acquisition
counters continue across configuration/reset boundaries. Canonical replay
recomputes gaps and resolves intervals when missing observations arrive.
Algorithm version 2 rejects version 1 checkpoints, whose gap state was incomplete,
and rebuilds from durable observations.

## Bounds and lifecycle

At most the configured robot count (maximum 16) mapper processes exist, including
starting and retiring children. Exit must be observed before a slot is reused.
A mapper has eight admitted jobs / 128 KiB including in-flight bytes. At most
`min(4, max(1, CPUs - 1))` mapping jobs run concurrently. Startup allows 10 s;
a mapping job allows 500 ms before termination and a further 200 ms before kill.
These are host watchdog limits, not robot timing guarantees.

The writer admits 256 jobs / 4 MiB including in-flight bytes. Normal envelopes
are at most 65,536 bytes, 4,096 nodes and 16 levels deep. Internal checkpoint and
result frames allow 4 MiB / 32,768 nodes. The local binary codec is not a robot
wire codec. Parent sockets are nonblocking and account partial sends; each pump
handles at most 64 KiB per direction.

Close revokes mapping before awaiting transport teardown. All mapper settlement
shares one 1 s deadline; writer drain/settlement adds at most 2 s. These bounds
exclude existing transport/control teardown. `CloseResult` reports observed
settlement, any remaining PIDs, durable watermark and discarded jobs.
Cancellation of an individual mapper/writer close waiter does not cancel its
settlement task. Synchronous `Recorder.close()` revokes and terminates; callers
requiring settlement must await `aclose()`.

## Capture and recovery

`Recorder.path` is a run directory containing `capture.sqlite` and immutable
compressed chunks. `count` counts admitted jobs; `durable_count` and `watermark`
advance only on committed receipts. `write()` returns admission, not durability.
`await recorder.flush()` waits for receipts and returns a typed error on failure.
`await recorder.astart()` observes the writer's committed `open` marker before
admission. `FleetServer.start()` awaits it before opening the transport listener.
Early `write()` returns `NOT_READY` and records admission loss. Startup waits at
most 10 s plus 200 ms settlement. Empty `aclose()` starts the writer and submits
the final status within the same 2 s close deadline. Failed startup never reports
a complete capture; process settlement alone is not durable completeness.
No capture directory creation, filesystem write, compression or JSON encoding
occurs in parent ingress. The runtime estimation sink admits structured binary
details; the writer produces the original JSON `Record.payload` representation.
Independent offline record consumers still receive ordinary `Record` values.

The default per-run quota is 1 GiB (`--capture-quota-mib`, or
`FleetServer(capture_quota_bytes=...)`); minimum is 512 KiB. Accounting includes
SQLite/WAL/indexes, chunks, checkpoints, temporary files and orphans. A 256 KiB
reserve and database page ceiling protect transaction headroom. Full storage
rejects further durable admission without deleting committed history.
Ordinary source writes use the sole writer's certified physical byte count,
reservation credit and current SQLite file sizes. An absent or invalid directory
certificate refuses admission until bounded `history_collect` reconciliation or
reopening verifies the footprint. Unknown historical files remain refused after
reconciliation. Fixed-file creation or deletion also requires reconciliation
because it cannot explain other concurrent directory changes. Shared workspaces
use bounded `shared_reconcile` requests for this recovery. Membership admission
also reconciles in bounded progress turns before writing, so Build scratch
creation can finish without publishing from an uncertified footprint. A refused
source write still records loss and prevents complete coverage, even if later
reconciliation permits writes.
The writer commits an `open` completeness marker before accepting data. A final
FIFO status request after admission revocation can mark the run `complete` only
when both parent admission loss and writer failure counts are zero. Otherwise it
marks `incomplete`. If the final request cannot be admitted or committed, the run
remains `open` (unknown completeness). A crash therefore cannot turn an
unpersisted parent-side drop into a claim of complete history. Status updates use
the reserved metadata headroom; hard disk failure can still leave the prior
`open` marker. A terminal status with known writer loss skips its pending chunk
loss marker. Otherwise a failed terminal loss marker adds one writer failure
before the metadata attempt. This permits durable `incomplete` metadata when
chunk writes fail but metadata remains writable. It does not acknowledge the
missing chunk or certify its source prefix. Ordinary paired raw and positive
historical requests still require the loss marker to commit before their payload.
Shared requests and historical cancel, release and collect leave that local marker
pending for the next eligible request or final status. They preserve their own
source proofs and FIFO cut; success does not restore quarantined local Prefix
permission or acknowledge the pending marker. Explicitly attaching a loss marker
to those requests fails before mutation ownership, including revision recovery.
`HistoryReader.completeness` exposes this evidence, and replay
includes an explicit incomplete-capture loss when appropriate.

Chunks contain version, lengths and checksum. The writer flushes/fsyncs a
temporary chunk, renames it, fsyncs the directory, then commits its SQLite index
with FULL synchronization before acknowledging. Duplicate physical observations
aggregate delivery counts; conflicting payloads retain the original and record
the conflict. Native uint64 identities are stored losslessly as binary keys.

Checkpoints contain complete mapper algorithm state, including reference grid,
pending scans, correction, poses, masks, cursors and loss state. Writer receipts
resolve the exact durable source watermark. After mapping or storage admission
loss, a failed durable observation/checkpoint receipt, rejected checkpoint
admission or worker replacement, new runtime checkpoints stop.
Recovery uses the preceding complete checkpoint and durable tail. Checkpoints
already queued remain subject to the writer's independent incomplete-source
rejection. Checkpoints do not contain estimator state. A new server starts a new run; restoring an
existing capture is currently an explicit offline operation.
Recovery includes later observations dropped only by the live mapper, provided
the writer committed them. Observations rejected by storage remain unavailable;
capture completeness describes that gap rather than supplying invented data.

```python
from rrv2.storage.store import HistoryReader
from rrv2.storage.replay import replay

maps = replay(run_directory, robot_id)
with HistoryReader(run_directory) as history:
    cursor, sealed = history.submaps(robot_id, limit=32)
    history.export_jsonl(new_output_path)
```

Readers pin a SQLite snapshot, validate checksums and choose the newest compatible
complete checkpoint. Missing/corrupt chunks produce bounded loss details and a
total loss count. Sealed-history pages contain at most 128 entries / 4 MiB of
grid bytes. `replay(..., canonical=True)` rebuilds a separate revision in source
order for late observations. Exact occupancy replay is supported in the pinned
algorithm/NumPy environment; no cross-platform numerical guarantee is claimed.

## Offline interchange

`HistoryReader.export_jsonl(path)` exclusively creates a new file. Version
`rrv2-capture-2` has a header with `format`, a persisted 32-character capture
`source` scope and decimal-string source `watermark`. Each event row contains decimal-string
`ordinal` and `value_hex`, the hexadecimal bounded local value encoding from
`rrv2.storage.codec`. The encoding preserves bytes, tuples, uint64 values and
observation/delivery provenance without JSON numeric conversion. The footer has
`end`, data-row `count`, `sha256` over the exact header/data lines including
newlines, original `completeness`, and bounded reader `losses` plus `loss_count`.
Missing/corrupt chunks are omitted with explicit footer loss. Repeated exports
and filesystem copies of one capture preserve its source identity.

Each observation row is followed by source-ordered `evidence_hex` rows. Their
bounded binary values contain `source`, physical `key`, observation `digest`,
delivery `count`, original `first` and `last` Delivery values, `conflicts`, and
the last retained `conflict_digest`. A conflict-only source has zero deliveries
and absent endpoints. Export preserves each origin through subsequent imports
and exports. It does not reconstruct discarded intermediate deliveries or
conflict payloads. Counts saturate at `2**63 - 1`.

The writer stores one aggregate per capture source and observation key.
Actual runtime arrivals update the local source and combined counters.
Offline event receipts commit with their event rows. A source aggregate acts as
its own receipt and commits with the corresponding combined counters.
An imported observation is not an arrival. An exact retry changes no counters,
including after a process crash. Changed aggregates for an already known source
and physical key reject without changing the retained evidence. Count growth
alone cannot prove ancestry when filesystem copies may continue independently.
Thus incremental export after redelivery of an already imported observation
can conflict. New observations from the same source remain importable.

Distinct capture sources retain distinct evidence. Overlap between independently
assigned capture sources cannot be inferred from physical observation identity.
Combined counters sum recorded capture deliveries, not a proven count of unique
network transmissions. Across sources, combined first/last fields and the
combined last conflict digest follow destination admission order. Source
aggregates preserve the original endpoints and retained conflict digests.
Existing databases receive a persisted source and seed their retained aggregates
when opened by `DurableStore`; upgrade before read-only export or copying.
Pre-upgrade copies lack a shared persistent capture identity.

`import_jsonl(store, path)` retains native and legacy domain observations and
replays them normally. A checkpoint becomes `source_checkpoint` archival
evidence with unchanged state bytes, checksum and source watermark, plus source
scope and ordinal. It is excluded from destination checkpoint lookup. A source
watermark cannot safely skip destination observations, especially when importing
into a populated store. Destination replay rebuilds from the imported observations.
Source status and read loss remain in a `source_status` record. Complete source
imports never clear prior destination loss or an existing unknown capture.

The importer reads at most 65,537 bytes for a legacy/header row and at most
`2 * STATE_BYTES + 1025` bytes for a versioned row before decoding. Binary values
remain limited to 4 MiB, 32,768 nodes and depth 16. It checks every commit receipt.
Success returns the source scope. `ImportFailure` exposes `source`, `line`,
`committed`, `inserted` and `status`; accepted prefix rows remain durable.
Failure first leaves the run `open`, then attempts to persist `incomplete`.
If that status also fails, the exception includes the failed status operation.
Missing headers/footers, malformed rows and checksum mismatch cannot complete
an import. Incomplete/open source status remains incomplete at the destination.

Repeating a versioned file import uses its embedded source scope. Version 2
rejects source reassignment. Version 1 imports retain the one recorded delivery
per observation; that format omitted aggregate delivery and conflict history.
The supported legacy `rx` and event JSONL format remains accepted; give
`source=<stable UUID hex>` for idempotent legacy retries. Omitting that argument
for legacy input creates a distinct source. Legacy ordinals are shared among
streams and imply no native acquisition gaps.

Installed historical bundles use `rrv2-capture-3`. Export requires a clean durable
seal and selects one original capture scope. `source=<scope>` is required when
installed bundles have multiple origins. The header binds `source` and a
`seal_hex` containing the original SourceCut and event watermark. Original
`ordinal`/`value_hex` records cover every original ordinal from one through the
seal watermark. Ordered delivery evidence follows its original observation.
Each bundle carries its descriptor, ordered pages and checkpoint as exact
`chunk_base64` bytes, preserving installed content hashes across compressor
versions. A closure repeats the original seal and bundle count. The footer
binds the exact preceding bytes and row count. Version1 physical hashes and
version2 receipt meanings remain unchanged.

Import retains encoded original records and explicit original-to-destination
ordinal mappings. It validates source cuts, chunk hashes, physical projections,
checkpoint evidence and framing before committing a FULL durable imported seal.
That seal binds the original stream digest, destination mapping and bundle
inventory to the destination capture identity, mutation and source watermark.
It grants historical eligibility alongside the destination's clean seal, raw
maximum and filesystem identity checks. It never grants an active Prefix.
Opening a writer temporarily removes eligibility until a clean seal is restored;
new raw writes or loss invalidate the installation. A sealed filesystem copy
retains historical eligibility under fresh namespace and inode proof.

Format3 uses the existing 4 MiB value, 1 MiB page, 32 projections per page,
256 KiB descriptor, 4,096 page and 1,024 descriptor/root bounds and capture
quota. Each encoded row is bounded by `2 * STATE_BYTES + 1024` bytes. Readers
end snapshots after each bounded operation. Source proof retains its 32-event
work turn and 16-source/lease limits. Import starts pessimistically. Interrupted
or invalid streams keep accepted raw rows but cannot grant a portable seal.
An exact retry can finish an interrupted installation without duplicating
receipts. Divergent records or seals for the same source refuse conservatively.

Shared maps select the newest historical cut within each original source, epoch,
mutation, and robot lineage. Ordinals from different origins do not rank each
other. One raw pass precedes the selected historical-reference pass. Both Build
and Eligibility join validated contributions by physical observation key in one
reserved scratch database. Missing raw pose is not a competing positive.
Incompatible positive histories produce `projection_conflict` under the existing
frame and alignment rules.

The resumable proof retains at most one provisional page. Every row must pass
its source and original-anchor proof before any page row contributes. Each
source turn rechecks permission and exact bytes and ends its SQLite snapshot.
Authority, selection, contribution, and reduction turns share a 32-event budget,
including supporting work and cleanup. Existing graph, ray, and 128-member page
limits remain separate. Eligibility keeps saved contribution watermarks separate
from current conflict watermarks. Unavailable positive evidence remains unknown
unless independently available evidence disproves the saved revision.
Unreadable raw payload during original or anchor proof discards the provisional
page. Eligibility then checks current negative evidence without comparing partial
positive projections. Missing negative evidence leaves the result unknown. Build
still refuses. Invalid metadata, schema, identity, bundle, authority, and capacity
remain refusals; they do not enter this fallback.

## Native replay dependency

Named native domains use `history_origin` and `history_certify` on the capture
writer. `storage.domains.NativeOrigin` carries the original lifecycle bytes,
delivery identity, runtime identity, transport generation, receipt time and
`ProducerLaunch` record.
The writer decodes successful completion and checks its capture binding.
The `StoreWorker` constructor's `native_builds` option accepts at most two exact
`TrustedNativeBuild` records. Their encoded and retained metadata are charged.
A request cannot enroll a producer.
These local launch records are not running-image attestation.

Certification fixes the target, original seed, source cut, cutoff and at most
five strict lane brackets before scanning. Each continuation validates one
actual source row and immutable chunk. The durable dependency index carries
the physical key and source-index digest. Every integer inside the brackets is
required. Raw retention gaps remain unchanged, and ordinary `ReplayJob`,
`Prefix` and `SourceAuthority` retain their strict behavior.

The selective mapper and installed descriptor carry an issued job, digest and
generation. `BundleReader.prepare()` validates one dependency per call and
returns true when the next page or checkpoint may be exposed. Every result
requires fresh authority outside the reader's SQLite snapshot. Preparation
starts again after each page or checkpoint. The ordinary bundle API is unchanged.

One capture origin admits at most two resident domains under `output/<robot>`.
`Recorder.reconstruct(..., domain=spec, predecessor=authority)` names the exact
installed predecessor. The writer compares that job, digest and generation and
atomically swaps the root and current generation. A provisional failure leaves
the current root unchanged. Source effects classify both domains independently.
The parent checks the matching writer receipt and fresh current authority before
publication. A late installed receipt remains an installation fact after cancellation.

After a swap, the old domain refuses new readers. Existing readers retain their
bundle locks and may finish bounded preparation, pages and checkpoints while
fresh source authority remains valid. Collection waits for actual lock release,
then reclaims old dependencies incrementally. A pinned or unreclaimed old domain
refuses a third admission. Both domains retain the existing global quota charges.
Interrupted unsealed source epochs remain unhealthy after restart. Recovery
does not promote provisional domains. Multi-robot provenance, reset replacement
and production lifecycle binding remain separate work. Software evidence does
not grant physical acceptance.

`FleetServer.receive_history(session, observation, delivery)` validates the
current outer connection and admits only historical delivery. It preserves
original receipt and separately records replay arrival. It does not update
control, live estimation, uptime or latest-ToF freshness. Historical rebuilds
publish a separate immutable revision.

Recorder history barriers bind the parent coverage revision after the FIFO
receipt acknowledges the writer cut. The certificate retains the writer's exact
source, storage, epoch, mutation and source ordinal. Already admitted mutations
inside that cut do not retire it. A mismatched receipt or source, quarantine,
later mutation or replaced operation binding still prevents publication.

An open `BundleReader` retains its descriptor lock until close, including idle
time and failed reads. Its SQLite snapshot ends after construction and each
page, historical-key lookup, or checkpoint operation. Every operation checks the
current source cut, selected directory/database objects, descriptor inventory,
and physical evidence in one transaction. Ordinary `HistoryReader` keeps its
existing snapshot until close. Historical-key lookup and its page validation
belong to `BundleReader.page_for_key`; callers must not query its connection.

Raw historical STATE/IMU/ToF with unknown pose remain unprojected. Historical
estimator state/reconstruction and the negotiated native replay carrier are
separate integration prerequisites. Current native wire messages do not prove
reset completion; the host's existing proof-checked reset API does not establish
that a delayed pre-reset sample belongs to the new origin. This implementation
does not claim complete outage mapping or an end-to-end reset guarantee.
The physical key excludes reset metadata. A later unknown-to-known reset
currently produces a conservative conflict without inserting another physical
observation; known disagreements also conflict. Native sensor generation and
provenance enrichment are still required in the carrier adapter/domain contract.


Shared revision receipts distinguish precommit `progress` from `committed`
progress while superseded roots drain. The authenticated manifest retains the
exact Prefix tuple, originating installation and epoch, request digest, and
original insertion receipt. An exact retry returns that receipt after cursor
loss or writer restart. A different Prefix tuple cannot reuse the receipt.
Retirement removes the old publication root and marks its attempt terminal in
one transaction. Source pins are released only after current terminal proof.
The parent's original 30-second deadline remains fixed. Late committed cleanup
cannot acknowledge a candidate and reports `committed_timeout`; a lost response
without commit evidence reports `commit_outcome_unknown`.

Each new revision row retains its original manifest hash, canonical filename,
size, and request digest. Recovery authenticates that file and its membership
before repairing redundant chunk indexes. A missing original file or a legacy
row without this descriptor refuses recovery. Caller claims cannot supply the
missing identity. Legacy revision rows remain readable when their indexes and
files are intact.

An existing shared writer can reopen for bounded retirement and terminal
cleanup at full quota. This mode retains the prior epoch and caps SQLite at its
existing page count. It admits no new publication or scratch reservation.
Ordinary initialization allocates a new epoch only after admission headroom
returns. Ownership and terminal proof remain required for source unpin.
