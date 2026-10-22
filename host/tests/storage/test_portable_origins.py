import asyncio
import json
from dataclasses import replace

import numpy as np
import protocol
import pytest
import test_historical_bundles as historical_fixture

from rrv2.mapping.fusion import Build, Eligibility
from rrv2.mapping.shared import SharedMaps
from rrv2.mapping.shared_values import Alignment, Limits, Source, Workspace
from rrv2.mapping.values import Observation, ObservationId
from rrv2.storage.bundles import BundleReader, BundleRef
from rrv2.storage.codec import decode, encode
from rrv2.storage.evidence import raw_evidence
from rrv2.storage.interchange import import_jsonl
from rrv2.storage.publication import read_envelope
from rrv2.storage.shared import commit_page, read_membership
from rrv2.storage.shared_evidence import Selection
from rrv2.storage.store import DurableStore, HistoryReader, StoreWorker
from test_historical_bundles import Pipeline, request, staged
from test_historical_work_bounds import Work
from test_portable_bundles import export
from test_replay_enrichment import state
from test_shared_maps import GEOMETRY, cell
from test_shared_historical_bundles import close_shared, until


def tof(number):
    zones = np.zeros(16, dtype=protocol.ZONE_DTYPE)
    zones['ntgt'] = 1
    targets = np.zeros(16, dtype=protocol.TARGET_DTYPE)
    targets['dist'], targets['status'] = 500, 5
    body = protocol.HEADER_STRUCT.pack(1, 1, number, number * 100, 0, 16, 1, 0, 0, 0, 0, 0, 0, 5, 10, 0)
    source = Observation.read(state(number)['observation'])
    value = replace(source, id=ObservationId(1, 2, 'tof:0', number * 2 + 1),
                    acquired_us=number * 100000 + 50000, kind='tof',
                    payload=b'\0' + body + zones.tobytes() + targets.tobytes())
    return dict(state(number), observation=value.value(),
                geometry=(dict(GEOMETRY[0], rows=4, horizontal_fov_rad=.01, vertical_fov_rad=.01),))


def capture(directory, count, padding, ranging=False):
    owner = StoreWorker(dict(directory=directory))
    try:
        for index in range(padding):
            assert request(owner, dict(kind='event', record=dict(index=index)))['status'] == 'ok'
        for number in range(1, count + 1):
            assert request(owner, state(number, origin=number == 1))['status'] == 'ok'
            if ranging and number < 6:
                assert request(owner, tof(number))['status'] == 'ok'
        job, _, _, _ = staged(owner)
        reference = BundleRef.read(request(owner, dict(kind='history_install', job=job, root='export'))['installed'])
        for number in range(count + 1, 7):
            assert request(owner, state(number))['status'] == 'ok'
            if ranging and number < 6:
                assert request(owner, tof(number))['status'] == 'ok'
        assert request(owner, dict(kind='status', admission_loss=0, writer_loss=0))['status'] == 'ok'
        return reference
    finally:
        owner.store.close()


def imported(tmp_path, reverse=False, ranging=False):
    references = (capture(tmp_path / 'a', 6, 0, ranging), capture(tmp_path / 'b', 3, 9 if ranging else 5, ranging))
    files = tuple(export(tmp_path / name, tmp_path / (name + '.jsonl')) for name in ('a', 'b'))
    owner = DurableStore(tmp_path / 'imported')
    try:
        for index in ((1, 0, 1) if reverse else (0, 1, 0)):
            import_jsonl(owner, files[index])
        source = Source('imported', str(owner.directory), owner.source, owner.coverage()['prefix']['through'])
    finally:
        owner.close()
    workspace = Workspace('origins', str(tmp_path / 'workspace'), (source,),
        (Alignment(1, 'odom/original', 'relative/shared', (0., 0., 0.), 'fixture'),),
        'relative/shared', -1., -1., 32, 32, .1)
    return workspace, references


def build_value(workspace, dependencies):
    build = Build(workspace, 1, Limits(), dependencies=dependencies)
    members = []
    try:
        for _ in range(4096):
            value = build.advance()
            if type(value) is tuple:
                members.extend(value)
            elif value is not None:
                return value, members
        raise AssertionError('evidence build did not complete')
    finally:
        build.close()


