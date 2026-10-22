import asyncio
from dataclasses import replace

import pytest

from rrv2.mapping.shared import SharedMaps
from rrv2.mapping.shared_values import Alignment, Source, Workspace
from rrv2.mapping.values import Observation
from rrv2.protocol.map_query import Query
from rrv2.protocol.types import Ok
from rrv2.storage.bundles import BundleReader, BundleRef
from rrv2.storage.interchange import import_jsonl
from rrv2.storage.publication import read_envelope
from rrv2.storage.shared import read_membership
from rrv2.storage.store import DurableStore, HistoryReader, StoreWorker
from test_historical_bundles import Pipeline, request, staged
from test_portable_bundles import export
from test_replay_enrichment import state
from test_shared_historical_bundles import KEY, close_shared, legacy, until


def test_imported_shared_publication_preserves_native_and_legacy_evidence(tmp_path):
    owner = StoreWorker(dict(directory=tmp_path / "source"))
    live = legacy(7)
    observation = Observation.read(live["observation"])
    live["observation"] = replace(observation, id=replace(observation.id, robot=2)).value()
    try:
        assert request(owner, live)["status"] == "ok"
        for number in (1, 2, 3):
            assert request(owner, state(number, origin=number == 1))["status"] == "ok"
        job, _, _, _ = staged(owner)
        result = request(owner, dict(kind="history_install", job=job, root="export"))
        reference = BundleRef.read(result["installed"])
        assert request(owner, dict(kind="status", admission_loss=0, writer_loss=0))["completeness"] == "complete"
    finally:
        owner.store.close()
    path = export(tmp_path / "source", tmp_path / "source.jsonl")
    target = DurableStore(tmp_path / "target")
    try:
        target.commit(dict(kind="event", record=dict(note="destination prefix")))
        import_jsonl(target, path)
        destination = target.source
        through = target.coverage()["prefix"]["through"]
        with BundleReader(target.directory, reference) as reader:
            expected = tuple(Observation.read(row["observation"]) for row in reader.page(0))
        with HistoryReader(target.directory) as reader:
            imported_live = [value["observation"] for _, value in reader.events(canonical=True)
                             if value["kind"] == "observation" and value["observation"]["id"]["robot"] == 2]
        assert imported_live == [live["observation"]]
    finally:
        target.close()

    async def run():
        pipeline, shared = Pipeline(tmp_path / "runtime"), None
        try:
            await pipeline.start()
            frames = {item.frame for item in expected}
            alignments = tuple(Alignment(1, frame, "relative/shared", (0., 0., 0.), "fixture")
                               for frame in sorted(frames)) + (
                Alignment(2, "odom/legacy", "relative/shared", (0., 0., 0.), "fixture"),)
            workspace = Workspace("portable", str(tmp_path / "workspace"),
                (Source("imported", str(tmp_path / "target"), destination, through),),
                alignments, "relative/shared", -1., -1., 16, 16, .1)
            shared = SharedMaps(pipeline.recorder, workspace)
            shared.start()
            first = await until(lambda: shared.published, shared)
            with HistoryReader(workspace.directory) as reader:
                publication = read_envelope(reader, first)
            assert publication["dependencies"][0]["capture"] == destination
            assert publication["dependencies"][0]["bundles"] == (reference.value(),)
            members = tuple(member for page in read_membership(workspace.directory, first) for member in page)
            expected_keys = {item.id.key for item in expected} | {Observation.read(live["observation"]).id.key}
            assert {member[0] for member in members} == expected_keys
            assert len(members) == 4
            query = Query(first.frame, first.number, 0., 0., 2, 2, .1)
            await until(lambda: type(shared.query("occupancy", KEY, query)) is Ok, shared)
            lease = shared.query_lease
            assert lease.state == "draining" and lease.sources.locks
            with pytest.raises(BlockingIOError):
                DurableStore(tmp_path / "target")
            await until(lambda: shared.query_lease is None, shared)
            assert not lease.sources.locks and lease.sources.db is None
            changed = DurableStore(tmp_path / "target")
            try:
                changed.commit(state(4))
                changed.commit(dict(kind="status", admission_loss=0, writer_loss=0))
            finally:
                changed.close()
            assert type(shared.query("occupancy", KEY, query)) is not Ok
            revoked = await until(lambda: shared.query_lease, shared)
            await until(lambda: shared.query_lease is None, shared)
            assert shared.error == "source_proof_failed"
            with pytest.raises(ValueError, match="installation changed"):
                BundleReader(tmp_path / "target", reference)
            assert not revoked.sources.locks and revoked.sources.db is None
            assert type(shared.query("occupancy", KEY, query)) is not Ok
        finally:
            if shared is not None:
                await close_shared(shared, tmp_path / "shared-settlement")
            await pipeline.close()
    asyncio.run(run())


