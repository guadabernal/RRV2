from dataclasses import asdict
import pytest
from rrv2.storage.codec import decode, encode
from rrv2.storage.ownership import mutating
from rrv2.storage.shared import read_revisions
from rrv2.storage.store import StoreWorker, usage
from test_historical_bundles import request
from test_historical_work_bounds import Work
from test_shared_commit import members, revision as nonempty_revision
from test_shared_publication_lifecycle import fixture, prepare, pin, revision, close, reconcile, pinned
from rrv2.storage.publication import SharedAttempt


def observed(monkeypatch):
    work = Work(monkeypatch, source_io=True)
    call = StoreWorker.__call__
    def checked(owner, raw):
        result = call(owner, raw)
        if owner.last_budget is not None:
            assert owner.last_budget.used >= work.requests[-1]['total'], (owner.last_budget.events, work.requests[-1])
        return result
    monkeypatch.setattr(StoreWorker, '__call__', checked)
    return work


@pytest.mark.parametrize('fault', ('chunk', 'path', 'size', 'missing'))
def test_original_descriptor_repairs_redundant_index(tmp_path, monkeypatch, fault):
    work = observed(monkeypatch)
    owner, reference, prefix, dependencies = fixture(tmp_path)
    try:
        directory = str(owner.shared.directory)
        for _ in range(4):
            page_result = request(owner, dict(kind='shared_membership', directory=directory, members=members()))
            assert page_result['status'] == 'ok'
            if not page_result.get('progress'):
                break
        page = page_result['digest']
        candidate = nonempty_revision(page)
        payload = dict(kind='shared_revision', directory=directory, revision=asdict(candidate))
        first = request(owner, payload)
        assert first['committed'] and first['inserted']
        original = owner.shared.db.execute('SELECT hash,path,bytes FROM chunks WHERE hash=(SELECT chunk FROM shared_revisions)').fetchone()
        with mutating(owner.shared), owner.shared.db:
            if fault == 'chunk':
                owner.shared.db.execute('UPDATE shared_revisions SET chunk=(SELECT chunk FROM shared_membership)')
            elif fault == 'path':
                owner.shared.db.execute("UPDATE chunks SET path='unavailable.chunk' WHERE hash=?", (original[0],))
            elif fault == 'size':
                owner.shared.db.execute('UPDATE chunks SET bytes=bytes+1 WHERE hash=?', (original[0],))
            else:
                owner.shared.db.execute('PRAGMA foreign_keys=OFF')
                owner.shared.db.execute('DELETE FROM chunks WHERE hash=?', (original[0],))
        owner.shared.revision_cursor = None
        retry = request(owner, payload)
        assert (retry['digest'], retry['request'], retry['inserted']) == (first['digest'], first['request'], first['inserted'])
        assert owner.shared.db.execute('SELECT hash,path,bytes FROM chunks WHERE hash=?', (original[0],)).fetchone() == original
        assert read_revisions(owner.shared.directory, candidate.workspace) == (candidate,)
    finally:
        work.save(tmp_path / 'source-work.json')
        close(owner)


def test_restart_at_full_quota_retires_before_new_epoch(tmp_path, monkeypatch):
    work = observed(monkeypatch)
    owner, reference, prefix, dependencies = fixture(tmp_path)
    try:
        publication = prepare(owner, dependencies)
        pin(owner, publication, prefix)
        attempt = SharedAttempt.read(publication['attempt'])
        directory = owner.shared.directory
        for number in (1, 2, 3):
            payload = dict(kind='shared_revision', directory=str(directory), revision=asdict(revision(owner, number)))
            if number == 1:
                payload.update(publication=publication, prefixes=(owner.store.coverage()['prefix'],))
            for _ in range(32):
                receipt = decode(owner(encode(dict(payload, ticket=owner.last_ticket + 1))))
                assert receipt['status'] == 'ok'
                if receipt.get('committed'):
                    break
            assert receipt['committed']
            if number < 3:
                request(owner, payload)
        origin = owner.shared.epoch
        abandoned = prepare(owner, dependencies)
        owner.shared.close()
        owner.shared = None
        quota = max(8 * 1024 * 1024, usage(directory))
        (directory / 'quota-fill').write_bytes(bytes(quota - usage(directory)))
        owner.store.quota = quota
        for _ in range(100):
            result = decode(owner(encode(dict(kind='shared_reconcile', directory=str(directory), ticket=owner.last_ticket + 1))))
            assert result['status'] == 'ok', (result, owner.shared.open_phase)
            if owner.shared.initialized and not result.get('progress'):
                break
        else:
            pytest.fail('bounded recovery did not settle')
        assert owner.shared.recovery_only and owner.shared.epoch == origin
        assert pinned(owner, attempt, reference) is None
        assert owner.shared.db.execute('SELECT count(*) FROM shared_publication_roots').fetchone() == (0,)
        assert owner.shared.db.execute('SELECT id FROM shared_attempts WHERE id=?',
                                       (abandoned['attempt']['attempt'],)).fetchone() is None
        retried = request(owner, payload)
        assert retried['committed'] and retried['request'] == receipt['request'] and retried['inserted']
        refused = request(owner, dict(payload, revision=asdict(revision(owner, 4))))
        assert refused['status'] == 'full'
        assert owner.shared.db.execute('SELECT number FROM shared_head').fetchone() == ((3).to_bytes(8, 'big'),)
        refused = request(owner, dict(kind='shared_budget', directory=str(directory), scratch_bytes=32768))
        assert refused['status'] == 'full'
        assert owner.shared.epoch == origin
        (directory / 'quota-fill').unlink()
        for _ in range(64):
            result = request(owner, dict(kind='shared_reconcile', directory=str(directory)))
            assert result['status'] == 'ok'
            if not result.get('progress'):
                break
        for _ in range(64):
            result = request(owner, dict(kind='shared_budget', directory=str(directory), scratch_bytes=32768))
            if not result.get('progress'):
                break
        assert result['status'] == 'ok' and result['scratch_bytes'] == 32768
        assert not owner.shared.recovery_only and owner.shared.epoch != origin
    finally:
        work.save(tmp_path / 'source-work.json')
        close(owner)


