from dataclasses import replace
import hashlib
import json
import multiprocessing
import shutil

import pytest

from rrv2.storage.codec import decode, encode
from rrv2.storage.interchange import ImportFailure, import_jsonl
from rrv2.storage.store import DurableStore, HistoryReader
from test_durable_store import event, observation


def export(store, path):
    with HistoryReader(store.directory) as reader:
        reader.export_jsonl(path)
    return path


def ledger(store):
    return store.db.execute(
        'SELECT source,key,count,first,last,conflicts,conflict_digest '
        'FROM source_evidence ORDER BY source,key').fetchall()


def aggregates(store):
    return (store.db.execute('SELECT * FROM deliveries ORDER BY key').fetchall(),
            store.db.execute('SELECT * FROM conflicts ORDER BY key').fetchall())


def capture(path):
    store = DurableStore(path)
    item = observation(1, boot=2**64 - 1)
    first = event(item)
    last = event(replace(item, received_ns=8), historical=True)
    last['delivery'] = dict(session=1, generation=2, arrival_ns=3, historical=True)
    store.commit(first)
    store.commit(last)
    for payload in (b'first conflict', b'last conflict'):
        assert store.commit(event(replace(item, payload=payload)))['status'] == 'conflict'
    store.commit(dict(kind='status', admission_loss=0, writer_loss=0))
    return store, item


def rewrite(path, rows):
    raw = b''.join((json.dumps(row, separators=(',', ':')) + '\n').encode() for row in rows[:-1])
    rows[-1]['sha256'] = hashlib.sha256(raw).hexdigest()
    path.write_bytes(raw + (json.dumps(rows[-1]) + '\n').encode())


def test_delivery_and_conflict_evidence_survives_repeat_export_copy_and_reexport(tmp_path):
    source, item = capture(tmp_path / 'source')
    first = export(source, tmp_path / 'first.jsonl')
    second = export(source, tmp_path / 'second.jsonl')
    assert first.read_bytes() == second.read_bytes()
    source.close()
    shutil.copytree(tmp_path / 'source', tmp_path / 'copy')
    source = DurableStore(tmp_path / 'source')
    copied = DurableStore(tmp_path / 'copy')
    copy_file = export(copied, tmp_path / 'copy.jsonl')
    target = DurableStore(tmp_path / 'target')
    for path in (first, first, second, copy_file):
        assert import_jsonl(target, path) == source.source
        assert ledger(target) == ledger(source)
        assert aggregates(target) == aggregates(source)
    reexport = export(target, tmp_path / 'reexport.jsonl')
    assert import_jsonl(source, reexport) == target.source
    assert ledger(target) == ledger(source)
    assert aggregates(target) == aggregates(source)
    assert source.db.execute('SELECT count(*) FROM events WHERE kind="observation"').fetchone() == (1,)
    source.close()
    copied.close()
    target.close()


def test_distinct_captures_and_runtime_redelivery_remain_distinct(tmp_path):
    first, item = capture(tmp_path / 'first')
    second, _ = capture(tmp_path / 'second')
    target = DurableStore(tmp_path / 'target')
    import_jsonl(target, export(first, tmp_path / 'first.jsonl'))
    import_jsonl(target, export(second, tmp_path / 'second.jsonl'))
    assert len(ledger(target)) == 2
    assert target.db.execute('SELECT count FROM deliveries').fetchone() == (4,)
    assert target.db.execute('SELECT count FROM conflicts').fetchone() == (4,)
    target.commit(event(item, historical=True))
    assert len(ledger(target)) == 3
    assert target.db.execute('SELECT count FROM deliveries').fetchone() == (5,)
    assert import_jsonl(target, tmp_path / 'first.jsonl') == first.source
    assert target.db.execute('SELECT count FROM deliveries').fetchone() == (5,)
    for store in (first, second, target):
        store.close()


def test_changed_snapshot_cannot_claim_unproven_prefix_ancestry(tmp_path):
    source, item = capture(tmp_path / 'source')
    target = DurableStore(tmp_path / 'target')
    old = export(source, tmp_path / 'old.jsonl')
    import_jsonl(target, old)
    source.commit(event(item))
    source.commit(event(replace(item, payload=b'new conflict')))
    new = export(source, tmp_path / 'new.jsonl')
    before = ledger(target), aggregates(target)
    with pytest.raises(ImportFailure, match='conflicting source evidence'):
        import_jsonl(target, new)
    assert (ledger(target), aggregates(target)) == before
    import_jsonl(target, old)
    assert (ledger(target), aggregates(target)) == before
    source.close()
    target.close()


