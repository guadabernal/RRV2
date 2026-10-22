from dataclasses import replace
from pathlib import Path
import hashlib
import json

import pytest

from rrv2.mapping.fusion import Build, Eligibility
from rrv2.mapping.shared_values import Alignment, Limits, Source
from rrv2.storage.bundles import BundleReader, BundleRef, file_name
from rrv2.storage.codec import encode
from rrv2.storage.coverage import Prefix
from rrv2.storage.ownership import mutating
from rrv2.storage.shared import commit_page
from rrv2.storage.shared_evidence import Selection
from rrv2.storage.store import DurableStore, HistoryReader, PayloadUnavailable, StoreWorker, HEADER, chunk
from test_historical_bundles import request, staged
from test_historical_work_bounds import Work
from test_portable_origin_unavailable import eligibility
from test_portable_origins import finish
from test_replay_enrichment import state
from test_shared_maps import workspace


@pytest.mark.parametrize('reverse', (False, True))
@pytest.mark.parametrize('conflict', (True, False))
def test_unreadable_selected_history_preserves_independent_negative(tmp_path, monkeypatch, reverse, conflict):
    writer = StoreWorker(dict(directory=tmp_path / 'a'))
    first, later = writer.store, DurableStore(tmp_path / 'b')
    try:
        for number in range(1, 4):
            assert request(writer, state(number, origin=number == 1))['status'] == 'ok'
        job, _, _, _ = staged(writer)
        reference = BundleRef.read(request(writer, dict(kind='history_install', job=job, root='export'))['installed'])
        owners = (first, later) if not reverse else (later, first)
        sources = tuple(Source(str(index), str(owner.directory), owner.source,
            owner.coverage()['prefix']['through']) for index, owner in enumerate(owners))
        selected = workspace(tmp_path, sources, transforms=(
            Alignment(1, 'odom/original', 'relative/study', (0., 0., 0.), 'fixture'),))
        prefixes = tuple(Prefix.read(owner.coverage()['prefix']) for owner in owners)
        with BundleReader(first.directory, reference, prefix=first.coverage()['prefix']) as reader:
            rows = tuple(row for slot in range(len(reader.value['pages'])) for row in reader.page(slot))
            assert len(rows) == 3
        selection = Selection(selected, tuple(prefix.value() for prefix in prefixes))
        try:
            dependencies = finish(selection)
        finally:
            selection.close()
        assert {value['digest'] for source in dependencies for value in source['bundles']} == {reference.digest}
        build = Build(selected, 1, Limits(), prefixes=prefixes, dependencies=dependencies)
        try:
            for _ in range(1024):
                result = build.advance()
                if type(result) is tuple:
                    target = DurableStore(selected.directory)
                    try:
                        assert commit_page(target, result)['status'] == 'ok'
                    finally:
                        target.close()
                elif result is not None:
                    revision = result
                    break
            else:
                raise AssertionError('initial historical revision did not finish')
        finally:
            build.close()
        assert revision.membership_count == 3
        paths = first.db.execute('SELECT c.path FROM events e JOIN chunks c ON c.hash=e.chunk '
                                "WHERE e.kind='observation'").fetchall()
        for (path,) in paths:
            (Path(first.directory) / path).write_bytes(b'corrupt')
        if conflict:
            for number in range(1, 4):
                assert later.commit(state(number, count=number * 700))['status'] == 'ok'
        advanced = tuple(Prefix.read(owner.coverage()['prefix']) for owner in owners)
        assert all(old.mutation == new.mutation for old, new in zip(prefixes, advanced))
        selected = replace(selected, sources=tuple(replace(source, watermark=prefix.through)
            for source, prefix in zip(sources, advanced)))
        with pytest.raises(PayloadUnavailable, match='corrupt chunk file'):
            with BundleReader(first.directory, reference, prefix=first.coverage()['prefix']) as reader:
                reader.page(0)
        work = Work(monkeypatch, source_io=True)
        check = Eligibility(selected, revision, prefixes=advanced, dependencies=dependencies)
        try:
            if conflict:
                assert eligibility(check, work) is False
            else:
                with pytest.raises(ValueError, match='source evidence unavailable'):
                    eligibility(check, work)
                assert check.result is not False and check.result is not True
            assert check.historical_unavailable
            assert all(reader.page is None for reader in check.readers)
        finally:
            (tmp_path / 'historical-unavailable-state.json').write_text(json.dumps(dict(
                phase=check.phase, stream=check.evidence.phase,
                readers=[reader.phase for reader in check.readers], error=str(check.source_error))))
            check.close()
            work.save(tmp_path / 'historical-unavailable-work.json')
        assert max(turn['total'] for turn in work.requests) <= 32
        refused = Build(selected, 2, Limits(), prefixes=advanced, dependencies=dependencies)
        try:
            with pytest.raises(ValueError, match='corrupt chunk file'):
                finish(refused, work)
            assert refused.phase == 'sources'
        finally:
            refused.close()
    finally:
        first.close()
        later.close()


@pytest.mark.parametrize('fault,unavailable', (
    ('size', False), ('path', False), ('header', False), ('codec', False), ('dictionary', False),
    ('file', True), ('hash', True), ('compressed', True), ('decompressed', True)))