@pytest.mark.parametrize('kind', ['shared_prepare', 'shared_budget'])
@pytest.mark.parametrize('change', ['foreign', 'unknown_history', 'quota'])
def test_scratch_cleanup_reconciles_before_publication_or_reservation(tmp_path, monkeypatch, kind, change):
    from rrv2.storage.codec import decode, encode
    from rrv2.storage.store import usage
    from test_historical_work_bounds import Work

    work = Work(monkeypatch, source_io=True)
    owner = StoreWorker(dict(directory=tmp_path / 'capture', quota=4 * 1024 * 1024))
    directory = tmp_path / 'workspace'
    def step(value):
        result = decode(owner(encode(dict(value, ticket=owner.last_ticket + 1))))
        assert owner.last_budget.used >= work.requests[-1]['total']
        return result
    def reconcile():
        for _ in range(64):
            result = step(dict(kind='shared_reconcile', directory=str(directory)))
            assert result['status'] == 'ok'
            if not result['progress']:
                return
        pytest.fail('workspace reconciliation did not finish')
    try:
        reconcile()
        initial = step(dict(kind='shared_budget', directory=str(directory), scratch_bytes=1024 * 1024))
        assert initial['status'] == 'ok' and initial['scratch_bytes'] == 1024 * 1024
        scratch = directory / '.shared-build.sqlite'
        scratch.write_bytes(bytes(8192))
        reconcile()
        scratch.unlink()
        for number in range(40):
            (directory / f'foreign-{number}.bin').write_bytes(bytes(103))
        if change == 'unknown_history':
            (directory / ('history-page-' + 'f' * 64 + '.chunk')).write_bytes(b'unowned')
        elif change == 'quota':
            (directory / 'pressure.bin').write_bytes(bytes(owner.shared.quota))
        value = dict(kind=kind, directory=str(directory), scratch_bytes=512 * 1024) if kind == 'shared_budget' else dict(
            kind=kind, directory=str(directory), attempt='a' * 32, dependencies=())
        progress = 0
        for _ in range(64):
            result = step(value)
            if not result.get('progress'):
                break
            assert result['status'] == 'ok'
            assert owner.shared.scratch_bytes == initial['scratch_bytes']
            assert owner.shared.db.execute('SELECT count(*) FROM shared_attempts').fetchone() == (0,)
            assert 'publication' not in result and 'scratch_bytes' not in result
            progress += 1
        else:
            pytest.fail('scratch cleanup reconciliation did not finish')
        assert progress > 1
        if change == 'foreign':
            assert result['status'] == 'ok'
            assert owner.shared.measure() == usage(directory) + owner.shared.scratch_bytes
            assert owner.shared.db.execute('SELECT count(*) FROM shared_attempts').fetchone() == (
                1 if kind == 'shared_prepare' else 0,)
            if kind == 'shared_budget':
                assert result['scratch_bytes'] == 512 * 1024
        else:
            assert result['status'] == 'full'
            assert owner.shared.scratch_bytes == initial['scratch_bytes']
            assert owner.shared.db.execute('SELECT count(*) FROM shared_attempts').fetchone() == (0,)
        assert not owner.incomplete and owner.failures == 0
    finally:
        work.save(tmp_path / 'scratch-work.json')
        if owner.shared is not None:
            owner.shared.close()
        owner.store.close()


@pytest.mark.parametrize("published", [False, True])
def test_publication_preparation_progress_keeps_original_deadline(tmp_path, monkeypatch, published):
    from types import SimpleNamespace
    from rrv2.storage import publication

    now = [100.]
    monkeypatch.setattr(publication.time, "monotonic", lambda: now[0])
    sent, completed = [], []

    def submit(value, callback=None, **options):
        sent.append((value, callback))
        return Ok(len(sent))

    recorder = SimpleNamespace(submit=submit, closed=False)
    sources = (dict(directory=str(tmp_path / "source"), storage=(1, 2),
                    capture="a" * 32, bundles=()),)
    preparation = publication.Preparation(recorder, str(tmp_path / "workspace"), sources, (),
        lambda: True, lambda status, value: completed.append((status, value)))
    preparation.start()
    request = sent[0][0]
    deadline = preparation.deadline
    for clock in (100., 115., 129.999):
        now[0] = clock
        sent[-1][1](dict(status="ok", progress=True))
        assert sent[-1][0] == request
        assert preparation.deadline == deadline == 130.
        assert not completed and preparation.publication is None
    count = len(sent)
    now[0] = deadline
    value = dict(status="ok", progress=True)
    if published:
        attempt = publication.SharedAttempt("c" * 32, preparation.directory, (3, 4), (5, 6),
                                            "d" * 32, preparation.requested)
        value = dict(status="ok", publication=publication.envelope(attempt, sources))
    callback = sent[-1][1]
    callback(value)
    assert completed == [("expired", None)] and preparation.finished
    assert len(sent) == count + int(published)
    if published:
        assert sent[-1][0] == dict(kind="shared_abandon", directory=preparation.directory,
                                  attempt=value["publication"]["attempt"])
    callback(value)
    assert completed == [("expired", None)]
    assert len(sent) == count + int(published)


