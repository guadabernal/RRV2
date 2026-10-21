"""Source ownership and sealed proof behavior at the storage boundary."""
from dataclasses import replace
from pathlib import Path
import sqlite3
import os
import json
import signal
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from rrv2.storage.accounting import Budget
from rrv2.storage.coverage import Prefix
from rrv2.storage.ownership import SourceOwnership, mutating
from rrv2.storage.source_authority import SourceAuthority, SourceFact, bind_sources
from rrv2.storage.store import DurableStore


def sealed(tmp_path, suffix=0, raw=True):
    directory = tmp_path / 'source'
    store = DurableStore(directory)
    if raw:
        store.commit(dict(kind='derived', data=0))
        with mutating(store), store.db:
            store.db.execute("UPDATE events SET kind='observation' WHERE ordinal=1")
            store.db.execute('UPDATE capture_epochs SET through=1 WHERE epoch=?', (store.epoch,))
    for index in range(suffix):
        store.commit(dict(kind='derived', data=index))
    store.commit(dict(kind='status', admission_loss=0, writer_loss=0))
    prefix = Prefix.read(store.coverage()['prefix'])
    fact = SourceFact('source', str(directory), store.source, store.storage, store.database,
                      prefix.epoch, prefix.mutation, prefix.through)
    store.close()
    return fact


def candidate(facts):
    sources = tuple(SimpleNamespace(name=f.name, directory=f.directory, capture=f.capture,
                                    watermark=f.through) for f in facts)
    workspace = SimpleNamespace(sources=sources, selection=b'x' * 32)
    revision = SimpleNamespace(selection=workspace.selection,
        sources=tuple((f.name, f.capture, f.through, 'complete', 0, 0) for f in facts))
    return workspace, revision


def authority(facts, *, deadline=None):
    workspace, revision = candidate(facts)
    return SourceAuthority('operation', workspace, revision, facts, None,
                           time.monotonic() + 10 if deadline is None else deadline)


def prove(owner, limit=100):
    states = []
    for _ in range(limit):
        budget = Budget(terminal=1)
        state = owner.advance('operation', budget)
        budget.receipt()
        assert budget.used <= 32
        assert owner.db is None or not owner.db.in_transaction
        states.append(state)
        if state in ('complete', 'refused_draining'):
            return states
    pytest.fail('proof did not finish within finite fixture allowance')


def drain(owner):
    budget = Budget(terminal=1)
    assert owner.drain(budget) == 'closed'
    budget.receipt()
    assert not owner.locks and owner.db is None


def test_missing_reader_never_creates_database(tmp_path):
    with pytest.raises(FileNotFoundError):
        SourceOwnership(tmp_path)
    assert not (tmp_path / 'capture.sqlite').exists()


def test_existing_constructor_busy_has_no_database_effects(tmp_path):
    fact = sealed(tmp_path)
    owner = authority((fact,))
    assert prove(owner)[-1] == 'complete'
    path = Path(fact.directory) / 'capture.sqlite'
    before = path.read_bytes()
    with pytest.raises(BlockingIOError):
        DurableStore(fact.directory)
    assert path.read_bytes() == before
    owner.cancel()
    drain(owner)
    reopened = DurableStore(fact.directory)
    reopened.close()


def test_independent_open_and_reentrant_mutation(tmp_path):
    first = DurableStore(tmp_path / 'source')
    second = DurableStore(tmp_path / 'source')
    try:
        with mutating(first):
            first.commit(dict(kind='derived', data=1))
            with pytest.raises(BlockingIOError):
                second.commit(dict(kind='derived', data=2))
        with pytest.raises(OverflowError, match='reconciliation'):
            second.commit(dict(kind='derived', data=2))
        second.close()
        second = DurableStore(tmp_path / 'source')
        assert second.commit(dict(kind='derived', data=2))['status'] == 'ok'
    finally:
        second.close()
        first.close()


