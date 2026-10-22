import asyncio
from dataclasses import FrozenInstanceError, replace
import json
import os
import time

import pytest

from rrv2.mapping.shared import SharedMaps
from rrv2.mapping.shared_values import Alignment, Source, Workspace
from rrv2.mapping.values import Observation, ObservationId
from rrv2.protocol.map_query import Query
from rrv2.protocol.types import Ok
from rrv2.storage.bundles import BundleReader
from rrv2.storage.codec import encode
from rrv2.storage.publication import SharedAttempt, read_envelope
from rrv2.storage.shared import read_membership, read_revisions
from rrv2.storage.store import DurableStore, HistoryReader
from test_historical_bundles import Pipeline
from test_replay_enrichment import state
from test_storage_coverage import gap

KEY = "000000000001"


def test_authentic_legacy_evidence_borrows_history(tmp_path):
    from rrv2.storage.coverage import Prefix
    from rrv2.storage.shared_evidence import EvidenceReader
    from rrv2.storage.source_authority import SourceAuthority
    from rrv2.storage.store import StoreWorker
    from test_historical_bundle_inventory import install, seed

    owner = StoreWorker(dict(directory=tmp_path / "capture"))
    try:
        seed(owner)
        reference, raw_prefix, _, _ = install(owner, "retained")
        prefix = Prefix.read(raw_prefix)
        source = Source("active", str(owner.store.directory), prefix.source, prefix.through)
        selected = workspace(tmp_path, (source,), ("odom/original",))
        dependencies = (dict(directory=source.directory, bundles=(reference.value(),)),)
        authority = SourceAuthority.for_workspace(object(), selected, (), (prefix,), time.monotonic() + 5)
        evidence = EvidenceReader(source, dependencies, (prefix,), authority)
        with BundleReader(source.directory, reference, prefix=prefix) as direct:
            with evidence.bundle() as borrowed:
                assert borrowed.reference == direct.reference
                assert borrowed.value == direct.value and borrowed.portable_source is None
                with pytest.raises(FrozenInstanceError):
                    borrowed.reference = None
                evidence.close()
                assert borrowed.history.db.execute("SELECT 1").fetchone() == (1,)
            assert direct.page(0)
    finally:
        owner.store.close()


