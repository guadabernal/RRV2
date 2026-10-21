import asyncio
from dataclasses import asdict, replace
import hashlib

import pytest

from rrv2.api.remote import connect
from rrv2.mapping.shared import SharedMaps
from rrv2.mapping.shared_values import SharedRevision, graph_plan
from rrv2.mapping.values import STATE_BYTES
from rrv2.protocol.map_query import Query
from rrv2.protocol.types import Code, Error, Ok
from rrv2.runtime.server import DEMO_TOKEN, FleetServer
from rrv2.storage.codec import decode, encode
from rrv2.storage.shared import read_revisions
from test_shared_maps import finish_revision
from rrv2.storage.store import DurableStore, HistoryReader
from test_shared_graph import fixture
from test_shared_maps import KEY, build, event, observation, response, until


def rows(directory):
    with HistoryReader(directory) as reader:
        return tuple(reader.db.iterdump())


def corrupt_graph(store, revision, fault):
    evidence = decode(revision.graph)
    if fault.startswith("missing_"):
        evidence.pop(fault.removeprefix("missing_"))
    elif fault == "plan_type":
        evidence["plan"] = "p" * 32
    elif fault == "prefix_shape":
        evidence["source_prefix"] = (None,)
    else:
        raise AssertionError(fault)
    fields = {**asdict(revision), "graph": encode(evidence)}
    before = tuple(store.db.iterdump())
    with pytest.raises(ValueError):
        SharedRevision(**fields)
    with pytest.raises(ValueError):
        finish_revision(store, fields)
    assert tuple(store.db.iterdump()) == before
    raw = encode(dict(kind="shared_revision", revision=fields), STATE_BYTES, 32768)
    chunk = store._write(raw)
    digest = hashlib.sha256(encode(fields, STATE_BYTES, 32768)).digest()
    with store.db:
        store.db.execute("INSERT INTO chunks VALUES (?,?,?)", chunk)
        store.db.execute("UPDATE shared_revisions SET chunk=?,digest=? WHERE number=?",
                         (chunk[0], digest, revision.number.to_bytes(8, "big")))


def recover_service(tmp_path, monkeypatch, configured, valid, *, expected_error=None):
    before = tuple(rows(source.directory) for source in configured.sources)
    retained = rows(configured.directory)
    monkeypatch.setenv("RRV2_CLIENT_API", "1")
    monkeypatch.setenv("RRV2_CLIENT_TOKEN", "r" * 32)
    monkeypatch.setenv("RRV2_CLIENT_PORT", "0")
    failures, publications = [], []
    receive, publish = SharedMaps._received, SharedMaps._publish

    def observed_receive(owner, raw):
        try:
            return receive(owner, raw)
        except Exception as error:
            failures.append(repr(error))
            raise

    def observed_publish(owner, revision):
        result = publish(owner, revision)
        publications.append(revision.number)
        return result

    monkeypatch.setattr(SharedMaps, "_received", observed_receive)
    monkeypatch.setattr(SharedMaps, "_publish", observed_publish)

    async def scenario():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path / "capture", shared_workspace=configured)
        remote = None
        try:
            await server.start("127.0.0.1", 0)
            owner = server.shared_maps
            if valid is not None:
                assert await until(lambda: owner.published) == valid
            await until(lambda: owner.phase == "idle" and owner.job is None and not owner.dirty)
            assert owner.error == expected_error
            remote = (await connect(server._services._started[-1].endpoint, "r" * 32)).value
            query = Query(configured.frame, valid.number if valid else 3, -1., -1., 64, 64, .05)
            if valid is None:
                result = await remote.occupancy(KEY, query)
                assert result == Error(Code.NOT_READY)
                assert await remote.map_readiness(KEY) == Error(Code.NOT_READY)
            else:
                result = await response(lambda: remote.occupancy(KEY, query))
                assert type(result) is Ok and result.value.cells == valid.occupancy
            assert owner.published == valid
            assert publications == ([] if valid is None else [valid.number])
            assert not failures and not owner.restarts
            assert owner.inventory["children"] == 1
            print(dict(restored=valid.number if valid else None, publications=publications,
                       public_type=type(result).__name__, callback_errors=failures,
                       error=owner.error, children=owner.inventory["children"]))
        finally:
            if remote is not None:
                await remote.close()
            assert (await server.close()).settled
            assert server.shared_maps.worker.process.exitcode is not None
            assert server.shared_maps.worker.task.done() and server.shared_maps.task.done()
            assert server.recorder.worker.process.exitcode is not None
            assert server.recorder.worker.task.done()
            assert tuple(rows(source.directory) for source in configured.sources) == before
            assert rows(configured.directory) == retained
            print(dict(service_settled=True, tasks_done=True, source_databases_unchanged=True))

    asyncio.run(scenario())