def test_low_level_write_without_owner_is_refused(tmp_path):
    store = DurableStore(tmp_path / 'source')
    try:
        with pytest.raises(sqlite3.DatabaseError):
            store.db.execute("UPDATE capture_status SET state='incomplete'")
        with mutating(store), store.db:
            store.db.execute("UPDATE capture_status SET state='incomplete'")
        with pytest.raises(sqlite3.DatabaseError):
            store.db.execute("UPDATE capture_status SET state='incomplete'")
    finally:
        store.close()


def test_cross_process_writer_refuses_held_source(tmp_path):
    fact = sealed(tmp_path)
    owner = authority((fact,))
    try:
        assert prove(owner)[-1] == 'complete'
        script = '''
import sys
from rrv2.storage.store import DurableStore
try:
    DurableStore(sys.argv[1])
except BlockingIOError:
    sys.exit(23)
sys.exit(1)
'''
        child = subprocess.Popen([sys.executable, '-c', script, fact.directory],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        registry = os.environ.get('OWNERSHIP_CHILDREN')
        if registry:
            with open(registry, 'a') as stream:
                stream.write(json.dumps(dict(pid=child.pid, pgid=os.getpgid(child.pid))) + '\n')
        try:
            stdout, stderr = child.communicate(timeout=5)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=2)
        result = SimpleNamespace(returncode=child.returncode, stderr=stderr)
        assert result.returncode == 23, result.stderr
    finally:
        owner.cancel()
        drain(owner)


@pytest.mark.parametrize('raw,suffix', [(False, 0), (False, 40), (True, 40)])
def test_reverse_raw_maximum_and_single_connection(tmp_path, raw, suffix):
    fact = sealed(tmp_path, suffix, raw)
    owner = authority((fact,))
    try:
        states = prove(owner)
        assert states[-1] == 'complete', owner.error
        if suffix:
            assert states.count('proving') >= 5
        assert owner.consume('operation', lambda: 'released') == 'released'
        assert owner.state == 'committed_draining'
    finally:
        if owner.state != 'committed_draining':
            owner.cancel()
        drain(owner)


@pytest.mark.parametrize('claimed', [0, 99])
def test_stale_sealed_through_refuses(tmp_path, claimed):
    fact = sealed(tmp_path, 40)
    with sqlite3.connect(Path(fact.directory) / 'capture.sqlite') as db:
        db.execute('UPDATE capture_epochs SET through=? WHERE epoch=?', (claimed, fact.epoch))
    db.close()
    owner = authority((replace(fact, through=claimed),))
    assert prove(owner)[-1] == 'refused_draining'
    assert 'raw maximum' in owner.error
    drain(owner)


def test_changed_database_and_original_expiry_refuse(tmp_path):
    fact = sealed(tmp_path)
    owner = authority((fact,), deadline=time.monotonic() - 1)
    assert prove(owner)[-1] == 'refused_draining'
    drain(owner)
    path = Path(fact.directory) / 'capture.sqlite'
    replacement = path.with_suffix('.replacement')
    replacement.write_bytes(path.read_bytes())
    replacement.replace(path)
    owner = authority((fact,))
    assert prove(owner)[-1] == 'refused_draining'
    drain(owner)


def test_same_inode_different_sqlite_namespace_refuses(tmp_path):
    fact = sealed(tmp_path)
    alias = replace(fact, name='alias', directory=str(tmp_path / 'other'))
    workspace, revision = candidate((fact, alias))
    with pytest.raises(ValueError, match='namespace'):
        bind_sources(workspace, revision, (fact, alias), None)


def test_revision_vector_must_match_entire_workspace(tmp_path):
    fact = sealed(tmp_path)
    workspace, revision = candidate((fact,))
    revision.sources = ((fact.name, 'a' * 32, fact.through, 'complete', 0, 0),)
    with pytest.raises(ValueError, match='vector'):
        bind_sources(workspace, revision, (fact,), None)


