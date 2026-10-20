# Host mapping and capture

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
No capture directory creation, filesystem write, compression or JSON encoding
occurs in parent ingress. The runtime estimation sink admits structured binary
details; the writer produces the original JSON `Record.payload` representation.
Independent offline record consumers still receive ordinary `Record` values.

The default per-run quota is 1 GiB (`--capture-quota-mib`, or
`FleetServer(capture_quota_bytes=...)`); minimum is 512 KiB. Accounting includes
SQLite/WAL/indexes, chunks, checkpoints, temporary files and orphans. A 256 KiB
reserve and database page ceiling protect transaction headroom. Full storage
rejects further durable admission without deleting committed history.
The writer commits an `open` completeness marker before accepting data. A final
FIFO status request after admission revocation can mark the run `complete` only
when both parent admission loss and writer failure counts are zero. Otherwise it
marks `incomplete`. If the final request cannot be admitted or committed, the run
remains `open` (unknown completeness). A crash therefore cannot turn an
unpersisted parent-side drop into a claim of complete history. Status updates use
the reserved metadata headroom; hard disk failure can still leave the prior
`open` marker. `HistoryReader.completeness` exposes this evidence, and replay
includes an explicit incomplete-capture loss when appropriate.

Chunks contain version, lengths and checksum. The writer flushes/fsyncs a
temporary chunk, renames it, fsyncs the directory, then commits its SQLite index
with FULL synchronization before acknowledging. Duplicate physical observations
aggregate delivery counts; conflicting payloads retain the original and record
the conflict. Native uint64 identities are stored losslessly as binary keys.

Checkpoints contain complete mapper algorithm state, including reference grid,
pending scans, correction, poses, masks, cursors and loss state. Writer receipts
resolve the exact durable source watermark. After mapping admission loss,
storage admission loss or worker replacement, new runtime checkpoints stop;
recovery uses the preceding complete checkpoint and durable tail. Checkpoints
do not contain estimator state. A new server starts a new run; restoring an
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
`import_jsonl(store, path, source=<stable UUID hex>)` supports repeatable legacy
imports; omitting the source starts a distinct import.

## Native replay dependency

`FleetServer.receive_history(session, observation, delivery)` validates the
current outer connection and admits only historical delivery. It preserves
original receipt and separately records replay arrival. It does not update
control, live estimation, uptime or latest-ToF freshness. Historical rebuilds
publish a separate immutable revision.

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