@pytest.mark.parametrize('changed', ['first', 'last', 'conflict_digest', 'event', 'source'])
def test_conflicting_receipt_cannot_rewrite_retained_history(tmp_path, changed):
    source, item = capture(tmp_path / 'source')
    path = export(source, tmp_path / 'good.jsonl')
    target = DurableStore(tmp_path / 'target')
    import_jsonl(target, path)
    before = ledger(target), aggregates(target)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    if changed == 'event':
        value = decode(bytes.fromhex(rows[1]['value_hex']))
        value['observation']['received_ns'] = 1
        rows[1]['value_hex'] = encode(value).hex()
    elif changed != 'source':
        value = decode(bytes.fromhex(rows[2]['evidence_hex']))
        if changed == 'conflict_digest':
            value[changed] = b'x' * 32
        else:
            value[changed]['arrival_ns'] += 1 if changed == 'last' else -1
        rows[2]['evidence_hex'] = encode(value).hex()
    corrupt = tmp_path / 'conflict.jsonl'
    rewrite(corrupt, rows)
    with pytest.raises(ImportFailure):
        import_jsonl(target, corrupt, **({'source': 'z' * 32} if changed == 'source' else {}))
    assert (ledger(target), aggregates(target)) == before
    with HistoryReader(target.directory) as reader:
        assert reader.completeness['state'] == 'incomplete'
    source.close()
    target.close()


def crash_import(directory, path, stage, evidence):
    store = DurableStore(directory)
    if evidence:
        original = store.import_evidence
        def fail(value):
            store.fault = stage
            return original(value)
        store.import_evidence = fail
    else:
        store.fault = stage
    import_jsonl(store, path)


@pytest.mark.parametrize('stage', ['index', 'commit'])
@pytest.mark.parametrize('evidence', [False, True])
def test_process_crash_retry_does_not_duplicate_evidence(tmp_path, stage, evidence):
    source, _ = capture(tmp_path / 'source')
    path = export(source, tmp_path / 'source.jsonl')
    process = multiprocessing.get_context('spawn').Process(
        target=crash_import, args=(tmp_path / 'target', path, stage, evidence))
    process.start()
    process.join(5)
    assert process.exitcode == 73
    target = DurableStore(tmp_path / 'target')
    import_jsonl(target, path)
    import_jsonl(target, path)
    assert ledger(target) == ledger(source)
    assert aggregates(target) == aggregates(source)
    source.close()
    target.close()


def test_partial_durable_prefix_retry_preserves_evidence(tmp_path):
    source, _ = capture(tmp_path / 'source')
    path = export(source, tmp_path / 'full.jsonl')
    partial = tmp_path / 'partial.jsonl'
    partial.write_bytes(b''.join(path.read_bytes().splitlines(keepends=True)[:-1]))
    target = DurableStore(tmp_path / 'target')
    with pytest.raises(ImportFailure, match='missing interchange footer') as failed:
        import_jsonl(target, partial)
    assert failed.value.committed == 2
    import_jsonl(target, path)
    assert aggregates(target) == aggregates(source)
    assert ledger(target) == ledger(source)
    with HistoryReader(target.directory) as reader:
        assert reader.completeness['state'] == 'incomplete'
    source.close()
    target.close()


def test_conflict_only_local_source_survives_interchange(tmp_path):
    source, item = capture(tmp_path / 'source')
    target = DurableStore(tmp_path / 'target')
    import_jsonl(target, export(source, tmp_path / 'source.jsonl'))
    assert target.commit(event(replace(item, payload=b'local conflict')))['status'] == 'conflict'
    copy = DurableStore(tmp_path / 'copy')
    import_jsonl(copy, export(target, tmp_path / 'target.jsonl'))
    assert ledger(copy) == ledger(target)
    assert copy.db.execute('SELECT count FROM deliveries').fetchone() == (2,)
    assert copy.db.execute('SELECT count FROM conflicts').fetchone() == (3,)
    for store in (source, target, copy):
        store.close()