def test_maximum_grid_and_membership_page_with_active_authority(tmp_path, monkeypatch):
    from dataclasses import replace
    from rrv2.mapping.shared_values import PAGE_ROWS
    from rrv2.mapping.values import STATE_BYTES
    work = observed(monkeypatch)
    owner, reference, prefix, dependencies = fixture(tmp_path)
    try:
        directory = str(owner.shared.directory)
        publication = prepare(owner, dependencies)
        pin(owner, publication, prefix)
        page_members = tuple(members(number.to_bytes(2, 'big'))[0] for number in range(1, PAGE_ROWS + 1))
        for _ in range(4):
            result = request(owner, dict(kind='shared_membership', directory=directory, members=page_members))
            assert result['status'] == 'ok'
            if not result.get('progress'):
                break
        candidate = replace(revision(owner, 1), region=(0., 0., 512, 512, .05),
            sources=tuple(('source' + str(n), owner.store.source, 3, 'open', 0, 0) for n in range(16)),
            transforms=tuple((n + 1, 'odom/r' + str(n), 'relative/lifecycle', (0., 0., 0.), 'fixture') for n in range(64)),
            membership_pages=(result['digest'],), membership_count=PAGE_ROWS,
            occupancy=bytes([100]) * 512**2, occupied=bytes([1]) * 512**2, conflicts=bytes(512**2),
            diagnostics=tuple((str(n), 'measured') for n in range(128)))
        payload = dict(kind='shared_revision', directory=directory, revision=asdict(candidate),
                       publication=publication, prefixes=(owner.store.coverage()['prefix'],))
        for _ in range(20):
            result = decode(owner(encode(dict(payload, ticket=owner.last_ticket + 1), STATE_BYTES, 32768)))
            assert result['status'] == 'ok', result
            if not result.get('progress'):
                break
        assert result['committed'] and result['inserted'] and result['digest'] == candidate.digest
        assert read_revisions(owner.shared.directory, candidate.workspace) == (candidate,)
        assert max(item['total'] for item in work.requests if item['kind'] == 'shared_revision') == 32
    finally:
        work.save(tmp_path / 'source-work.json')
        close(owner)


@pytest.mark.parametrize('damage', ('original_file', 'legacy_identity'))
def test_recovery_refuses_lost_authority(tmp_path, monkeypatch, damage):
    work = observed(monkeypatch)
    owner, reference, prefix, dependencies = fixture(tmp_path)
    try:
        payload = dict(kind='shared_revision', directory=str(owner.shared.directory), revision=asdict(revision(owner, 1)))
        first = request(owner, payload)
        assert first['committed']
        original = owner.shared.db.execute('SELECT original FROM shared_revisions').fetchone()[0]
        descriptor = decode(original)
        if damage == 'original_file':
            (owner.shared.directory / descriptor[1]).unlink()
        else:
            with mutating(owner.shared), owner.shared.db:
                owner.shared.db.execute('UPDATE shared_revisions SET original=NULL')
        owner.shared.revision_cursor = None
        assert request(owner, payload)['status'] == 'failed'
        assert owner.shared.db.execute('SELECT number FROM shared_head').fetchone() == ((1).to_bytes(8, 'big'),)
    finally:
        work.save(tmp_path / 'source-work.json')
        close(owner)