def finish(operation, work=None):
    for _ in range(2048):
        value = operation.advance() if work is None else work.run('source turn', operation.advance)
        if work is not None:
            assert operation.source_budget.used >= work.requests[-1]['total']
        assert operation.authority.db is None or not operation.authority.db.in_transaction
        if value is not None:
            return value
    raise AssertionError('finite evidence operation did not complete')


@pytest.mark.parametrize('reverse', (False, True))
def test_origin_union_consumption_and_recovery_are_bounded(tmp_path, monkeypatch, reverse):
    workspace, references = imported(tmp_path, reverse)
    work = Work(monkeypatch, source_io=True)
    selection = Selection(workspace)
    try:
        dependencies = finish(selection, work)
        assert {ref['digest'] for source in dependencies for ref in source['bundles']} == {r.digest for r in references}
    finally:
        selection.close()
    build = Build(workspace, 1, Limits(), dependencies=dependencies)
    try:
        for _ in range(2048):
            bounded = build.phase == 'sources' or build.authority.state != 'complete'
            value = work.run('build evidence', build.advance) if bounded else build.advance()
            if bounded:
                assert build.source_budget.used >= work.requests[-1]['total']
            assert build.authority.db is None or not build.authority.db.in_transaction
            assert sum(reader.page is not None for reader in build.evidence.readers) <= 1
            if type(value) is tuple:
                owner = DurableStore(workspace.directory)
                try:
                    assert commit_page(owner, value)['status'] == 'ok'
                finally:
                    owner.close()
            elif value is not None:
                revision = value
                break
        else:
            raise AssertionError('build did not complete')
        retained = [decode(row[0]) for row in build.db.execute('SELECT value FROM records ORDER BY sequence')]
        assert [value[0]['pose'][0] for value in retained] == pytest.approx([0., .1, .2, .3, .4, .5])
        assert len(retained) == 6
        assert all(len(value[2]) <= 2 for value in retained)
        assert revision.membership_count == 6
        assert {member[2] for page in read_membership(workspace.directory, revision) for member in page} == {'non_occupancy'}
    finally:
        work.save(tmp_path / 'build-work.json')
        build.close()
    check = Eligibility(workspace, revision, dependencies=dependencies)
    try:
        for _ in range(2048):
            bounded = check.phase != 'members' or check.authority.state != 'complete'
            value = work.run('eligibility evidence', check.advance) if bounded else check.advance()
            if bounded:
                assert check.source_budget.used >= work.requests[-1]['total']
            if value is not None:
                assert value is True
                break
        else:
            raise AssertionError('eligibility did not complete')
    finally:
        check.close()
        work.save(tmp_path / 'origin-work.json')
    assert not (tmp_path / 'workspace' / '.shared-build.sqlite').exists()


def test_actual_origin_union_publication_and_reopen(tmp_path):
    workspace, references = imported(tmp_path)

    async def run():
        pipeline, shared = Pipeline(tmp_path / 'runtime'), None
        try:
            await pipeline.start()
            shared = SharedMaps(pipeline.recorder, workspace)
            shared.start()
            revision = await until(lambda: shared.published, shared)
            with HistoryReader(workspace.directory) as reader:
                publication = read_envelope(reader, revision)
            assert {value['digest'] for source in publication['dependencies'] for value in source['bundles']} == {r.digest for r in references}
            assert revision.membership_count == 6
            await close_shared(shared, tmp_path / 'first-close')
            shared = SharedMaps(pipeline.recorder, workspace)
            shared.start()
            reopened = await until(lambda: shared.published, shared)
            assert reopened == revision
        finally:
            if shared is not None:
                await close_shared(shared, tmp_path / 'last-close')
            await pipeline.close()
    asyncio.run(run())


