import asyncio
from dataclasses import asdict

import pytest

from rrv2.protocol.types import Code, Error, Ok
from rrv2.storage.bundles import BundleRef, SourceCut
from rrv2.storage.codec import decode, encode
from rrv2.storage.coverage import MARKER_EXCLUDED_REQUESTS
from rrv2.storage.publication import SharedAttempt, envelope
from rrv2.storage.recorder import Recorder
from rrv2.storage.store import HistoryReader, StoreWorker
from test_historical_bundles import Pipeline
from test_historical_work_bounds import Work
from test_replay_enrichment import state
from test_shared_commit import members
from test_shared_publication_lifecycle import revision
from test_storage_coverage import certified, request


async def received(recorder, value):
    future = asyncio.get_running_loop().create_future()
    assert type(recorder.submit(value, future.set_result)) is Ok
    return await asyncio.wait_for(future, 5)


def capture_requests(recorder, monkeypatch):
    requests = []
    submit = recorder.worker.submit

    def submitted(raw):
        requests.append(decode(raw, 4 * 1024 * 1024, 32768))
        return submit(raw)

    monkeypatch.setattr(recorder.worker, 'submit', submitted)
    return requests


@pytest.mark.parametrize('kind,phase', [(kind, None) for kind in (
    'shared_revision', 'shared_membership', 'shared_budget', 'shared_prepare', 'shared_pin',
    'shared_abandon', 'shared_reconcile', 'shared_barrier', 'history_cancel', 'history_release',
    'history_collect')] + [
    ('shared_revision', phase) for phase in ('committed', 'repair', 'recovery_membership')])
def test_explicit_marker_refuses_before_owners_and_recovery(tmp_path, monkeypatch, kind, phase):
    work = Work(monkeypatch, source_io=True)
    owner = StoreWorker(dict(directory=tmp_path / 'capture'))
    directory = str(tmp_path / 'workspace')
    try:
        for _ in range(128):
            initialized = request(owner, dict(kind='shared_reconcile', directory=directory))
            assert initialized['status'] == 'ok'
            if not initialized['progress']:
                break
        else:
            pytest.fail('workspace initialization did not settle')
        cut = owner.last_ticket
        barrier = request(owner, dict(kind='shared_barrier', directory=directory, cut=cut))
        assert barrier['status'] == 'ok' and barrier['barrier'] == cut
        assert owner.last_budget.used >= work.requests[-1]['total']
        prefix = owner.store.coverage()['prefix']
        reference = BundleRef(b'r' * 32, 1, SourceCut(owner.store.source, owner.store.epoch, 0, 0))
        attempt = SharedAttempt(owner.shared.source, directory, owner.shared.storage,
                                owner.shared.database, owner.shared.epoch, 'a' * 32)
        publication = envelope(attempt, (dict(directory=str(owner.store.directory),
            storage=owner.store.storage, capture=owner.store.source, bundles=(reference.value(),)),))
        values = dict(
            shared_revision=dict(revision=asdict(revision(owner, 1)), prefixes=()),
            shared_membership=dict(members=members()),
            shared_budget=dict(scratch_bytes=1024),
            shared_prepare=dict(attempt='b' * 32, dependencies=()),
            shared_pin=dict(publication=publication, slot=0, prefix=prefix),
            shared_abandon=dict(attempt=attempt.value()), shared_reconcile={},
            shared_barrier=dict(cut=owner.last_ticket), history_cancel=dict(job='c' * 32),
            history_release=dict(root='ordinary', digest=reference.digest), history_collect={})
        cursor = None if phase is None else dict(phase=phase)
        owner.shared.revision_cursor = cursor
        changed = owner.store.db.total_changes, owner.shared.db.total_changes

        def forbidden(*args, **kwargs):
            raise AssertionError('marker refusal acquired mutation ownership')

        with monkeypatch.context() as guard:
            guard.setattr(owner.store.ownership, 'exclusive', forbidden)
            guard.setattr(owner.shared.ownership, 'exclusive', forbidden)
            result = request(owner, dict(kind=kind, directory=directory, **values[kind],
                coverage_loss=dict(epoch=owner.store.epoch, serial=1, reason='fixture_parent_loss')))
        assert result['status'] == 'failed' and not result['inserted']
        assert not result['coverage']['healthy'] and 'recovery_error' not in result
        assert result['ticket'] == owner.last_ticket
        assert changed == (owner.store.db.total_changes, owner.shared.db.total_changes)
        assert owner.shared.revision_cursor is cursor
        assert owner.store.db.execute("SELECT count(*) FROM events WHERE kind='coverage_loss'").fetchone() == (0,)
        assert work.requests[-1]['total'] == owner.last_budget.used == 2
        work.save(tmp_path / 'work.json')
    finally:
        if owner.shared is not None:
            owner.shared.revision_cursor = None
            owner.shared.close()
        owner.store.close()