def test_cancel_after_proof_prevents_consume(tmp_path):
    owner = authority((sealed(tmp_path),))
    assert prove(owner)[-1] == 'complete'
    owner.cancel('parent generation changed')
    with pytest.raises(ValueError, match='incomplete'):
        owner.consume('operation', lambda: pytest.fail('cancelled action ran'))
    drain(owner)


@pytest.mark.parametrize('refuse', [False, True])
def test_source_requests_have_independently_observed_bounds(tmp_path, refuse):
    fact = sealed(tmp_path, 40)
    if refuse:
        fact = replace(fact, mutation=fact.mutation + 1)
    owner = authority((fact,))
    try:
        assert prove(owner)[-1] == ('refused_draining' if refuse else 'complete'), owner.error
    finally:
        owner.cancel()
        drain(owner)


@pytest.fixture(autouse=True)
def observed_source_requests(monkeypatch, tmp_path):
    from test_historical_work_bounds import Work
    work = Work(monkeypatch, source_io=True)
    for name in ('advance', 'drain'):
        original = getattr(SourceAuthority, name)
        def observed(self, *args, _original=original, _name=name):
            return work.run('source ' + _name, lambda: _original(self, *args))
        monkeypatch.setattr(SourceAuthority, name, observed)
    yield work
    work.save(tmp_path / 'source-work.json')


def test_directory_guard_allows_sql_and_checkpoint(tmp_path):
    store = DurableStore(tmp_path / 'source')
    try:
        with mutating(store):
            assert store.commit(dict(kind='derived', data=1))['status'] == 'ok'
            assert store.db.execute('SELECT count(*) FROM events').fetchone() == (1,)
            store._checkpoint()
    finally:
        store.close()
    assert store.ownership.fd is None and store.ownership.directory_fd is None


@pytest.mark.parametrize('writer', [False, True])
def test_hardlinks_refuse_without_database_effects(tmp_path, writer):
    fact = sealed(tmp_path)
    path = Path(fact.directory) / 'capture.sqlite'
    alias = tmp_path / 'alias'
    alias.mkdir()
    os.link(path, alias / path.name)
    before = path.read_bytes()
    if writer:
        with pytest.raises(ValueError, match='single-link'):
            DurableStore(alias)
    else:
        owner = authority((fact,))
        assert prove(owner)[-1] == 'refused_draining'
        assert 'single-link' in owner.error
        drain(owner)
    assert path.read_bytes() == before


def test_copy_needs_fresh_directory_and_database_identity(tmp_path):
    fact = sealed(tmp_path)
    copied = tmp_path / 'copy'
    copied.mkdir()
    (copied / 'capture.sqlite').write_bytes((Path(fact.directory) / 'capture.sqlite').read_bytes())
    old = replace(fact, directory=str(copied))
    owner = authority((old,))
    assert prove(owner)[-1] == 'refused_draining'
    drain(owner)
    directory_stat, database_stat = copied.stat(), (copied / 'capture.sqlite').stat()
    fresh = replace(old, storage=(directory_stat.st_dev, directory_stat.st_ino),
                    database=(database_stat.st_dev, database_stat.st_ino))
    owner = authority((fresh,))
    assert prove(owner)[-1] == 'complete', owner.error
    owner.cancel()
    drain(owner)


def test_replaced_directory_refuses(tmp_path):
    fact = sealed(tmp_path)
    path = Path(fact.directory)
    path.rename(tmp_path / 'old')
    path.mkdir()
    (path / 'capture.sqlite').write_bytes((tmp_path / 'old/capture.sqlite').read_bytes())
    owner = authority((fact,))
    assert prove(owner)[-1] == 'refused_draining'
    drain(owner)


def test_original_deadline_is_capped_once(tmp_path, monkeypatch):
    fact = sealed(tmp_path)
    now = time.monotonic()
    monkeypatch.setattr('rrv2.storage.source_authority.time.monotonic', lambda: now)
    owner = authority((fact,), deadline=now + 300)
    assert owner.deadline == now + 30
    monkeypatch.setattr('rrv2.storage.source_authority.time.monotonic', lambda: now + 31)
    assert prove(owner)[-1] == 'refused_draining'
    assert owner.deadline == now + 30
    drain(owner)