async def until(predicate, owner, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        if owner.task is not None and owner.task.done():
            owner.task.result()
        await asyncio.sleep(.005)
    raise AssertionError(owner.inventory)


def workspace(directory, sources, frames):
    return Workspace("historical", str(directory / "workspace"), tuple(sources),
        tuple(Alignment(1, frame, "relative/shared", (0., 0., 0.), "fixture") for frame in sorted(set(frames))),
        "relative/shared", -1., -1., 16, 16, .1)


def legacy(number):
    observation = Observation(ObservationId(1, None, "state", number, "e" * 32), None, None,
        "odom/legacy", None, number * 100, None, (number * .1, 0., 0.), encode(dict(event="state")), "state")
    return dict(kind="observation", observation=observation.value(), geometry=(),
                delivery=dict(session=1, generation=1, arrival_ns=number, historical=False))


async def close_shared(shared, directory):
    result = await shared.close()
    children = []
    if shared.worker is not None:
        worker = shared.worker
        try:
            os.kill(worker.process.pid, 0)
            present = True
        except ProcessLookupError:
            present = False
        children.append(dict(role="shared", pid=worker.process.pid, exit=worker.process.exitcode,
                             present=present, task_done=worker.task.done()))
    directory.mkdir(exist_ok=True)
    (directory / "settlement.json").write_text(json.dumps(dict(settled=result.settled, children=children), indent=2))
    assert result.settled and all(not child["present"] and child["task_done"] for child in children)


async def historical_workspace(pipeline, directory, *, aliases=False):
    await pipeline.start()
    status, _, prefix, reference = await pipeline.reconstruct()
    assert status == "ok"
    with BundleReader(pipeline.recorder.path, reference, prefix=prefix) as reader:
        rows = reader.page(0)
        frames = tuple(row["observation"]["frame"] for row in rows) + ("odom/original",)
    sources = [Source("active", str(pipeline.recorder.path), prefix.source, prefix.through)]
    if aliases:
        alias = directory / "source-alias" if aliases == "symlink" else pipeline.recorder.path
        if aliases == "symlink":
            alias.symlink_to(pipeline.recorder.path, target_is_directory=True)
        sources.append(Source("alias", str(alias), prefix.source, prefix.through))
    return workspace(directory, sources, frames), prefix, reference, rows


def test_actual_shared_bundle_cache_and_late_gap_retraction(tmp_path):
    async def run():
        pipeline, shared = Pipeline(tmp_path / "capture"), None
        try:
            selected, prefix, reference, rows = await historical_workspace(pipeline, tmp_path)
            shared = SharedMaps(pipeline.recorder, selected)
            shared.start()
            first = await until(lambda: shared.published, shared)
            with HistoryReader(selected.directory) as reader:
                publication = read_envelope(reader, first)
            assert len(publication["dependencies"]) == 1
            assert publication["dependencies"][0]["bundles"] == (reference.value(),)
            members = tuple(member for page in read_membership(selected.directory, first) for member in page)
            assert len(members) == 3
            expected = {Observation.read(row["observation"]).id.key: Observation.read(row["observation"])
                        for row in rows}
            for member in members:
                if expected[member[0]].id.sequence != 2:
                    assert member[3] == expected[member[0]].segment
            assert type(shared.readiness(KEY)) is Ok
            query = Query(first.frame, first.number, 0., 0., 2, 2, .1)
            await until(lambda: type(shared.query("occupancy", KEY, query)) is Ok, shared)
            assert shared.cache
            assert type(pipeline.recorder.offer_replay(state(4))) is Ok
            assert type(await pipeline.recorder.flush()) is Ok
            await until(lambda: type(shared.query("occupancy", KEY, query)) is Ok, shared)
            assert shared.workspace.sources[0].watermark == prefix.through
            late = replace(query, width=3)
            shared.query("occupancy", KEY, late)
            await shared._tick()
            assert type(pipeline.recorder.offer_replay(gap())) is Ok
            assert type(shared.query("occupancy", KEY, query)) is not Ok
            assert type(await pipeline.recorder.flush()) is Ok
            await until(lambda: shared.job is None, shared)
            assert type(shared.query("occupancy", KEY, query)) is not Ok
            assert type(shared.query("occupancy", KEY, late)) is not Ok
            assert all(key[1].revision != first.number for key in shared.cache)
            assert shared.previous is None or shared.previous.number != first.number
        finally:
            if shared is not None:
                await close_shared(shared, tmp_path / "shared-settlement")
            await pipeline.close()
    asyncio.run(run())


def test_actual_unrelated_legacy_publication_survives_capture_quarantine(tmp_path):
    async def run():
        pipeline, shared = Pipeline(tmp_path / "capture"), None
        source_store = DurableStore(tmp_path / "legacy")
        try:
            await pipeline.start()
            receipt = source_store.commit(legacy(1))
            source_store.commit(dict(kind="status", admission_loss=0, writer_loss=0))
            source = Source("legacy", str(source_store.directory), source_store.source, receipt["ordinal"])
            selected = workspace(tmp_path, (source,), ("odom/legacy",))
            shared = SharedMaps(pipeline.recorder, selected)
            shared.start()
            first = await until(lambda: shared.published, shared)
            with HistoryReader(selected.directory) as reader:
                assert read_envelope(reader, first) is None
            query = Query(first.frame, first.number, 0., 0., 1, 1, .1)
            await until(lambda: type(shared.query("occupancy", KEY, query)) is Ok, shared)
            pipeline.recorder.coverage.quarantine("fixture_parent_loss")
            assert type(shared.readiness(KEY)) is Ok
            await until(lambda: type(shared.query("occupancy", KEY, query)) is Ok, shared)
        finally:
            if shared is not None:
                await close_shared(shared, tmp_path / "shared-settlement")
            source_store.close()
            await pipeline.close()
    asyncio.run(run())


def test_actual_two_raw_only_successors_retire_historical_root_before_unpin(tmp_path):
    async def run():
        pipeline, shared = Pipeline(tmp_path / "capture"), None
        source_store = DurableStore(tmp_path / "legacy")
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
            raw_workspace = workspace(tmp_path, (source,), ("odom/legacy",))
            assert type(shared.select(raw_workspace)) is Ok
            second = await until(lambda: shared.published if shared.published is not None
                                 and shared.published.number > first.number else None, shared)
            with HistoryReader(selected.directory) as reader:
                assert read_envelope(reader, second) is None
                assert reader.db.execute("SELECT state FROM shared_attempts WHERE id=?", (attempt.attempt,)).fetchone() == ("live",)
            with HistoryReader(pipeline.recorder.path) as reader:
                assert reader.db.execute("SELECT digest FROM historical_roots WHERE token=?", (token,)).fetchone() == (reference.digest,)
            await until(lambda: not shared.reconcile_pending and not shared.reconcile_needed, shared)
            reconcile = shared._reconcile
            shared._reconcile = lambda: None
            receipt = source_store.commit(legacy(2))
            source_store.commit(dict(kind="status", admission_loss=0, writer_loss=0))
            assert type(shared.notice("legacy", receipt["ordinal"])) is Ok
            third = await until(lambda: shared.published if shared.published is not None
                                and shared.published.number > second.number else None, shared)
            with HistoryReader(selected.directory) as reader:
                assert read_envelope(reader, third) is None
                assert reader.db.execute("SELECT state FROM shared_attempts WHERE id=?", (attempt.attempt,)).fetchone() == ("retired",)
                assert reader.db.execute("SELECT 1 FROM shared_publication_roots WHERE attempt=?", (attempt.attempt,)).fetchone() is None
            with HistoryReader(pipeline.recorder.path) as reader:
                assert reader.db.execute("SELECT digest FROM historical_roots WHERE token=?", (token,)).fetchone() == (reference.digest,)
            shared._reconcile = reconcile
            await until(lambda: not shared.reconcile_pending and not shared.reconcile_needed, shared)
            with HistoryReader(pipeline.recorder.path) as reader:
                assert reader.db.execute("SELECT 1 FROM historical_roots WHERE token=?", (token,)).fetchone() is None
            with HistoryReader(selected.directory) as reader:
                assert reader.db.execute("SELECT 1 FROM shared_attempts WHERE id=?", (attempt.attempt,)).fetchone() is None
            assert {revision.number for revision in read_revisions(selected.directory, selected.name)} == {second.number, third.number}
        finally:
            if shared is not None:
                await close_shared(shared, tmp_path / "shared-settlement")
            source_store.close()
            await pipeline.close()
    asyncio.run(run())


@pytest.mark.parametrize("alias", ["symlink", "duplicate"])
def test_actual_shared_source_aliases_refuse_before_publication(tmp_path, alias):
    async def run():
        pipeline, shared = Pipeline(tmp_path / "capture"), None
        try:
            selected, _, _, _ = await historical_workspace(pipeline, tmp_path, aliases=alias)
            shared = SharedMaps(pipeline.recorder, selected)
            shared.start()
            await until(lambda: shared.failures, shared)
            assert shared.published is None and shared.publications == 0
            assert shared.error == "failed"
        finally:
            if shared is not None:
                await close_shared(shared, tmp_path / "shared-settlement")
            await pipeline.close()
    asyncio.run(run())