@pytest.mark.parametrize('reverse', (False, True))
def test_calibrated_a_only_history_changes_published_wall(tmp_path, reverse):
    workspace, references = imported(tmp_path, reverse, ranging=True)
    workspace = replace(workspace, width=64, height=64, resolution_m=.05)
    selection = Selection(workspace)
    try:
        dependencies = finish(selection)
    finally:
        selection.close()
    assert references[0].source_cut.through < references[1].source_cut.through
    single = lambda reference: tuple(dict(source, bundles=(reference.value(),)) for source in dependencies)
    expected, expected_members = build_value(workspace, single(references[0]))
    incomplete, _ = build_value(workspace, single(references[1]))
    combined, members = build_value(workspace, dependencies)
    assert combined.occupancy == expected.occupancy
    assert members == expected_members
    assert combined.occupancy != incomplete.occupancy
    assert 50 < cell(combined, .90, 0) < 255
    assert cell(incomplete, .90, 0) == 255

    async def run():
        pipeline, shared = Pipeline(tmp_path / 'runtime'), None
        try:
            await pipeline.start()
            shared = SharedMaps(pipeline.recorder, workspace)
            shared.start()
            publication = await until(lambda: shared.published, shared)
            assert publication.occupancy == expected.occupancy
            assert 50 < cell(publication, .90, 0) < 255
        finally:
            if shared is not None:
                await close_shared(shared, tmp_path / 'close')
            await pipeline.close()
    asyncio.run(run())


@pytest.mark.parametrize('active', (False, True))
def test_sixteen_sources_and_final_facts_keep_evidence_budget(tmp_path, monkeypatch, active):
    from rrv2.storage.coverage import Prefix
    from test_storage_coverage import barrier
    sources, prefixes = [], []
    for index in range(16):
        owner = StoreWorker(dict(directory=tmp_path / str(index)))
        assert request(owner, dict(kind='status', admission_loss=0, writer_loss=0))['status'] == 'ok'
        prefix = barrier(owner)
        sources.append(Source('source' + str(index), str(owner.store.directory), owner.store.source, 0))
        if active:
            prefixes.append(Prefix.read(prefix))
        owner.store.close()
    workspace = Workspace('many', str(tmp_path / 'workspace'), tuple(sources),
        (Alignment(1, 'odom/original', 'relative/shared', (0., 0., 0.), 'fixture'),), 'relative/shared')
    work = Work(monkeypatch, source_io=True)
    build = Build(workspace, 1, Limits(), prefixes=prefixes)
    try:
        for _ in range(2048):
            bounded = build.phase == 'sources' or build.authority.state != 'complete'
            value = work.run('max source build', build.advance) if bounded else build.advance()
            if bounded:
                assert build.source_budget.used >= work.requests[-1]['total']
            if value is not None:
                revision = value
                break
        else:
            raise AssertionError('max source build did not complete')
    finally:
        build.close()
    check = Eligibility(workspace, revision, prefixes=prefixes)
    try:
        for _ in range(2048):
            bounded = check.phase != 'members' or check.authority.state != 'complete'
            value = work.run('max source eligibility', check.advance) if bounded else check.advance()
            if bounded:
                assert check.source_budget.used >= work.requests[-1]['total']
            if value is not None:
                assert value is True
                break
        else:
            raise AssertionError('max source eligibility did not complete')
    finally:
        check.close()
        work.save(tmp_path / 'max-source-work.json')


@pytest.mark.parametrize('phase', ('row', 'original', 'source', 'anchor', 'origin', 'emit'))
def test_cancel_discards_provisional_page_and_drains(tmp_path, monkeypatch, phase):
    workspace, _ = imported(tmp_path)
    selection = Selection(workspace)
    try:
        dependencies = finish(selection)
    finally:
        selection.close()
    work = Work(monkeypatch, source_io=True)
    build = Build(workspace, 1, Limits(), dependencies=dependencies)
    try:
        for _ in range(1024):
            assert work.run('proof cursor', build.advance) is None
            assert build.source_budget.used >= work.requests[-1]['total']
            if any(reader.page is not None and reader.phase == phase for reader in build.evidence.readers):
                break
        else:
            raise AssertionError('proof cursor was not reached')
        for _ in range(32):
            closed = work.run('cancel and drain', build.close)
            assert build.source_budget.used >= work.requests[-1]['total']
            assert all(reader.page is None for reader in build.evidence.readers)
            if closed:
                break
        assert build.authority.state == 'closed'
        assert not build.authority.locks and build.authority.db is None
        assert not build.scratch.exists()
    finally:
        build.close()
        work.save(tmp_path / 'cancel-work.json')