@pytest.mark.parametrize('keyword', [False, True])
@pytest.mark.parametrize('method', ['pin', 'reconcile', 'release_shared'])
def test_multistore_boundaries_refuse_before_effects(tmp_path, keyword, method):
    from rrv2.storage.bundles import BundleWriter
    from rrv2.storage.publication import Publications
    first = DurableStore(tmp_path / 'first')
    second = DurableStore(tmp_path / 'second')
    blocker = SourceOwnership(second.directory)
    blocker.acquire_shared()
    source = SimpleNamespace(store=first)
    other = SimpleNamespace(store=second)
    try:
        with pytest.raises(BlockingIOError):
            if method == 'pin':
                Publications.pin(source, value={}, bundles=other) if keyword else Publications.pin(source, {}, other)
            elif method == 'reconcile':
                Publications.reconcile(source, bundles=other) if keyword else Publications.reconcile(source, other)
            else:
                BundleWriter.release_shared(source, publications=other, attempt=None) if keyword else BundleWriter.release_shared(source, other, None)
        assert first.db.execute('SELECT count(*) FROM events').fetchone() == (0,)
        assert second.db.execute('SELECT count(*) FROM events').fetchone() == (0,)
    finally:
        blocker.close()
        second.close()
        first.close()


def test_readonly_source_proof_creates_no_files(tmp_path):
    fact = sealed(tmp_path)
    path = Path(fact.directory)
    before = {p.name: p.read_bytes() for p in path.iterdir()}
    for child in path.iterdir():
        child.chmod(0o400)
    path.chmod(0o500)
    owner = authority((fact,))
    try:
        assert prove(owner)[-1] == 'complete', owner.error
        owner.cancel()
        drain(owner)
        assert {p.name: p.read_bytes() for p in path.iterdir()} == before
    finally:
        owner.cancel()
        drain(owner)
        path.chmod(0o700)
        for child in path.iterdir():
            child.chmod(0o600)


def test_symlink_and_overlong_namespace_refuse(tmp_path):
    fact = sealed(tmp_path)
    alias = tmp_path / 'alias'
    alias.symlink_to(fact.directory, target_is_directory=True)
    owner = authority((replace(fact, directory=str(alias)),))
    assert prove(owner)[-1] == 'refused_draining'
    drain(owner)
    with pytest.raises(ValueError, match='canonical'):
        DurableStore(alias)
    with pytest.raises(ValueError, match='namespace'):
        replace(fact, directory=str(tmp_path / ('x' * 256)))


def test_close_stays_busy_until_reader_drains(tmp_path):
    store = DurableStore(tmp_path / 'source')
    reader = SourceOwnership(store.directory)
    reader.acquire_shared()
    try:
        with pytest.raises(BlockingIOError):
            store.close()
        assert store.db is not None and store.ownership.fd is not None
    finally:
        reader.close()
        store.close()
    assert store.ownership.fd is None and store.ownership.directory_fd is None


def test_sixteen_sources_drain_over_bounded_requests(tmp_path):
    facts = tuple(replace(sealed(tmp_path / str(index), raw=False), name=str(index)) for index in range(16))
    owner = authority(facts)
    assert prove(owner, limit=1000)[-1] == 'complete', owner.error
    assert len(owner.locks) == 16
    assert owner.consume('operation', lambda: 'done') == 'done'
    first = Budget(terminal=1)
    assert owner.drain(first) == 'committed_draining'
    first.receipt()
    assert 0 < len(owner.locks) < 16
    drain(owner)


