import asyncio
from dataclasses import asdict, replace
from pathlib import Path
import sqlite3

import pytest

from rrv2.api.remote import connect
from rrv2.mapping.graph import Anchor, Snapshot
from rrv2.mapping.shared import SharedMaps, SharedWorker
from rrv2.mapping.shared_values import Limits, graph_plan
from rrv2.protocol.map_query import Query
from rrv2.protocol.types import Code, Error, Ok
from rrv2.runtime.server import DEMO_TOKEN, FleetServer
from rrv2.storage.codec import decode, encode
from rrv2.storage.recorder import Recorder
from rrv2.storage.store import DurableStore, HistoryReader

from test_shared_graph import COV, fixture
from test_shared_maps import KEY, build, capture, event, observation, response, until


@pytest.mark.parametrize("failure", ["solver", "stale_prefix", "scratch"])
@pytest.mark.parametrize("conflict", [False, True])
def test_candidate_failure_checks_current_and_previous_graph_publications(
        tmp_path, monkeypatch, failure, conflict):
    pytest.importorskip("gtsam")
    selection, original, snapshot = fixture(tmp_path)
    configured = replace(selection, graph_plan=graph_plan(snapshot, source_prefix=original.sources))
    monkeypatch.setenv("RRV2_CLIENT_API", "1")
    monkeypatch.setenv("RRV2_CLIENT_TOKEN", "e" * 32)
    monkeypatch.setenv("RRV2_CLIENT_PORT", "0")
    scratch = Path(selection.directory) / ".shared-build.sqlite"

    def append(sequence, *, distance=500):
        store = DurableStore(selection.sources[0].directory)
        try:
            return store.commit(event(observation(sequence, x=sequence * .05, distance=distance)))
        finally:
            store.close()

    async def scenario():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path / "capture", shared_workspace=configured)
        await server.start("127.0.0.1", 0)
        client = None
        try:
            shared = server.shared_maps
            first = await until(lambda: shared.published if shared.published and shared.published.graph else None)
            client = (await connect(server._services._started[-1].endpoint, "e" * 32)).value
            revisions = []
            for sequence in (2, 3):
                result = await asyncio.to_thread(append, sequence)
                assert shared.notice(selection.sources[0].name, result["ordinal"]) == Ok(None)
                revision = await until(lambda: shared.published
                    if shared.published and shared.published.membership_count == sequence + 1 else None)
                await until(lambda: shared.phase == "idle" and not shared.dirty)
                query = Query(revision.frame, revision.number, -1., -1., 64, 64, .05)
                assert (await response(lambda: client.occupancy(KEY, query))).value.cells == revision.occupancy
                revisions.append((revision, query))
            assert shared.previous == revisions[0][0]
            expired = Query(first.frame, first.number, -1., -1., 64, 64, .05)
            assert await client.occupancy(KEY, expired) == Error(Code.STALE)
            if conflict:
                assert (await asyncio.to_thread(append, 2, distance=700))["status"] == "conflict"
            if failure == "solver":
                other = next(node for node in snapshot.nodes if node.robot == 2)
                impossible = replace(snapshot, anchors=snapshot.anchors + (
                    Anchor(other.key, selection.frame, (0., 10., 0.), COV, "synthetic", "synthetic"),))
                plan = graph_plan(impossible, source_prefix=original.sources)
                expected = "invalid"
            elif failure == "stale_prefix":
                prefix = list(original.sources)
                prefix[0] = (prefix[0][0], "f" * 32, *prefix[0][2:])
                plan = graph_plan(snapshot, source_prefix=tuple(prefix))
                expected = "stale_graph_prefix"
            else:
                scratch.mkdir()
                plan = configured.graph_plan
                expected = "failed"
            assert shared.select(replace(shared.workspace, graph_plan=plan)) == Ok(None)
            await until(lambda: shared.error == expected and shared.phase == "idle" and not shared.dirty)
            for revision, query in revisions:
                result = await client.occupancy(KEY, query)
                if conflict:
                    assert result == Error(Code.NOT_READY)
                else:
                    assert result.value.cells == revision.occupancy
            if conflict:
                assert shared.published is None and shared.previous is None
                assert shared.cache_bytes == 0 and not shared.cache
                assert await client.map_readiness(KEY) == Error(Code.NOT_READY)
            else:
                assert shared.published == revisions[-1][0] and shared.previous == revisions[0][0]
                assert shared.cache_bytes == sum(size for _, size in shared.cache.values())
                assert (await client.map_readiness(KEY)).value.available
            child = shared.worker.process
            child.kill()
            await until(lambda: child.exitcode is not None)
            await until(lambda: shared.worker is not None and shared.worker.process.pid != child.pid
                        and shared.phase == "idle" and not shared.dirty)
            assert shared.inventory["children"] == 1 and child.exitcode is not None
            if conflict:
                assert await client.occupancy(KEY, revisions[-1][1]) == Error(Code.NOT_READY)
                assert shared.published is None and shared.previous is None
            else:
                result = await response(lambda: client.occupancy(KEY, revisions[-1][1]))
                assert result.value.cells == revisions[-1][0].occupancy
                assert shared.previous is None
                assert await client.occupancy(KEY, revisions[0][1]) == Error(Code.STALE)
                if failure == "scratch":
                    scratch.rmdir()
                assert shared.select(replace(shared.workspace, graph_plan=configured.graph_plan)) == Ok(None)
                result = await asyncio.to_thread(append, 4)
                assert shared.notice(selection.sources[0].name, result["ordinal"]) == Ok(None)
                later = await until(lambda: shared.published
                    if shared.published and shared.published.membership_count == 5 else None)
                assert later.graph and later.number > revisions[-1][0].number
                query = Query(later.frame, later.number, -1., -1., 64, 64, .05)
                assert (await response(lambda: client.occupancy(KEY, query))).value.cells == later.occupancy
        finally:
            if client is not None:
                await client.close()
            assert (await server.close()).settled
            assert shared.worker.process.exitcode is not None
    asyncio.run(scenario())


