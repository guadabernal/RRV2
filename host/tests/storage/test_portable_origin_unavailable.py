from dataclasses import replace
from pathlib import Path

import pytest

from rrv2.mapping.fusion import Build, Eligibility
from rrv2.mapping.shared_values import Alignment, Limits, Source
from rrv2.mapping.values import Observation
from rrv2.storage.coverage import Prefix
from rrv2.storage.shared import commit_page
from rrv2.storage.store import DurableStore
from test_historical_work_bounds import Work
from test_portable_origins import finish
from test_replay_enrichment import state
from test_shared_maps import build as build_revision, event, observation, workspace


def eligibility(check, work):
    for _ in range(1024):
        bounded = check.phase != 'members' or check.authority.state != 'complete'
        result = work.run('eligibility evidence', check.advance) if bounded else check.advance()
        if bounded:
            assert check.source_budget.used >= work.requests[-1]['total']
        assert check.authority.db is None or not check.authority.db.in_transaction
        if result is not None:
            return result
    raise AssertionError('eligibility did not finish')


@pytest.mark.parametrize('reverse', (False, True))
@pytest.mark.parametrize('conflict', (False, True))
def test_unreadable_saved_contribution_preserves_later_conflict(tmp_path, monkeypatch, reverse, conflict):
    first, later = DurableStore(tmp_path / 'a'), DurableStore(tmp_path / 'b')
    try:
        for number in range(1, 4):
            first.commit(event(observation(number)))
        owners = (first, later) if not reverse else (later, first)
        sources = tuple(Source(str(index), str(owner.directory), owner.source,
            owner.coverage()['prefix']['through']) for index, owner in enumerate(owners))
        selected = workspace(tmp_path, sources)
        prefixes = tuple(Prefix.read(owner.coverage()['prefix']) for owner in owners)
        build = Build(selected, 1, Limits(), prefixes=prefixes)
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
                raise AssertionError('initial revision did not finish')
        finally:
            build.close()
        paths = first.db.execute('SELECT c.path FROM events e JOIN chunks c ON c.hash=e.chunk '
                                "WHERE e.kind='observation'").fetchall()
        for (path,) in paths:
            (Path(first.directory) / path).write_bytes(b'corrupt')
        if conflict:
            for number in range(1, 4):
                later.commit(event(observation(number, distance=700)))
        advanced = tuple(Prefix.read(owner.coverage()['prefix']) for owner in owners)
        assert all(old.mutation == new.mutation for old, new in zip(prefixes, advanced))
        selected = replace(selected, sources=tuple(replace(source, watermark=prefix.through)
            for source, prefix in zip(sources, advanced)))
        work = Work(monkeypatch, source_io=True)
        check = Eligibility(selected, revision, prefixes=advanced)
        try:
            if conflict:
                assert eligibility(check, work) is False
            else:
                with pytest.raises(ValueError, match='source evidence unavailable'):
                    eligibility(check, work)
                assert check.result is not False and check.result is not True
        finally:
            check.close()
            work.save(tmp_path / 'unavailable-work.json')
        assert max(turn['total'] for turn in work.requests) <= 32
        refused = Build(selected, 2, Limits(), prefixes=advanced)
        try:
            with pytest.raises(ValueError, match='corrupt chunk file'):
                finish(refused, work)
            assert refused.phase == 'sources'
        finally:
            refused.close()
            work.save(tmp_path / 'unavailable-work.json')
        assert max(turn['total'] for turn in work.requests) <= 32
    finally:
        first.close()
        later.close()


@pytest.mark.parametrize('reverse', (False, True))
def test_readable_compatible_raw_digests_remain_eligible(tmp_path, monkeypatch, reverse):
    original = Observation.read(state(1, origin=True)['observation'])
    sources = []
    for label, value in (('a', original), ('b', replace(original, sensor_generation=4))):
        owner = DurableStore(tmp_path / label)
        try:
            receipt = owner.commit(dict(state(1, origin=True), observation=value.value()))
            assert receipt['status'] == 'ok'
            owner.commit(dict(kind='status', admission_loss=0, writer_loss=0))
            sources.append(Source(label, str(owner.directory), owner.source, receipt['ordinal']))
        finally:
            owner.close()
    if reverse:
        sources = sources[::-1]
    selected = workspace(tmp_path, sources, transforms=(
        Alignment(1, 'odom/original', 'relative/study', (0., 0., 0.), 'fixture'),))
    revision = build_revision(selected)
    work = Work(monkeypatch, source_io=True)
    check = Eligibility(selected, revision)
    try:
        assert eligibility(check, work) is True
    finally:
        check.close()
        work.save(tmp_path / 'compatible-work.json')