@pytest.mark.parametrize('sidecar', ['readonly', 'missing', 'writable'])
def test_committed_wal_is_read_completely_or_refused_without_writes(tmp_path, sidecar):
    fact = sealed(tmp_path)
    source = Path(fact.directory)
    copied = tmp_path / 'wal-snapshot'
    copied.mkdir()
    writer = sqlite3.connect(source / 'capture.sqlite')
    try:
        writer.execute('PRAGMA wal_autocheckpoint=0')
        writer.execute("INSERT INTO events(ordinal,kind,chunk) SELECT 99,'observation',chunk FROM events WHERE ordinal=1")
        writer.execute('UPDATE capture_epochs SET through=99 WHERE epoch=?', (fact.epoch,))
        writer.commit()
        assert writer.execute('SELECT max(ordinal) FROM events').fetchone() == (99,)
        assert (source / 'capture.sqlite-wal').stat().st_size > 0
        for name in ('capture.sqlite', 'capture.sqlite-wal', 'capture.sqlite-shm'):
            (copied / name).write_bytes((source / name).read_bytes())
    finally:
        writer.close()
    if sidecar == 'missing':
        (copied / 'capture.sqlite-shm').unlink()
    for path in copied.iterdir():
        path.chmod(0o400)
    if sidecar == 'writable':
        (copied / 'capture.sqlite-shm').chmod(0o600)
    copied.chmod(0o500)
    directory_stat, database_stat = copied.stat(), (copied / 'capture.sqlite').stat()
    copied_fact = replace(fact, directory=str(copied), through=99,
                          storage=(directory_stat.st_dev, directory_stat.st_ino),
                          database=(database_stat.st_dev, database_stat.st_ino))
    before = {path.name: path.read_bytes() for path in copied.iterdir()}
    owner = authority((copied_fact,))
    try:
        result = prove(owner)[-1]
        if sidecar == 'readonly':
            assert result == 'complete', owner.error
            assert owner.read_mode == 'readonly_wal'
            assert owner.consume('operation', lambda: 'complete committed WAL') == 'complete committed WAL'
        else:
            assert result == 'refused_draining'
            assert 'shared memory' in owner.error
            assert owner.db is None
        owner.cancel()
        drain(owner)
        assert {path.name: path.read_bytes() for path in copied.iterdir()} == before
    finally:
        owner.cancel()
        drain(owner)
        copied.chmod(0o700)
        for path in copied.iterdir():
            path.chmod(0o600)


@pytest.mark.parametrize('suffix,body', [('-wal', b''), ('-journal', b''), ('-journal', b'recovery')])
def test_recovery_sidecar_admission_preserves_source_bytes(tmp_path, suffix, body):
    fact = sealed(tmp_path)
    directory = Path(fact.directory)
    (directory / ('capture.sqlite' + suffix)).write_bytes(body)
    before = {path.name: path.read_bytes() for path in directory.iterdir()}
    owner = authority((fact,))
    try:
        state = prove(owner)[-1]
        if body:
            assert state == 'refused_draining'
            assert 'journal requires recovery' in owner.error
            assert owner.db is None
        else:
            assert state == 'complete', owner.error
            assert owner.read_mode == 'immutable'
    finally:
        owner.cancel()
        drain(owner)
    assert {path.name: path.read_bytes() for path in directory.iterdir()} == before


def test_writer_close_reserves_all_resources_before_effects(tmp_path, observed_source_requests):
    store = DurableStore(tmp_path / 'source')
    budget = Budget(terminal=1)
    budget.take(23, 'earlier work')
    store.budget = budget
    try:
        with pytest.raises(OverflowError, match='work full'):
            observed_source_requests.run('close without sufficient tail', store.close)
        assert store.db.execute('SELECT count(*) FROM events').fetchone() == (0,)
        assert store.ownership.fd is not None and store.ownership.directory_fd is not None
        store.budget = Budget(terminal=1)
        observed_source_requests.run('reserved writer close', store.close)
        store.budget.receipt()
        assert store.db is None
        assert store.ownership.fd is None and store.ownership.directory_fd is None
    finally:
        store.budget = None
        store.close()