@pytest.mark.parametrize('cap', ('observations', 'source_bytes'))
def test_configured_source_turn_limit_is_preserved(tmp_path, monkeypatch, cap):
    reference = capture(tmp_path / 'source', 6, 0)
    with HistoryReader(tmp_path / 'source') as reader:
        values = tuple(value for _, value in reader.events(canonical=True))
        source = Source('source', str(reader.directory), reference.source_cut.source, reader.source_watermark)
    limit = 1 if cap == 'observations' else max(len(encode(raw_evidence(value))) for value in values)
    limits = replace(Limits(), **{cap: limit})
    build = Build(Workspace('limits', str(tmp_path / 'workspace'), (source,),
        (Alignment(1, 'odom/original', 'relative/shared', (0., 0., 0.), 'fixture'),),
        'relative/shared'), 1, limits)
    raw = build.records.raw
    consumed = []
    def observed(value, *args):
        consumed.append(len(encode(value)))
        return raw(value, *args)
    monkeypatch.setattr(build.records, 'raw', observed)
    try:
        for _ in range(2048):
            consumed.clear()
            result = build.advance()
            assert len(consumed) <= limits.observations
            assert sum(consumed) <= limits.source_bytes
            if result is not None and type(result) is not tuple:
                assert result.membership_count == 6
                break
        else:
            raise AssertionError('bounded build did not finish')
    finally:
        build.close()


@pytest.mark.parametrize('fits', (False, True))
def test_historical_contribution_respects_configured_source_bytes(tmp_path, monkeypatch, fits):
    def enlarged(owner, value):
        if value['kind'] == 'history_page':
            geometry = (dict(GEOMETRY[0], sensor_id='sensor' * 1024),)
            page = dict(value['page'], rows=tuple(dict(row, geometry=geometry)
                for row in value['page']['rows']))
            value = dict(value, page=page)
        return request(owner, value)
    monkeypatch.setattr(historical_fixture, 'request', enlarged)
    owner = StoreWorker(dict(directory=tmp_path / 'source'))
    try:
        for number in range(1, 4):
            assert request(owner, state(number, origin=number == 1))['status'] == 'ok'
        job, _, _, _ = staged(owner)
        reference = BundleRef.read(request(owner, dict(kind='history_install', job=job, root='export'))['installed'])
        assert request(owner, dict(kind='status', admission_loss=0, writer_loss=0))['status'] == 'ok'
    finally:
        owner.store.close()
    with HistoryReader(tmp_path / 'source') as reader:
        raw_bytes = max(len(encode(raw_evidence(value))) for _, value in reader.events(canonical=True))
        source = Source('source', str(reader.directory), reference.source_cut.source, reader.source_watermark)
    with BundleReader(tmp_path / 'source', reference) as reader:
        rows = tuple(row for slot in range(len(reader.value['pages'])) for row in reader.page(slot))
    historical_bytes = max(len(encode(row)) for row in rows)
    assert raw_bytes < historical_bytes < Limits().source_bytes
    (tmp_path / 'source-sizes.json').write_text(json.dumps(dict(raw=raw_bytes, historical=historical_bytes)))
    workspace = Workspace('bytes', str(tmp_path / 'workspace'), (source,),
        (Alignment(1, 'odom/original', 'relative/shared', (0., 0., 0.), 'fixture'),), 'relative/shared')
    selection = Selection(workspace)
    try:
        dependencies = finish(selection)
    finally:
        selection.close()
    build = Build(workspace, 1, replace(Limits(), source_bytes=historical_bytes if fits else raw_bytes),
                  dependencies=dependencies)
    def consume():
        for _ in range(2048):
            result = build.advance()
            if result is not None and type(result) is not tuple:
                return result
        raise AssertionError('source input did not finish')
    try:
        if fits:
            assert consume().membership_count == 3
        else:
            with pytest.raises(OverflowError, match='source page full'):
                consume()
            assert build.phase == 'sources'
    finally:
        build.close()
