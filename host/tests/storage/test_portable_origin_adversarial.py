from dataclasses import replace
from pathlib import Path
import json
import uuid

import pytest

from rrv2.mapping.fusion import Build
from rrv2.mapping.projection import name
from rrv2.mapping.shared_values import Alignment, Limits, Source, Workspace
from rrv2.mapping.values import Observation, ObservationId
from rrv2.storage.bundles import BundleReader, BundleRef, file_name
from rrv2.storage.codec import decode
from rrv2.storage.interchange import import_jsonl
from rrv2.storage.shared_evidence import Selection
from rrv2.storage.store import DurableStore, StoreWorker
from test_historical_bundles import request, staged
from test_historical_work_bounds import Work
from test_portable_bundles import export
from test_portable_origins import build_value, finish, imported
from test_replay_enrichment import state


def install(owner):
    job, _, _, _ = staged(owner)
    result = request(owner, dict(kind='history_install', job=job, root='export'))
    assert result['status'] == 'ok'
    return BundleRef.read(result['installed'])


def workspace_for(tmp_path, files):
    owner = DurableStore(tmp_path / 'destination')
    try:
        for path in (*files, *files):
            import_jsonl(owner, path)
        source = Source('imported', str(owner.directory), owner.source, owner.coverage()['prefix']['through'])
    finally:
        owner.close()
    return Workspace('adversarial', str(tmp_path / 'workspace'), (source,),
        (Alignment(1, 'odom/original', 'relative/shared', (0., 0., 0.), 'fixture'),),
        'relative/shared', -1., -1., 32, 32, .1)


def select(workspace):
    operation = Selection(workspace)
    try:
        return finish(operation)
    finally:
        operation.close()


def test_newest_cut_supersedes_only_its_own_lineage(tmp_path):
    owner = StoreWorker(dict(directory=tmp_path / 'a'))
    try:
        for number in range(1, 4):
            assert request(owner, state(number, origin=number == 1))['status'] == 'ok'
        older = install(owner)
        for number in range(4, 7):
            assert request(owner, state(number))['status'] == 'ok'
        newer = install(owner)
        assert request(owner, dict(kind='status', admission_loss=0, writer_loss=0))['status'] == 'ok'
    finally:
        owner.store.close()
    from test_portable_origins import capture
    foreign = capture(tmp_path / 'b', 3, 12)
    files = tuple(export(tmp_path / label, tmp_path / (label + '.jsonl')) for label in ('a', 'b'))
    workspace = workspace_for(tmp_path, files)
    dependencies = select(workspace)
    assert {ref['digest'] for source in dependencies for ref in source['bundles']} == {newer.digest, foreign.digest}
    assert older.source_cut.through < newer.source_cut.through < foreign.source_cut.through
    revision, members = build_value(workspace, dependencies)
    assert revision.membership_count == len(members) == 6
    assert {member[2] for member in members} == {'non_occupancy'}


def altered_history(directory, different_id):
    owner = StoreWorker(dict(directory=directory))
    try:
        for number in range(1, 7):
            value = state(number, origin=number == 1)
            if number == 1 and different_id:
                definition = dict(value['projection_definition'], parameters=('alternate',))
                value = dict(value, projection_definition=definition,
                    observation=replace(Observation.read(value['observation']),
                                        projection=name(definition), pose=(1., 0., 0.)).value())
            assert request(owner, value)['status'] == 'ok'
        job, prefix, pages, checkpoint = staged(owner)
        if not different_id:
            job = uuid.uuid4().hex
            assert request(owner, dict(kind='history_begin', job=job, prefix=prefix, robot=1))['status'] == 'ok'
            for slot, page in enumerate(pages):
                rows = tuple(dict(row, observation=dict(row['observation'],
                    pose=(row['observation']['pose'][0] + 1., 0., 0.))) for row in page['rows'])
                assert request(owner, dict(kind='history_page', job=job, slot=slot,
                    page=dict(version=1, rows=rows)))['status'] == 'ok'
            assert request(owner, dict(kind='history_checkpoint', job=job, checkpoint=checkpoint))['status'] == 'ok'
            for _ in range(len(pages) * 32 + 8):
                verified = request(owner, dict(kind='history_verify', job=job))
                assert verified['status'] == 'ok'
                if verified['verified']:
                    break
            assert verified['verified']
        result = request(owner, dict(kind='history_install', job=job, root='export'))
        assert result['status'] == 'ok'
        reference = BundleRef.read(result['installed'])
        assert request(owner, dict(kind='status', admission_loss=0, writer_loss=0))['status'] == 'ok'
    finally:
        owner.store.close()
    with BundleReader(directory, reference) as reader:
        rows = tuple(row for slot in range(len(reader.value['pages'])) for row in reader.page(slot))
    return reference, rows