@pytest.mark.parametrize('persist', ['raw', 'status'])
def test_shared_receipt_preserves_pending_marker_and_local_revocation(tmp_path, monkeypatch, persist):
    async def run():
        recorder = Recorder(tmp_path / 'capture')
        try:
            assert type(await recorder.astart()) is Ok
            assert type(recorder.offer_replay(state(1))) is Ok
            assert type(await recorder.flush()) is Ok
            prefix = await certified(recorder)
            requests = capture_requests(recorder, monkeypatch)
            directory = str(tmp_path / 'workspace')
            for _ in range(128):
                result = await received(recorder, dict(kind='shared_reconcile', directory=directory))
                assert result['status'] == 'ok'
                if not result['progress']:
                    break
            else:
                pytest.fail('workspace initialization did not settle')
            recorder.coverage.quarantine('fixture_parent_loss')
            marker = dict(recorder.coverage.marker)
            assert not recorder.coverage.accepts(prefix)
            cut = recorder.count
            result = await received(recorder, dict(kind='shared_barrier', directory=directory, cut=cut))
            assert result['status'] == 'ok' and result['barrier'] == cut and result['ticket'] == cut + 1
            assert 'coverage_loss' not in requests[-1]
            assert recorder.coverage.marker == marker and recorder.coverage.state == 'quarantined'
            with HistoryReader(recorder.path) as reader:
                assert reader.db.execute("SELECT count(*) FROM events WHERE kind='coverage_loss'").fetchone() == (0,)
            count = recorder.count
            for value in (dict(kind='shared_revision', prefixes=(prefix.value(),)),
                          dict(kind='shared_pin', prefix=prefix.value())):
                refused = recorder.submit(dict(value, directory=directory))
                assert type(refused) is Error and refused.code is Code.NOT_READY
                assert recorder.count == count
            for value in (dict(kind='shared_revision', prefixes=({},)),
                          dict(kind='shared_pin', prefix={}),
                          dict(kind='shared_revision', prefixes=(prefix.value(), prefix.value()))):
                refused = recorder.submit(dict(value, directory=directory))
                assert type(refused) is Error and refused.code is Code.INVALID
                assert recorder.count == count
            if persist == 'raw':
                for number in range(2):
                    result = await received(recorder, dict(kind='event', record=dict(after_loss=number)))
                    assert result['status'] == 'ok' and result['inserted']
                    assert requests[-1]['coverage_loss'] == marker
                with HistoryReader(recorder.path) as reader:
                    rows = list(reader.events())
                    assert [value['kind'] for _, value in rows] == ['observation', 'coverage_loss', 'event', 'event']
                    assert rows[1][1]['marker'] == marker
                    assert result['ordinal'] == rows[-1][0]
                refused = await received(recorder, dict(kind='history_begin', job='f' * 32,
                                                        prefix=prefix.value(), robot=1))
                assert refused['status'] != 'ok' and requests[-1]['coverage_loss'] == marker
                assert not recorder.coverage.accepts(prefix)
        finally:
            closed = await recorder.aclose()
            assert closed.settled and not closed.complete and recorder.worker.task.done()
        with HistoryReader(recorder.path) as reader:
            assert reader.completeness['state'] == 'incomplete'
            assert reader.db.execute("SELECT count(*) FROM events WHERE kind='coverage_loss'").fetchone() == (1,)
        reopened = StoreWorker(dict(directory=recorder.path))
        try:
            assert not reopened.store.coverage()['healthy']
        finally:
            reopened.store.close()
    asyncio.run(run())


