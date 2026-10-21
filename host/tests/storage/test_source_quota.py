import os
from pathlib import Path
import sqlite3

import pytest

from rrv2.storage.accounting import Footprint
from rrv2.storage.ownership import mutating
from rrv2.storage.store import DurableStore, StoreWorker, usage
from test_historical_bundle_inventory import collect, install, seed
from test_historical_bundles import request
from test_replay_enrichment import state
from test_historical_work_bounds import Work
from test_shared_commit import members


def test_certified_source_writes_do_not_scan_retained_files(tmp_path, monkeypatch):
    owner = StoreWorker(dict(directory=tmp_path))
    try:
        seed(owner, 32)
        install(owner, 'retained')

        def unexpected(*args):
            pytest.fail('certified source write traversed retained files')

        with monkeypatch.context() as patch:
            patch.setattr(os, 'scandir', unexpected)
            patch.setattr(Footprint, 'measure', unexpected)
            for number in range(33, 41):
                result = request(owner, state(number))
                assert result['status'] == 'ok' and result['inserted']
            result = request(owner, state(40))
            assert result['status'] == 'ok' and not result['inserted']
            assert owner.store.db.execute('SELECT count(*) FROM events').fetchone() == (40,)
            assert owner.store.db.execute('SELECT sum(count) FROM deliveries').fetchone() == (41,)
        assert owner.store.measure() == usage(tmp_path)
    finally:
        owner.store.close()


@pytest.mark.parametrize('change', ['absent', 'external', 'unknown_history'])
def test_uncertified_raw_admission_refuses_and_preserves_loss(tmp_path, monkeypatch, change):
    work = Work(monkeypatch, source_io=True)
    owner = StoreWorker(dict(directory=tmp_path))
    try:
        seed(owner)
        if change == 'absent':
            owner.store.footprint.invalidate()
        else:
            name = 'foreign.bin' if change == 'external' else 'history-page-' + 'f' * 64 + '.chunk'
            (tmp_path / name).write_bytes(b'unowned')
        before = owner.store.db.execute('SELECT count(*) FROM events').fetchone()
        refused = request(owner, state(4))
        assert refused['status'] == 'full' and not refused['coverage']['healthy']
        assert owner.incomplete and owner.failures == 1
        assert owner.store.db.execute('SELECT count(*) FROM events').fetchone() == before
        collect(owner)
        if change == 'unknown_history':
            with pytest.raises(OverflowError, match='reconciliation'):
                owner.store.measure()
            assert request(owner, state(4))['status'] == 'full'
        else:
            assert owner.store.measure() == usage(tmp_path)
            accepted = request(owner, state(4))
            assert accepted['status'] == 'ok' and accepted['inserted']
            assert not accepted['coverage']['healthy'] and owner.incomplete
    finally:
        work.save(tmp_path / 'work.json')
        owner.store.close()


@pytest.mark.parametrize('foreign', [False, True])
def test_fixed_namespace_change_requires_bounded_reconciliation(tmp_path, monkeypatch, foreign):
    work = Work(monkeypatch, source_io=True)
    owner = StoreWorker(dict(directory=tmp_path / 'capture'))
    directory = tmp_path / 'shared'

    def reconcile():
        for _ in range(64):
            result = request(owner, dict(kind='shared_reconcile', directory=str(directory)))
            assert result['status'] == 'ok'
            if not result['progress']:
                return
        pytest.fail('shared reconciliation did not converge')

    try:
        reconcile()
        assert owner.shared.initialized
        assert request(owner, dict(kind='shared_budget', directory=str(directory),
                                   scratch_bytes=1024 * 1024))['status'] == 'ok'
        scratch = directory / '.shared-build.sqlite'
        scratch.write_bytes(bytes(8192))
        if foreign:
            (directory / 'foreign.bin').write_bytes(bytes(4096))
        with pytest.raises(OverflowError, match='reconciliation'):
            owner.shared.measure()
        reconcile()
        assert owner.shared.measure() == usage(directory) + owner.shared.scratch_bytes - 8192
        scratch.unlink()
        with pytest.raises(OverflowError, match='reconciliation'):
            owner.shared.measure()
        reconcile()
        assert owner.shared.measure() == usage(directory) + owner.shared.scratch_bytes
        assert work.requests and max(row['total'] for row in work.requests) <= 32
    finally:
        work.save(tmp_path / 'work.json')
        if owner.shared is not None:
            owner.shared.close()
        owner.store.close()