@pytest.mark.parametrize('different_id', (False, True))
def test_positive_history_ambiguity_is_order_independent(tmp_path, different_id):
    from test_portable_origins import capture
    original = capture(tmp_path / 'a', 6, 0)
    alternative, rows = altered_history(tmp_path / 'b', different_id)
    with BundleReader(tmp_path / 'a', original) as reader:
        original_rows = tuple(row for slot in range(len(reader.value['pages'])) for row in reader.page(slot))
    assert (original_rows[-1]['observation']['projection'] != rows[-1]['observation']['projection']) is different_id
    assert original_rows[-1]['observation']['pose'] != rows[-1]['observation']['pose']
    files = tuple(export(tmp_path / label, tmp_path / (label + '.jsonl')) for label in ('a', 'b'))
    outputs = []
    for index, order in enumerate((files, files[::-1])):
        workspace = workspace_for(tmp_path / str(index), order)
        dependencies = select(workspace)
        assert {ref['digest'] for source in dependencies for ref in source['bundles']} == {original.digest, alternative.digest}
        revision, members = build_value(workspace, dependencies)
        assert revision.membership_count == 6
        assert sum(member[2] == 'projection_conflict' for member in members) >= 5
        assert not any(member[2] == 'conflict' for member in members)
        outputs.append((revision.occupancy, revision.conflicts, members))
    assert outputs[0] == outputs[1]


def test_many_compatible_origins_refuse_existing_projection_capacity(tmp_path, monkeypatch):
    files = []
    for index in range(17):
        directory = tmp_path / ('origin' + str(index))
        owner = StoreWorker(dict(directory=directory))
        try:
            value = state(1, origin=True)
            observation = replace(Observation.read(value['observation']),
                                  id=ObservationId(1, 2, 'state', index + 1))
            definition = dict(value['projection_definition'], origin=observation.id.key)
            value = dict(value, projection_definition=definition,
                         observation=replace(observation, projection=name(definition)).value())
            assert request(owner, value)['status'] == 'ok'
            target = dict(state(2), observation=replace(Observation.read(state(2)['observation']),
                id=ObservationId(1, 2, 'state', 1000)).value())
            assert request(owner, target)['status'] == 'ok'
            install(owner)
            assert request(owner, dict(kind='status', admission_loss=0, writer_loss=0))['status'] == 'ok'
        finally:
            owner.store.close()
        files.append(export(directory, tmp_path / ('origin' + str(index) + '.jsonl')))
    workspace = workspace_for(tmp_path, tuple(files))
    dependencies = select(workspace)
    assert sum(len(source['bundles']) for source in dependencies) == 17
    work = Work(monkeypatch, source_io=True)
    build = Build(workspace, 1, Limits(), dependencies=dependencies)
    try:
        with pytest.raises(OverflowError, match='projection evidence full'):
            finish(build, work)
        assert build.phase == 'sources'
        assert all(reader.page is None for reader in build.evidence.readers)
        assert max(turn['total'] for turn in work.requests) <= 32
    finally:
        build.close()
        work.save(tmp_path / 'capacity-work.json')
    assert not build.scratch.exists()


@pytest.mark.parametrize('fault', ('page', 'cut'))
def test_provisional_page_rechecks_bytes_and_permission(tmp_path, monkeypatch, fault):
    import sqlite3
    workspace, _ = imported(tmp_path)
    dependencies = select(workspace)
    work = Work(monkeypatch, source_io=True)
    build = Build(workspace, 1, Limits(), dependencies=dependencies)
    try:
        for _ in range(1024):
            assert work.run('provisional proof', build.advance) is None
            assert build.source_budget.used >= work.requests[-1]['total']
            if any(reader.page is not None and reader.phase == 'source' for reader in build.evidence.readers):
                break
        else:
            raise AssertionError('provisional proof was not reached')
        assert all(len(decode(row[0])) == 3 for row in build.db.execute('SELECT value FROM records'))
        with pytest.raises((BlockingIOError, OSError)):
            DurableStore(workspace.sources[0].directory)
        if fault == 'page':
            current = next(reader for reader in build.evidence.readers if reader.page is not None)
            reference = BundleRef.read(current.references[current.reference_index])
            with BundleReader(workspace.sources[0].directory, reference) as reader:
                path = Path(workspace.sources[0].directory) / file_name('page', reader.value['pages'][0])
            path.write_bytes(b'corrupt')
        else:
            database = Path(workspace.sources[0].directory) / 'capture.sqlite'
            query = 'SELECT mutation FROM capture_epochs WHERE epoch=(SELECT epoch FROM capture_current)'
            def immutable_mutation():
                connection = sqlite3.connect(database.as_uri() + '?mode=ro&immutable=1', uri=True)
                try:
                    return connection.execute(query).fetchone()[0]
                finally:
                    connection.close()
            before = immutable_mutation()
            db = sqlite3.connect(database)
            try:
                db.execute('UPDATE capture_epochs SET mutation=mutation+1')
                db.commit()
                unclosed = immutable_mutation()
            finally:
                db.close()
            closed = immutable_mutation()
            (tmp_path / 'cut-visibility.json').write_text(json.dumps(
                dict(before=before, unclosed=unclosed, closed=closed)))
            assert unclosed == before and closed == before + 1
        with pytest.raises(ValueError):
            finish(build, work)
        assert all(reader.page is None for reader in build.evidence.readers)
        assert all(len(decode(row[0])) == 3 for row in build.db.execute('SELECT value FROM records'))
        assert max(turn['total'] for turn in work.requests) <= 32
    finally:
        build.close()
        work.save(tmp_path / 'mutation-work.json')
