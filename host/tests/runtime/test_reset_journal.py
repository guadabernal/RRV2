import asyncio
from dataclasses import asdict
import sqlite3

from rrv2.protocol.lifecycle import LifecycleRequest, RequestId
from rrv2.protocol.lifecycle_wire import encode_request
from rrv2.protocol.types import Identity, Revision, Ok, Error
from rrv2.runtime.timing import Source
from rrv2.storage.recorder import Recorder
from rrv2.storage.reset_journal import ResetJournal
import pytest


def record(n=1, status='pending', robot=1):
    source = Source('a'*32, 1, Identity(robot, 2, 3))
    request = LifecycleRequest(source.identity, 'reset', RequestId(n.to_bytes(16, 'little')),
                               expected_epoch=1, revision=Revision(1, 1, bytes(32)))
    return dict(operation=request.id.value.hex(), source=asdict(source),
                expected_epoch=1, revision=asdict(request.revision), body=encode_request(request),
                status=status, reason=None, native_epoch=None, host_odom_epoch=None)


def test_exact_intent_survives_writer_restart_and_conflicts_refuse(tmp_path):
    async def run():
        first = Recorder(tmp_path)
        assert type(await first.astart()) is Ok
        assert await first.reset_journal('read') == Ok(())
        assert await first.reset_journal('put', record()) == Ok(None)
        assert await first.reset_journal('put', record()) == Ok(None)
        assert type(await first.reset_journal('put', record(2))) is Error
        assert type(await first.reset_journal('put', dict(record(), expected_epoch=2))) is Error
        assert (await first.aclose()).settled
        second = Recorder(tmp_path)
        assert type(await second.astart()) is Ok
        assert await second.reset_journal('read') == Ok((record(),))
        assert await second.reset_journal('put', record(status='failed')) == Ok(None)
        assert await second.reset_journal('put', record(2)) == Ok(None)
        assert (await second.aclose()).settled
    asyncio.run(run())


def test_journal_accounts_for_existing_wal_shm_and_transaction_peak(tmp_path):
    budget = 512 * 1024
    journal = ResetJournal(tmp_path, budget)
    assert journal.main_limit * 2 + 65536 <= budget
    assert journal.db.execute('PRAGMA journal_mode').fetchone()[0] == 'delete'
    journal.close()
    (tmp_path/'lifecycle.sqlite-wal').write_bytes(bytes(budget))
    with pytest.raises(OverflowError):
        ResetJournal(tmp_path, budget)


def test_full_disk_rejects_write_on_existing_writer_and_restart_keeps_prior_intent(tmp_path):
    async def run():
        first = Recorder(tmp_path)
        assert type(await first.astart()) is Ok
        assert await first.reset_journal('put', record()) == Ok(None)
        assert (await first.aclose()).settled
        failed = Recorder(tmp_path, fault='disk_full')
        assert type(await failed.astart()) is Ok
        assert type(await failed.reset_journal('put', record(status='failed'))) is Error
        await failed.aclose()
        resumed = Recorder(tmp_path)
        assert type(await resumed.astart()) is Ok
        assert await resumed.reset_journal('read') == Ok((record(),))
        assert (await resumed.aclose()).settled
    asyncio.run(run())


def test_sqlite_capacity_rollback_preserves_exact_prior_intents(tmp_path):
    journal = ResetJournal(tmp_path, 128 * 1024)
    saved = []
    try:
        for robot in range(1, 17):
            value = dict(record(robot, robot=robot), canonical=b'x' * 4608)
            try:
                journal.call(dict(action='put', record=value))
            except sqlite3.OperationalError as error:
                assert 'full' in str(error)
                break
            saved.append(value)
        else:
            pytest.fail('bounded SQLite pages did not fill')
        assert saved and journal.call(dict(action='read')) == saved
        journal.check_usage()
    finally:
        journal.close()
    reopened = ResetJournal(tmp_path, 128 * 1024)
    try:
        assert reopened.call(dict(action='read')) == saved
        reopened.check_usage()
    finally:
        reopened.close()


def test_terminal_retention_is_bounded_and_preserves_unresolved(tmp_path):
    async def run():
        writer = Recorder(tmp_path)
        assert type(await writer.astart()) is Ok
        assert await writer.reset_journal('put', record()) == Ok(None)
        for n in range(2, 140):
            assert await writer.reset_journal('put', record(n, 'failed')) == Ok(None)
        saved = await writer.reset_journal('read')
        assert type(saved) is Ok and len(saved.value) == 129
        assert saved.value[0] == record()
        assert (await writer.aclose()).settled
    asyncio.run(run())


def test_legacy_start_ignores_inactive_lifecycle_state_but_bit11_refuses_corruption(tmp_path):
    from rrv2.runtime.server import FleetServer
    from rrv2.protocol.negotiation import PolicyOptions
    async def run():
        (tmp_path/'lifecycle.sqlite').write_bytes(b'invalid explicit lifecycle journal')
        legacy = FleetServer('0'*32, capture_dir=tmp_path)
        try:
            await legacy.start('127.0.0.1', 0)
            assert legacy.port and not legacy.lifecycle.loaded
        finally:
            await legacy.close()
        enabled = FleetServer('0'*32, capture_dir=tmp_path,
                              protocol_options=PolicyOptions('require_v2', 15 | (1 << 11)))
        with pytest.raises(RuntimeError, match='reset journal'):
            await enabled.start('127.0.0.1', 0)
        assert not enabled.lifecycle.loaded and enabled.close_result.settled
    asyncio.run(run())


@pytest.mark.parametrize('fault', ['malformed', 'schema', 'usage', 'directory_sync', 'close_error'])
def test_failed_construction_closes_the_actual_connection(tmp_path, monkeypatch, fault):
    opened = []
    failure = OSError('injected journal construction failure')
    connect = sqlite3.connect

    class Connection(sqlite3.Connection):
        def execute(self, sql, *args):
            result = super().execute(sql, *args)
            if fault in ('schema', 'close_error') and sql.startswith('CREATE UNIQUE INDEX'):
                raise failure
            return result

        def close(self):
            super().close()
            if fault == 'close_error':
                raise RuntimeError('injected close failure')

    def tracked_connect(*args, **kwargs):
        connection = connect(*args, factory=Connection, **kwargs)
        opened.append(connection)
        return connection

    if fault == 'malformed':
        (tmp_path / 'lifecycle.sqlite').write_bytes(b'invalid explicit lifecycle journal')
    elif fault == 'usage':
        check = ResetJournal.check_usage
        calls = 0

        def fail_usage(self):
            nonlocal calls
            check(self)
            calls += 1
            if calls == 2:
                raise failure
        monkeypatch.setattr(ResetJournal, 'check_usage', fail_usage)
    elif fault == 'directory_sync':
        sync = ResetJournal.sync_directory

        def fail_sync(self):
            sync(self)
            raise failure
        monkeypatch.setattr(ResetJournal, 'sync_directory', fail_sync)

    monkeypatch.setattr(sqlite3, 'connect', tracked_connect)
    with pytest.raises(sqlite3.DatabaseError if fault == 'malformed' else OSError) as caught:
        ResetJournal(tmp_path, 512 * 1024)
    if fault != 'malformed':
        assert caught.value is failure
    assert len(opened) == 1
    with pytest.raises(sqlite3.ProgrammingError, match='closed database'):
        opened[0].execute('SELECT 1')
