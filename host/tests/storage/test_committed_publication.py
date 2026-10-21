"""Exact durable request recovery and bounded authority publication."""
from dataclasses import asdict
import pytest
from rrv2.storage.codec import decode, encode
from rrv2.storage.shared import SharedStore
from rrv2.storage.store import StoreWorker
from test_historical_work_bounds import Work
from test_shared_publication_lifecycle import fixture, prepare, pin, revision, close, reconcile, pinned
from rrv2.storage.publication import SharedAttempt
from test_historical_bundles import request



def charged_work(monkeypatch):
    work = Work(monkeypatch, source_io=True)
    original = StoreWorker.__call__
    def checked(owner, raw):
        result = original(owner, raw)
        if owner.last_budget is not None and work.requests[-1]['kind'].startswith('shared_'):
            assert owner.last_budget.used >= work.requests[-1]['total'], (owner.last_budget.events, work.requests[-1])
        return result
    monkeypatch.setattr(StoreWorker, '__call__', checked)
    return work

def test_committed_request_recovery_and_retirement(tmp_path, monkeypatch):
    work = charged_work(monkeypatch)
    owner, reference, prefix, dependencies = fixture(tmp_path)
    try:
        publication = prepare(owner, dependencies)
        pin(owner, publication, prefix)
        attempt = SharedAttempt.read(publication['attempt'])
        payload = dict(kind='shared_revision', directory=str(owner.shared.directory),
                       revision=asdict(revision(owner, 1)), publication=publication,
                       prefixes=(owner.store.coverage()['prefix'],))
        first = request(owner, payload)
        assert first['status'] == 'ok' and first['committed'] and first['inserted']
        assert pinned(owner, attempt, reference) == (reference.digest,)
        owner.shared.revision_cursor = None
        retry = request(owner, payload)
        assert (retry['digest'], retry['request'], retry['inserted']) == (first['digest'], first['request'], True)
        conflict = dict(payload, prefixes=(dict(payload['prefixes'][0], cut=payload['prefixes'][0]['cut'] + 1),))
        assert request(owner, conflict)['status'] == 'failed'
        for number in (2, 3):
            result = request(owner, dict(kind='shared_revision', directory=str(owner.shared.directory),
                                        revision=asdict(revision(owner, number))))
            assert result['status'] == 'ok' and result['committed']
        assert owner.shared.db.execute('SELECT state FROM shared_attempts WHERE id=?', (attempt.attempt,)).fetchone() == ('retired',)
        reconcile(owner)
        assert pinned(owner, attempt, reference) is None
    finally:
        work.save(tmp_path / 'source-work.json')
        close(owner)


def test_commit_checkpoint_failure_is_committed(tmp_path, monkeypatch):
    work = charged_work(monkeypatch)
    owner, reference, prefix, dependencies = fixture(tmp_path)
    try:
        payload = dict(kind='shared_revision', directory=str(owner.shared.directory),
                       revision=asdict(revision(owner, 1)))
        def fault(name):
            if name == 'commit':
                raise OSError('after durable commit')
        monkeypatch.setattr(owner.shared, "boundary", fault)
        result = request(owner, payload)
        assert result['status'] == 'ok' and result['committed']
        assert owner.shared.db.execute('SELECT number FROM shared_head').fetchone() == ((1).to_bytes(8, 'big'),)
    finally:
        work.save(tmp_path / 'source-work.json')
        close(owner)


@pytest.mark.parametrize("seam", ("commit", "retired", "receipt"))
def test_committed_restart_preserves_origin_and_receipt(tmp_path, monkeypatch, seam):
    work = charged_work(monkeypatch)
    owner, reference, prefix, dependencies = fixture(tmp_path)
    try:
        publication = prepare(owner, dependencies)
        pin(owner, publication, prefix)
        payload = dict(kind='shared_revision', directory=str(owner.shared.directory),
                       revision=asdict(revision(owner, 1)), publication=publication,
                       prefixes=(owner.store.coverage()['prefix'],))
        reached = []
        def fault(name):
            if name == seam and not reached:
                reached.append(name)
                raise OSError('interrupted committed response')
        monkeypatch.setattr(owner.shared, "boundary", fault)
        for _ in range(16):
            result = decode(owner(encode(dict(payload, ticket=owner.last_ticket + 1))))
            if reached:
                break
        assert reached and result['committed'] and result['progress']
        expected = result['request']
        origin = owner.shared.epoch
        directory = owner.shared.directory
        owner.shared.close()
        owner.shared = SharedStore(directory, owner.store.quota)
        assert owner.shared.epoch != origin
        result = request(owner, payload)
        assert result['status'] == 'ok' and result['request'] == expected and result['inserted']
    finally:
        work.save(tmp_path / 'source-work.json')
        close(owner)


