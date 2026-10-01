# Durable writer, checkpoints and replay

Mapping owns `rrv2.storage.service` (T15a) and `rrv2.storage.replay` (T15b).
Existing `Recorder(directory:Path).write(robot_id:str,event:str,**data)->None`
and `.close()->None` synchronously append/flush JSONL; current exceptions and
ordering remain unchanged. The new contract is not a claim that this recorder
is asynchronous or durable against power loss.

Planned `create_store(directory:Path,limits:Limits,on_failure:Callable[[Error],None])->Store`;
`submit(record:Record)->Submit`, `checkpoint(request:Checkpoint)->Result[Ticket]`,
`async flush(ticket:Ticket,deadline_ns:MonoNs)->Result[Commit]`,
`async close(deadline_ns:MonoNs)->Result[Commit]`.
`Record(identity:Identity|LegacyIdentity,stamp:Stamp,event:Id,payload:bytes,
revision:Revision|None,reset_epoch:U64)` payload≤65536; transport supplies
redacted decoded data only, never token-containing raw HELLO/COMMAND bytes.
`Ticket(id:U64)` is admission identity, not durability. `Commit(ticket:Ticket,
checkpoint_id:U64,transform_revision:U64,hash:Hash)` means chunks verified and
metadata transaction committed under documented fsync policy. Failed flush/close
returns timeout/failed and reports outstanding/lost interval; never silently
claims persistence. Submission copies or takes explicitly documented immutable
ownership and never blocks the acquisition/transport loop.

`Checkpoint(id:U64,config_hash:Hash,reset_epoch:U64,transform_revision:U64,
submap_ids:tuple[Id,...],observation_cursor:U64)` is an atomic consistency boundary.
The submap tuple is bounded by store limits; checkpoint metadata ≤65536 bytes.
SQLite holds identities/indexes/revisions and references compressed binary chunks.
Write/checksum/fsync immutable chunk first, then commit referencing metadata;
startup ignores orphan/incomplete chunks and rejects missing/corrupt references.
Never publish a checkpoint before its referenced revision/chunks exist. Bound
queued and in-flight bytes separately; disk quota/rotation is explicit policy.
Queue overflow rejects with loss interval; worker failure latches unhealthy and
calls the owner-loop failure callback once per transition, without recursion.

`create_replay(store:Store)->Replay`; `open(checkpoint_id:U64)->Result[Cursor]`;
`read(cursor:Cursor,limit:U16)->Result[Batch]`; `close(cursor)->None`.
`Cursor(id:U64,next_observation:U64)`, `Batch(records:tuple[Record,...],
next_cursor:Cursor,eof:bool,loss:tuple[Loss,...])`; limit≤256, total batch≤1MiB.
Replay preserves deterministic stored order, stamps, config, reset and transform
epochs; duplicate observation identities do not integrate twice. Legacy JSONL
import is labelled with missing metadata and never fabricates boot continuity.
Reset creates a new epoch; it never deletes historical chunks as a side effect.

Store owns its worker/database/file handles; composition owns lifecycle. Callbacks
are marshalled to the owner loop. T02g preserves Recorder construction and callback
placement; T15a can replace internals behind the existing write/close adapter but
uses the gate aclose/awaitable closed adapter in gate-adapters.md for awaited
shutdown semantics; no post-gate runtime edit is implied.

T21d's optional `bind_record_sink(write)` composition port supplies synchronous
`write(record:Record)->Result[None]` to session estimation/mapping owners. The
callback captures the exact Session, rejects closed runtime with CLOSED and
replaced/disconnected/wrong identity with STALE, and validates records before I/O.
Negotiated sessions require their current Identity; legacy sessions require their
LegacyIdentity. No boot ID or time is synthesized. Invalid values return INVALID;
Recorder exceptions return redacted FAILED. Existing owners without the binding
method and existing Recorder behavior are unchanged.

A successful call appended/flushed through the existing synchronous Recorder.write;
it does not promise fsync durability, nonblocking submission or power-loss safety.
Owners supply redacted decoded bytes and cannot include token-containing raw
HELLO/COMMAND frames. JSONL outer event is `record`; the nested `record` envelope
has identity, stamp, event, payload_hex, revision and reset_epoch. Identity carries
kind (`connected` or `legacy`) and original numeric fields; Stamp carries every
original field with nested identity/revision. Revision carries config_epoch,
calibration_revision and active_hash as lowercase hex. Payload bytes use lowercase
hex without decoding or relabeling. Unknown stamp fields and revision remain JSON
null; the outer recorder's wall time never replaces the original observation time.
The immutable input is never changed. Later durable worker/replay ownership stays
T15a/T15b; T12b supplies actual estimation records after this provider lands.