def test_new_selection_waits_for_abort_acknowledgment_and_keeps_live_root(tmp_path, monkeypatch):
    from rrv2.storage.codec import decode
    from rrv2.storage.publication import SharedAttempt
    from test_portable_marker_ownership import capture_requests
    from test_shared_historical_bundles import historical_workspace, workspace

    async def run():
        pipeline, shared = Pipeline(tmp_path / "capture"), None
        source_store = DurableStore(tmp_path / "legacy")
        held, blocking = [], [True]
        try:
            selected, _, reference, _ = await historical_workspace(pipeline, tmp_path)
            shared = SharedMaps(pipeline.recorder, selected)
            shared.start()
            first = await until(lambda: shared.published, shared)
            with HistoryReader(selected.directory) as reader:
                publication = read_envelope(reader, first)
            attempt = SharedAttempt.read(publication["attempt"])
            token = attempt.token(reference.digest)
            receipt = source_store.commit(legacy(1))
            source_store.commit(dict(kind="status", admission_loss=0, writer_loss=0))
            source = Source("legacy", str(source_store.directory), source_store.source, receipt["ordinal"])
            requests = capture_requests(pipeline.recorder, monkeypatch)
            selected_attempt = shared.selection_publication
            child_requests = []
            submit = shared.worker.submit
            received = shared._received

            def submitted(raw):
                child_requests.append(decode(raw))
                return submit(raw)

            def received_later(raw, sender=None):
                if (blocking[0] and shared.job is not None and shared.job[0] == "abort"
                        and not decode(raw).get("source_progress")):
                    held.append((raw, sender))
                    return
                received(raw, sender)

            monkeypatch.setattr(shared.worker, "submit", submitted)
            monkeypatch.setattr(shared, "_received", received_later)
            assert type(shared.select(workspace(tmp_path, (source,), ("odom/legacy",)))) is Ok
            await until(lambda: held, shared)
            for _ in range(3):
                await shared._tick()
            assert shared.phase == "aborting" and shared.job[0] == "abort"
            assert shared.dependencies and shared.selection_publication == selected_attempt
            assert all(value["kind"] != "shared_budget" for value in requests)
            assert child_requests and all(value["kind"] == "abort" for value in child_requests)
            with HistoryReader(selected.directory) as reader:
                assert reader.db.execute("SELECT state FROM shared_attempts WHERE id=?",
                                         (attempt.attempt,)).fetchone() == ("live",)
            with HistoryReader(pipeline.recorder.path) as reader:
                assert reader.db.execute("SELECT digest FROM historical_roots WHERE token=?",
                                         (token,)).fetchone() == (reference.digest,)
            blocking[0] = False
            assert len(held) == 1
            received(*held.pop())
            second = await until(lambda: shared.published if shared.published is not None
                                 and shared.published.number > first.number else None, shared)
            assert any(value["kind"] == "shared_budget" for value in requests)
            assert any(value["kind"] == "validate" for value in child_requests)
            with HistoryReader(selected.directory) as reader:
                assert read_envelope(reader, second) is None
                assert reader.db.execute("SELECT state FROM shared_attempts WHERE id=?",
                                         (attempt.attempt,)).fetchone() == ("live",)
            with HistoryReader(pipeline.recorder.path) as reader:
                assert reader.db.execute("SELECT digest FROM historical_roots WHERE token=?",
                                         (token,)).fetchone() == (reference.digest,)
        finally:
            blocking[0] = False
            if shared is not None:
                if held:
                    received(*held.pop())
                await close_shared(shared, tmp_path / "shared-settlement")
            source_store.close()
            await pipeline.close()
    asyncio.run(run())