def test_prepared_namespace_substitution_refuses(tmp_path, monkeypatch):
    work = charged_work(monkeypatch)
    owner, reference, prefix, dependencies = fixture(tmp_path)
    moved = None
    try:
        publication = prepare(owner, dependencies)
        pin(owner, publication, prefix)
        payload = dict(kind='shared_revision', directory=str(owner.shared.directory),
                       revision=asdict(revision(owner, 1)), publication=publication,
                       prefixes=(owner.store.coverage()['prefix'],))
        for _ in range(16):
            result = decode(owner(encode(dict(payload, ticket=owner.last_ticket + 1))))
            if owner.shared.revision_cursor['phase'] == 'authority':
                break
        assert owner.shared.revision_cursor['phase'] == 'authority'
        moved = owner.shared.directory.with_name('moved-workspace')
        owner.shared.directory.rename(moved)
        owner.shared.directory.symlink_to(moved, target_is_directory=True)
        result = request(owner, payload)
        assert result['status'] == 'failed'
        assert owner.shared.db.execute('SELECT number FROM shared_head').fetchone() is None
    finally:
        if moved is not None:
            owner.shared.directory.unlink()
            moved.rename(owner.shared.directory)
        work.save(tmp_path / 'source-work.json')
        close(owner)



def test_retirement_rollback_and_full_quota_drain(tmp_path, monkeypatch):
    work = charged_work(monkeypatch)
    owner, reference, prefix, dependencies = fixture(tmp_path)
    try:
        publication = prepare(owner, dependencies)
        pin(owner, publication, prefix)
        attempt = SharedAttempt.read(publication['attempt'])
        for number in (1, 2):
            payload = dict(kind='shared_revision', directory=str(owner.shared.directory),
                           revision=asdict(revision(owner, number)))
            if number == 1:
                payload.update(publication=publication, prefixes=(owner.store.coverage()['prefix'],))
            assert request(owner, payload)['committed']
        payload = dict(kind='shared_revision', directory=str(owner.shared.directory),
                       revision=asdict(revision(owner, 3)))
        for _ in range(16):
            result = decode(owner(encode(dict(payload, ticket=owner.last_ticket + 1))))
            if result.get('committed'):
                break
        assert result['committed'] and result['progress']
        def fail(name):
            if name == 'shared_roots':
                raise OSError('retirement transaction interrupted')
        monkeypatch.setattr(owner.shared, 'boundary', fail)
        result = decode(owner(encode(dict(payload, ticket=owner.last_ticket + 1))))
        assert result['committed'] and result['progress'] and result['recovery_error'] == 'failed'
        assert owner.shared.db.execute('SELECT state FROM shared_attempts WHERE id=?', (attempt.attempt,)).fetchone() == ('live',)
        monkeypatch.setattr(owner.shared, 'boundary', lambda name: None)
        owner.shared.quota = owner.shared.measure()
        result = request(owner, payload)
        assert result['committed'] and not result.get('progress')
        reconcile(owner)
        assert pinned(owner, attempt, reference) is None
    finally:
        work.save(tmp_path / 'source-work.json')
        close(owner)



def test_direct_revision_retry_retains_original_receipt(tmp_path):
    from rrv2.storage.shared import commit_revision
    from test_shared_commit import finish_revision, members, revision as direct_revision
    from rrv2.storage.shared import commit_page
    from rrv2.storage.store import DurableStore
    store = DurableStore(tmp_path)
    try:
        candidate = direct_revision(commit_page(store, members())["digest"])
        first = finish_revision(store, asdict(candidate))
        assert first['committed'] and first['inserted']
        store.revision_cursor = None
        assert finish_revision(store, asdict(candidate)) == first
    finally:
        store.close()