def test_retained_graph_validation_respects_explicit_historical_source_prefix(tmp_path):
    pytest.importorskip("gtsam")
    selection, _, snapshot = fixture(tmp_path)
    later = capture(tmp_path / "later", [], "later")
    selection = replace(selection, sources=selection.sources + (later,))
    original = build(selection, 2)
    snapshot = Snapshot(original.graph_source, 0, snapshot.nodes, snapshot.constraints, snapshot.anchors)
    configured = replace(selection, graph_plan=graph_plan(snapshot, source_prefix=original.sources))

    async def scenario():
        recorder = Recorder(tmp_path / "capture")
        assert type(await recorder.astart()) is Ok
        shared = SharedMaps(recorder, configured)
        shared.start()
        try:
            corrected = await until(lambda: shared.published if shared.published and shared.published.graph else None)
            await until(lambda: shared.phase == "idle" and not shared.dirty)
            query = Query(corrected.frame, corrected.number, -1., -1., 64, 64, .05)
            await until(lambda: type(shared.query("occupancy", KEY, query)) is Ok)
            store = DurableStore(later.directory)
            watermark = store.commit(event(observation(1, distance=700)))["ordinal"]
            store.close()
            prefix = list(original.sources)
            prefix[0] = (prefix[0][0], "f" * 32, *prefix[0][2:])
            plan = graph_plan(snapshot, source_prefix=tuple(prefix))
            assert shared.select(replace(shared.workspace, graph_plan=plan)) == Ok(None)
            await until(lambda: shared.error == "stale_graph_prefix" and shared.phase == "idle")
            assert shared.published == corrected
            assert shared.query("occupancy", KEY, query).value.cells == corrected.occupancy
            assert shared.notice(later.name, watermark) == Ok(None)
            await until(lambda: shared.published is None and shared.phase == "idle" and not shared.dirty)
            assert shared.query("occupancy", KEY, query) == Error(Code.NOT_READY)
        finally:
            assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(scenario())


@pytest.mark.parametrize("conflict", [False, True])
def test_retained_validation_closes_bounded_read_only_sources_before_constructor(
        tmp_path, monkeypatch, conflict):
    pytest.importorskip("gtsam")
    from rrv2.mapping import fusion, shared
    selection, original, snapshot = fixture(tmp_path)
    source = selection.sources[0]
    store = DurableStore(source.directory)
    for sequence in range(2, 22):
        watermark = store.commit(event(observation(sequence, x=.05)))["ordinal"]
    store.close()
    configured = replace(selection, sources=(replace(source, watermark=watermark),) + selection.sources[1:],
                         graph_plan=graph_plan(snapshot, source_prefix=original.sources))
    revision = build(configured, 2)
    if conflict:
        store = DurableStore(source.directory)
        assert store.commit(event(observation(21, x=.05, distance=700)))["status"] == "conflict"
        store.close()
    readers = []
    reads = []

    class Reader(HistoryReader):
        def __init__(self, directory):
            super().__init__(directory)
            readers.append(self)
            with pytest.raises(sqlite3.OperationalError, match="readonly"):
                self.db.execute("CREATE TABLE forbidden (value)")

        def _read(self, *args):
            reads.append(args)
            return super()._read(*args)

    def fail_constructor(*args, **kwargs):
        assert readers
        for reader in readers:
            with pytest.raises(sqlite3.ProgrammingError, match="closed"):
                reader.db.execute("SELECT 1")
        raise OSError("constructor unavailable")

    monkeypatch.setattr(fusion, "HistoryReader", Reader)
    monkeypatch.setattr(shared, "Build", fail_constructor)
    worker = SharedWorker(dict(limits=asdict(Limits())))
    worker.revisions[revision.number] = revision
    assert decode(worker(encode(dict(kind="validate", workspace=asdict(configured),
                                    retained=(revision.number,)))))["status"] == "ok"
    turns = 0
    while True:
        before = len(reads)
        result = decode(worker(encode(dict(kind="validate_advance"))))
        turns += 1
        assert len(reads) - before <= 8 * len(configured.sources)
        if result["status"] != "ok" or result["value"] is not None:
            break
        assert turns < 10
    assert turns >= 3 and worker.eligibility is None
    for reader in readers:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            reader.db.execute("SELECT 1")
    if conflict:
        assert result == dict(status="graph_rejected", reason="ineligible_publication")
    else:
        assert result["value"] is True
        assert decode(worker(encode(dict(kind="begin", workspace=asdict(configured),
            number=3, scratch_bytes=Limits().scratch_bytes)))) == dict(status="failed")