@pytest.mark.parametrize('change', ['scratch', 'foreign', 'unknown_history', 'quota', 'wal'])
def test_membership_reconciles_before_publication(tmp_path, monkeypatch, change):
    work = Work(monkeypatch, source_io=True)
    owner = StoreWorker(dict(directory=tmp_path / 'capture', quota=2 * 1024 * 1024))
    directory = tmp_path / 'shared'
    reader = None
    try:
        for _ in range(64):
            result = request(owner, dict(kind='shared_reconcile', directory=str(directory)))
            assert result['status'] == 'ok'
            if not result['progress']:
                break
        else:
            pytest.fail('shared opening did not converge')
        assert request(owner, dict(kind='shared_budget', directory=str(directory),
                                   scratch_bytes=1024 * 1024))['status'] == 'ok'
        (directory / '.shared-build.sqlite').write_bytes(bytes(8192))
        if change != 'scratch':
            for number in range(40):
                (directory / f'foreign-{number}.bin').write_bytes(bytes(103))
        if change == 'unknown_history':
            (directory / ('history-page-' + 'f' * 64 + '.chunk')).write_bytes(b'unowned')
        if change == 'quota':
            (directory / 'pressure.bin').write_bytes(bytes(owner.shared.quota))
        if change == 'wal':
            reader = sqlite3.connect(directory / 'capture.sqlite')
            reader.execute('BEGIN')
            reader.execute('SELECT * FROM capture_status').fetchall()
            with mutating(owner.shared):
                owner.shared.db.execute('PRAGMA busy_timeout=0')
                owner.shared.db.execute('PRAGMA user_version=1')
        page = dict(kind='shared_membership', directory=str(directory), members=members())
        account = owner.shared.footprint
        for turn in range(64):
            certified = account.version == account.stamp() and not account.invalid_history
            result = request(owner, page)
            table = owner.shared.db.execute("SELECT 1 FROM sqlite_master WHERE name='shared_membership'").fetchone()
            rows = owner.shared.db.execute('SELECT count(*) FROM shared_membership').fetchone()[0] if table else 0
            if not certified:
                assert rows == 0 and not result.get('digest')
            if turn == 0:
                assert result['status'] == 'ok' and result['progress'] and table is None
            if result['status'] != 'ok' or not result.get('progress'):
                break
        else:
            pytest.fail('membership reconciliation did not converge')
        if change in ('unknown_history', 'quota', 'wal'):
            assert result['status'] == 'full' and rows == 0
            assert owner.shared.db.execute('SELECT count(*) FROM chunks').fetchone() == (0,)
            if change == 'unknown_history':
                assert account.invalid_history
                with pytest.raises(OverflowError, match='reconciliation'):
                    owner.shared.measure()
            else:
                assert owner.shared.measure() == usage(directory) + owner.shared.scratch_bytes - 8192
                if change == 'quota':
                    assert owner.shared.measure() > owner.shared.quota
                else:
                    assert (directory / 'capture.sqlite-wal').stat().st_size > 0
        else:
            assert result['status'] == 'ok' and rows == 1 and result['digest']
            assert owner.shared.measure() == usage(directory) + owner.shared.scratch_bytes - 8192
        assert owner.store.db.execute('SELECT count(*) FROM events').fetchone() == (0,)
        assert not owner.incomplete and owner.failures == 0
        assert work.requests and max(row['total'] for row in work.requests) <= 32
    finally:
        work.save(tmp_path / 'work.json')
        if reader is not None:
            reader.close()
        if owner.shared is not None:
            owner.shared.close()
        owner.store.close()


@pytest.mark.parametrize('stage', ['before_file', 'file', 'fsync', 'rename', 'index', 'commit'])
def test_failed_source_write_keeps_physical_charge(tmp_path, monkeypatch, stage):
    store = DurableStore(tmp_path)
    try:
        assert store.commit(state(1, origin=True))['inserted']

        def fail(name):
            if name == stage:
                raise OSError('injected write failure')

        monkeypatch.setattr(store, 'boundary', fail)
        with pytest.raises(OSError, match='injected'):
            store.commit(state(2))
        assert store.measure() == usage(tmp_path)
        assert store.db.execute('SELECT count(*) FROM events').fetchone() == (2 if stage == 'commit' else 1,)
        monkeypatch.setattr(store, 'boundary', lambda name: None)
        assert store.commit(state(2))['status'] == 'ok'
        assert store.measure() == usage(tmp_path)
        store.close()
        store = DurableStore(tmp_path)
        assert store.measure() == usage(tmp_path)
        assert store.db.execute('SELECT count(*) FROM events').fetchone() == (2,)
    finally:
        store.close()


def test_partial_source_file_is_charged_and_retry_does_not_double_count(tmp_path, monkeypatch):
    store = DurableStore(tmp_path)
    opened = Path.open

    class Partial:
        def __init__(self, stream):
            self.stream, self.wrote = stream, False
        def __enter__(self):
            return self
        def __exit__(self, *args):
            self.stream.close()
        def write(self, value):
            if self.wrote:
                raise OSError('partial source write')
            self.wrote = True
            return self.stream.write(value[:17])

    def partial(path, mode='r', *args, **kwargs):
        stream = opened(path, mode, *args, **kwargs)
        return Partial(stream) if path.suffix == '.tmp' and mode == 'wb' else stream

    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, 'open', partial)
            with pytest.raises(OSError, match='partial source'):
                store.commit(state(1))
        temporary, = tmp_path.glob('*.tmp')
        assert temporary.stat().st_size == 17
        assert store.measure() == usage(tmp_path)
        assert store.commit(state(1))['inserted']
        assert not temporary.exists() and store.measure() == usage(tmp_path)
    finally:
        store.close()


def test_fixed_sqlite_lifecycle_and_reopen_refresh_physical_charge(tmp_path):
    store = DurableStore(tmp_path)
    try:
        store.commit(state(1))
        with mutating(store), store.db:
            store.db.execute("UPDATE capture_status SET state='incomplete'")
        assert (tmp_path / 'capture.sqlite-wal').stat().st_size > 0
        assert store.measure() == usage(tmp_path)
        store._checkpoint()
        assert (tmp_path / 'capture.sqlite-wal').stat().st_size == 0
        assert store.measure() == usage(tmp_path)
        store.close()
        (tmp_path / 'interrupted.tmp').write_bytes(b'partial')
        store = DurableStore(tmp_path)
        assert store.measure() == usage(tmp_path)
        assert store.commit(state(2))['inserted']
        assert store.measure() == usage(tmp_path)
    finally:
        store.close()