@pytest.mark.parametrize('extra', [1, 2])
def test_copied_capture_forks_cannot_merge_ambiguous_arrivals(tmp_path, extra):
    source, item = capture(tmp_path / 'source')
    source.close()
    shutil.copytree(tmp_path / 'source', tmp_path / 'fork')
    source = DurableStore(tmp_path / 'source')
    fork = DurableStore(tmp_path / 'fork')
    source.commit(event(item))
    arrival = event(item, historical=True)
    arrival['delivery']['arrival_ns'] = 42
    for _ in range(extra):
        fork.commit(arrival)
    target = DurableStore(tmp_path / 'target')
    import_jsonl(target, export(source, tmp_path / 'source.jsonl'))
    before = ledger(target), aggregates(target)
    with pytest.raises(ImportFailure, match='conflicting source evidence'):
        import_jsonl(target, export(fork, tmp_path / 'fork.jsonl'))
    assert (ledger(target), aggregates(target)) == before
    for store in (source, fork, target):
        store.close()


def test_later_new_observations_import_from_same_capture(tmp_path):
    source, item = capture(tmp_path / 'source')
    target = DurableStore(tmp_path / 'target')
    import_jsonl(target, export(source, tmp_path / 'first.jsonl'))
    source.commit(event(replace(item, id=replace(item.id, sequence=2))))
    import_jsonl(target, export(source, tmp_path / 'second.jsonl'))
    assert ledger(target) == ledger(source)
    assert aggregates(target) == aggregates(source)
    source.close()
    target.close()


@pytest.mark.parametrize('damage', ['missing', 'duplicate', 'count', 'key', 'last'])
def test_invalid_evidence_never_completes_import(tmp_path, damage):
    source, _ = capture(tmp_path / 'source')
    path = export(source, tmp_path / 'source.jsonl')
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    if damage == 'missing':
        rows.pop(2)
        rows[-1]['count'] -= 1
    elif damage == 'duplicate':
        rows.insert(2, rows[2])
        rows[-1]['count'] += 1
    else:
        value = decode(bytes.fromhex(rows[2]['evidence_hex']))
        value[damage] = {'count': 0, 'key': b'bad', 'last': None}[damage]
        rows[2]['evidence_hex'] = encode(value).hex()
    damaged = tmp_path / 'damaged.jsonl'
    rewrite(damaged, rows)
    target = DurableStore(tmp_path / 'target')
    with pytest.raises(ImportFailure):
        import_jsonl(target, damaged)
    with HistoryReader(target.directory) as reader:
        assert reader.completeness['state'] == 'incomplete'
    source.close()
    target.close()


def test_version_one_records_are_retryable_without_inventing_missing_aggregates(tmp_path):
    source, _ = capture(tmp_path / 'source')
    path = export(source, tmp_path / 'source.jsonl')
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    rows = [row for row in rows if 'evidence_hex' not in row]
    rows[0]['format'] = rows[-1]['end'] = 'rrv2-capture-1'
    rows[-1]['count'] = 1
    old = tmp_path / 'old.jsonl'
    rewrite(old, rows)
    target = DurableStore(tmp_path / 'target')
    import_jsonl(target, old)
    import_jsonl(target, old)
    assert target.db.execute('SELECT count FROM deliveries').fetchone() == (1,)
    assert target.db.execute('SELECT count(*) FROM conflicts').fetchone() == (0,)
    source.close()
    target.close()


def test_existing_capture_upgrade_preserves_aggregate_and_assigns_identity_once(tmp_path):
    store, _ = capture(tmp_path / 'capture')
    original = aggregates(store)
    from rrv2.storage.ownership import mutating
    with mutating(store), store.db:
        store.db.execute('DROP TABLE source_evidence')
        store.db.execute('DROP TABLE capture_identity')
        store.db.execute('DROP TABLE import_receipts')
        store.db.execute('PRAGMA user_version=1')
    store.close()
    store = DurableStore(tmp_path / 'capture')
    identity = store.source
    assert aggregates(store) == original
    target = DurableStore(tmp_path / 'target')
    import_jsonl(target, export(store, tmp_path / 'capture.jsonl'))
    assert aggregates(target) == original
    assert ledger(target) == ledger(store)
    store.close()
    store = DurableStore(tmp_path / 'capture')
    assert store.source == identity
    store.close()
    target.close()