def test_payload_outcome_preserves_metadata_and_schema_refusal(tmp_path, fault, unavailable):
    raw = chunk(encode(dict(value=1)))
    if fault == 'header':
        raw = b'badmagic' + raw[8:]
    elif fault == 'codec':
        raw = chunk(b'x')
    elif fault == 'dictionary':
        raw = chunk(encode((1,)))
    elif fault == 'compressed':
        raw = HEADER.pack(b'RRV2CHK1', 1, 1, 3, b'x' * 32) + b'bad'
    elif fault == 'decompressed':
        magic, version, size, compressed, _ = HEADER.unpack_from(raw)
        raw = HEADER.pack(magic, version, size, compressed, b'x' * 32) + raw[HEADER.size:]
    (tmp_path / 'payload').write_bytes(raw)
    reader = HistoryReader.__new__(HistoryReader)
    reader.directory = tmp_path
    digest = b'x' * 32 if fault == 'hash' else hashlib.sha256(raw).digest()
    name = None if fault == 'path' else 'missing' if fault == 'file' else 'payload'
    with pytest.raises(ValueError) as raised:
        reader._read(digest, name, 0 if fault == 'size' else len(raw))
    assert isinstance(raised.value, PayloadUnavailable) is unavailable


@pytest.mark.parametrize('fault,message', (
    ('authority', 'active source facts changed'), ('page', 'corrupt historical file'),
    ('identity', 'historical source identity'), ('schema', 'invalid chunk value')))
def test_historical_payload_fallback_preserves_proof_refusals(tmp_path, monkeypatch, fault, message):
    writer = StoreWorker(dict(directory=tmp_path / 'a'))
    first, later = writer.store, DurableStore(tmp_path / 'b')
    try:
        for number in range(1, 4):
            assert request(writer, state(number, origin=number == 1))['status'] == 'ok'
        job, _, _, _ = staged(writer)
        reference = BundleRef.read(request(writer, dict(kind='history_install', job=job, root='export'))['installed'])
        owners = (first, later)
        sources = tuple(Source(str(index), str(owner.directory), owner.source,
            owner.coverage()['prefix']['through']) for index, owner in enumerate(owners))
        selected = workspace(tmp_path, sources, transforms=(
            Alignment(1, 'odom/original', 'relative/study', (0., 0., 0.), 'fixture'),))
        prefixes = tuple(Prefix.read(owner.coverage()['prefix']) for owner in owners)
        with BundleReader(first.directory, reference, prefix=prefixes[0].value()) as reader:
            assert len(reader.page(0)) == 3
            page = reader.value['pages'][0]
        selection = Selection(selected, tuple(prefix.value() for prefix in prefixes))
        try:
            dependencies = finish(selection)
        finally:
            selection.close()
        build = Build(selected, 1, Limits(), prefixes=prefixes, dependencies=dependencies)
        try:
            for _ in range(1024):
                result = build.advance()
                if type(result) is tuple:
                    target = DurableStore(selected.directory)
                    try:
                        assert commit_page(target, result)['status'] == 'ok'
                    finally:
                        target.close()
                elif result is not None:
                    revision = result
                    break
            else:
                raise AssertionError('initial historical revision did not finish')
        finally:
            build.close()
        for number in range(1, 4):
            assert later.commit(state(number, count=number * 700))['status'] == 'ok'
        advanced = tuple(Prefix.read(owner.coverage()['prefix']) for owner in owners)
        selected = replace(selected, sources=tuple(replace(source, watermark=prefix.through)
            for source, prefix in zip(sources, advanced)))
        if fault == 'authority':
            advanced = (replace(advanced[0], mutation=advanced[0].mutation + 1), advanced[1])
            with pytest.raises(ValueError, match=message):
                Eligibility(selected, revision, prefixes=advanced, dependencies=dependencies)
            return
        if fault == 'page':
            (Path(first.directory) / file_name('page', page)).write_bytes(b'corrupt')
        elif fault == 'identity':
            with mutating(first), first.db:
                first.db.execute("UPDATE events SET digest=? WHERE kind='observation'", (b'x' * 32,))
            with HistoryReader(first.directory, prefix=advanced[0].value()) as reader:
                assert reader.db.execute("SELECT DISTINCT digest FROM events WHERE kind='observation'").fetchall() == [(b'x' * 32,)]
        else:
            raw = chunk(encode((1,)))
            digest = hashlib.sha256(raw).digest()
            name = 'malformed-payload.chunk'
            (Path(first.directory) / name).write_bytes(raw)
            with mutating(first), first.db:
                old = first.db.execute("SELECT chunk FROM events WHERE kind='observation' ORDER BY ordinal LIMIT 1").fetchone()[0]
                first.db.execute('INSERT INTO chunks(hash,path,bytes) VALUES (?,?,?)', (digest, name, len(raw)))
                first.db.execute('UPDATE events SET chunk=? WHERE chunk=?', (digest, old))
            with HistoryReader(first.directory, prefix=advanced[0].value()) as reader:
                assert reader.db.execute('SELECT path,bytes FROM chunks WHERE hash=?', (digest,)).fetchone() == (name, len(raw))
        work = Work(monkeypatch, source_io=True)
        check = Eligibility(selected, revision, prefixes=advanced, dependencies=dependencies)
        try:
            with pytest.raises(ValueError, match=message) as raised:
                eligibility(check, work)
            assert not isinstance(raised.value, PayloadUnavailable)
            assert not check.historical_unavailable
        finally:
            check.close()
            work.save(tmp_path / 'proof-refusal-work.json')
        assert max(turn['total'] for turn in work.requests) <= 32
    finally:
        first.close()
        later.close()