def test_actual_quarantine_cancels_durable_history_job(tmp_path):
    async def run():
        pipeline = Pipeline(tmp_path)
        try:
            await pipeline.start()

            def intercept(value):
                if value['kind'] == 'history':
                    pipeline.recorder.coverage.quarantine('fixture_parent_loss')

            operation, completed = pipeline.begin(intercept=intercept)
            status, _, prefix, reference = await asyncio.wait_for(completed, 5)
            assert status == 'retired' and reference is None and operation.finished
            assert not pipeline.recorder.coverage.accepts(prefix)
            assert type(await pipeline.recorder.flush()) is Ok
            assert list(pipeline.recorder.results.values())[-1]['status'] == 'ok'
            with HistoryReader(pipeline.recorder.path) as reader:
                assert reader.db.execute('SELECT state FROM historical_jobs WHERE id=?',
                                         (operation.job,)).fetchone() == ('cancelled',)
                assert reader.db.execute('SELECT count(*) FROM historical_bundles').fetchone() == (0,)
                assert reader.db.execute("SELECT count(*) FROM events WHERE kind='coverage_loss'").fetchone() == (0,)
        finally:
            await pipeline.close()
    asyncio.run(run())


def test_quarantined_cleanup_preserves_shared_pin_and_matching_root(tmp_path, monkeypatch):
    async def run():
        pipeline = Pipeline(tmp_path)
        try:
            await pipeline.start()
            status, _, prefix, reference = await pipeline.reconstruct()
            assert status == 'ok'
            recorder = pipeline.recorder
            requests = capture_requests(recorder, monkeypatch)
            assert (await received(recorder, dict(kind='history_pin', root='ordinary',
                                                  reference=reference.value())))['status'] == 'ok'
            attempt = SharedAttempt('a' * 32, str(tmp_path / 'workspace'), (1, 2), (3, 4), 'b' * 32, 'c' * 32)
            token = attempt.token(reference.digest)
            assert (await received(recorder, dict(kind='history_pin', root=token,
                reference=reference.value(), shared_attempt=attempt.value())))['status'] == 'ok'
            recorder.coverage.quarantine('fixture_parent_loss')
            assert not recorder.coverage.accepts(prefix)
            marker = dict(recorder.coverage.marker)
            assert (await received(recorder, dict(kind='history_release', root='ordinary', digest=b'z' * 32)))['status'] == 'ok'
            with HistoryReader(recorder.path) as reader:
                assert reader.db.execute('SELECT digest FROM historical_roots WHERE token=?', ('ordinary',)).fetchone() == (reference.digest,)
            protected = await received(recorder, dict(kind='history_release', root=token, digest=reference.digest))
            assert protected['status'] == 'failed'
            assert (await received(recorder, dict(kind='history_release', root='ordinary', digest=reference.digest)))['status'] == 'ok'
            for _ in range(128):
                result = await received(recorder, dict(kind='history_collect'))
                assert result['status'] == 'ok'
                if not result['progress']:
                    break
            else:
                pytest.fail('historical collection did not settle')
            assert recorder.coverage.marker == marker and recorder.coverage.state == 'quarantined'
            assert all('coverage_loss' not in value for value in requests if value['kind'] in MARKER_EXCLUDED_REQUESTS)
            with HistoryReader(recorder.path) as reader:
                assert reader.db.execute('SELECT digest FROM historical_roots WHERE token=?', ('ordinary',)).fetchone() is None
                assert reader.db.execute('SELECT digest FROM historical_roots WHERE token=?', (token,)).fetchone() == (reference.digest,)
                assert reader.db.execute('SELECT installation FROM historical_shared_pins WHERE token=?', (token,)).fetchone() == (encode(attempt.value()),)
                assert reader.db.execute("SELECT count(*) FROM events WHERE kind='coverage_loss'").fetchone() == (0,)
        finally:
            await pipeline.close()
    asyncio.run(run())