@pytest.mark.parametrize("invalid_number", [2, 3])
@pytest.mark.parametrize("fault", ["missing_snapshot", "missing_result", "missing_plan",
                                  "missing_source_prefix", "plan_type", "prefix_shape"])
def test_actual_graph_recovers_companion_from_malformed_persisted_record(
        tmp_path, monkeypatch, invalid_number, fault):
    pytest.importorskip("gtsam")
    selected, original, snapshot = fixture(tmp_path)
    configured = replace(selected, graph_plan=graph_plan(snapshot, source_prefix=original.sources))
    corrected = build(configured, 2)
    newer = replace(corrected, number=3)
    valid, invalid = (newer, corrected) if invalid_number == 2 else (corrected, newer)
    store = DurableStore(configured.directory)
    try:
        for revision in (corrected, newer):
            finish_revision(store, asdict(revision))
        corrupt_graph(store, invalid, fault)
        assert read_revisions(configured.directory, configured.name) == (valid,)
    finally:
        store.close()
    recover_service(tmp_path, monkeypatch, configured, valid)
    assert read_revisions(configured.directory, configured.name) == (valid,)


def test_two_malformed_graph_candidates_remain_unavailable(tmp_path, monkeypatch):
    pytest.importorskip("gtsam")
    selected, original, snapshot = fixture(tmp_path)
    configured = replace(selected, graph_plan=graph_plan(snapshot, source_prefix=original.sources))
    corrected = build(configured, 2)
    store = DurableStore(configured.directory)
    try:
        for number in (2, 3):
            candidate = replace(corrected, number=number)
            finish_revision(store, asdict(candidate))
            corrupt_graph(store, candidate, "missing_plan")
        with pytest.raises(ValueError, match="no checked shared revision"):
            read_revisions(configured.directory, configured.name)
    finally:
        store.close()
    requested = replace(configured, graph_plan=graph_plan(
        replace(snapshot, source=b"x" * 32), source_prefix=original.sources))
    recover_service(tmp_path, monkeypatch, requested, None, expected_error="stale_graph_nodes")
    with pytest.raises(ValueError, match="no checked shared revision"):
        read_revisions(configured.directory, configured.name)


@pytest.mark.parametrize("mode", ["historical_plan", "empty_prefix", "appended_support"])
def test_valid_historical_graph_metadata_recovers(tmp_path, monkeypatch, mode):
    pytest.importorskip("gtsam")
    selected, original, snapshot = fixture(tmp_path)
    configured = replace(selected, graph_plan=graph_plan(snapshot,
        source_prefix=() if mode == "empty_prefix" else original.sources))
    if mode == "appended_support":
        source = configured.sources[0]
        store = DurableStore(source.directory)
        try:
            watermark = store.commit(event(observation(2, x=.1)))["ordinal"]
        finally:
            store.close()
        configured = replace(configured, sources=(replace(source, watermark=watermark),)
                             + configured.sources[1:])
    corrected = build(configured, 2)
    if mode == "appended_support":
        assert corrected.nodes != original.nodes and corrected.membership_count == 3
        assert decode(corrected.graph)["source_prefix"] == original.sources
    store = DurableStore(configured.directory)
    try:
        finish_revision(store, asdict(corrected))
    finally:
        store.close()
    if mode == "historical_plan":
        prefix = ((original.sources[0][0], "f" * 32, *original.sources[0][2:]),)
        configured = replace(configured, graph_plan=graph_plan(
            snapshot, source_prefix=prefix + original.sources[1:]))
    recover_service(tmp_path, monkeypatch, configured, corrected,
                    expected_error="stale_graph_prefix" if mode == "historical_plan" else None)
