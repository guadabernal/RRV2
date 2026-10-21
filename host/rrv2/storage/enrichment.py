import hashlib

from rrv2.mapping.values import Observation, enrich, merge_projections, projection_evidence, STATE_BYTES
from .codec import encode


def merge(store, previous, value, receipt, delivery_source):
    from .store import HistoryReader, usage, RESERVE
    incoming = Observation.read(value['observation'])
    key = incoming.id.key
    row = store.db.execute('SELECT c.hash,c.path,c.bytes FROM events e JOIN chunks c '
                           'ON c.hash=e.chunk WHERE e.key=?', (key,)).fetchone()
    with HistoryReader(store.directory) as reader:
        retained = reader._read(*row)
    old = Observation.read(retained['observation'])
    if old.content_hash != previous[1]:
        raise ValueError("canonical observation digest")
    if value.get("projection_only"):
        delivery_source = None
    try:
        observation = enrich(old, incoming)
    except ValueError:
        if receipt is None:
            with store.db:
                store.db.execute('INSERT INTO conflicts VALUES (?,1,?) ON CONFLICT(key) '
                                 'DO UPDATE SET count=min(count+1,9223372036854775807),digest=excluded.digest',
                                 (key, incoming.content_hash))
                store.db.execute('INSERT INTO source_evidence VALUES (?,?,0,?,?,1,?) '
                    'ON CONFLICT(source,key) DO UPDATE SET conflicts=min(conflicts+1,9223372036854775807),'
                    'conflict_digest=excluded.conflict_digest',
                    (store.source, key, encode(None), encode(None), incoming.content_hash))
                store._source_changed(previous[0], mutation=True)
        return dict(status='conflict', ordinal=previous[0], inserted=False, changed=True)
    projections = retained.get('projections', (projection_evidence(old, retained['geometry']),))
    projections, conflict = merge_projections(projections, projection_evidence(incoming, value['geometry']))
    updated = dict(retained, observation=observation.value(), projections=projections)
    definitions = dict(retained.get("projection_definitions", ()))
    for item in (retained.get("projection_definition"), value.get("projection_definition")):
        if item is not None:
            from rrv2.mapping.projection import name
            definitions[name(item)] = item
    if len(definitions) > 16:
        raise OverflowError("projection definitions full")
    if definitions:
        updated["projection_definitions"] = tuple(sorted(definitions.items()))
    if observation.projection != old.projection:
        updated["projection_definition"] = value.get("projection_definition")
    if not value.get('projection_only') and not retained['geometry'] and value['geometry']:
        updated['geometry'] = value['geometry']
    if not value.get('projection_only') and observation.pose is not None and old.pose is None:
        updated['geometry'] = value['geometry']
    if conflict:
        updated['projection_conflict'] = True
    if not value.get('projection_only') and not retained.get('calibration') and value.get('calibration'):
        updated['calibration'] = value['calibration']
    changed = (observation.value() != old.value() or conflict or
               projections != retained.get('projections', (projection_evidence(old, retained['geometry']),)) or
               updated.get('calibration') != retained.get('calibration') or updated['geometry'] != retained['geometry'] or
               updated.get('projection_definitions') != retained.get('projection_definitions'))
    if not changed:
        with store.db:
            if delivery_source is not None:
                store._delivery(key, value['delivery'], delivery_source)
            store._receipt(receipt, previous[0])
            store.boundary('index')
        store.boundary('commit')
        return dict(status='ok', ordinal=previous[0], inserted=False, changed=False)
    source_changed = (observation.content_hash != old.content_hash or
        updated.get('calibration') != retained.get('calibration') or updated['geometry'] != retained['geometry'] or
        not value.get('projection_only') and (
            projections != retained.get('projections', (projection_evidence(old, retained['geometry']),)) or
            updated.get('projection_definitions') != retained.get('projection_definitions')))
    if value.get('projection_only') and source_changed:
        raise ValueError('historical projection cannot enrich source facts')
    raw = encode(updated, STATE_BYTES, 32768)
    if store.measure() + len(raw) + RESERVE > store.quota:
        return dict(status='full', ordinal=0, inserted=False, changed=False)
    store.boundary('before_file')
    chunk, path, size = store._write(raw)
    digest = observation.content_hash
    with store.db:
        store.db.execute('INSERT OR IGNORE INTO chunks VALUES (?,?,?)', (chunk, path, size))
        store.db.execute('UPDATE events SET digest=?,segment=?,acquired=?,chunk=? WHERE key=?',
                         (digest, observation.source_segment, (observation.acquired_us if observation.acquired_us is not None
                          else observation.id.sequence).to_bytes(8, 'big'), chunk, key))
        for compatible in (old.content_hash, incoming.content_hash, digest):
            store.db.execute('INSERT OR IGNORE INTO compatible_digests VALUES (?,?)', (key, compatible))
        if conflict and receipt is None:
            conflict_digest = hashlib.sha256(encode(projections)).digest()
            store.db.execute('INSERT INTO conflicts VALUES (?,1,?) ON CONFLICT(key) '
                             'DO UPDATE SET count=min(count+1,9223372036854775807),digest=excluded.digest',
                             (key, conflict_digest))
            store.db.execute('INSERT INTO source_evidence VALUES (?,?,0,?,?,1,?) '
                'ON CONFLICT(source,key) DO UPDATE SET conflicts=min(conflicts+1,9223372036854775807),'
                'conflict_digest=excluded.conflict_digest',
                (store.source, key, encode(None), encode(None), conflict_digest))
        if delivery_source is not None:
            store._delivery(key, value['delivery'], delivery_source)
        store._receipt(receipt, previous[0])
        if source_changed or conflict:
            store._source_changed(previous[0], mutation=True)
        store.db.execute('DELETE FROM submaps')
        store.db.execute('DELETE FROM checkpoints')
        store.boundary('index')
        if store.measure() > store.quota:
            raise OverflowError('capture quota')
    store.boundary('commit')
    store._checkpoint()
    store.boundary('receipt')
    return dict(status='ok', ordinal=previous[0], inserted=False, changed=True)
