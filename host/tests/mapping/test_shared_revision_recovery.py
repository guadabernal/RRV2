import asyncio
from dataclasses import asdict, replace

import pytest

from rrv2.api.remote import connect
from rrv2.protocol.map_query import Query
from rrv2.protocol.types import Ok
from rrv2.runtime.server import DEMO_TOKEN, FleetServer
from rrv2.storage.codec import encode
from rrv2.storage.shared import read_revisions
from test_shared_maps import finish_revision
from rrv2.storage.store import DurableStore, HistoryReader
from test_shared_maps import KEY, build, capture, observation, response, until, workspace


@pytest.mark.parametrize("number", [1, 2])
@pytest.mark.parametrize("fault", ["kind", "shape", "graph", "workspace", "number"])
def test_service_recovers_checked_companion_without_rewriting_history(tmp_path, monkeypatch, number, fault):
    source = capture(tmp_path / "source", [observation(1)])
    selected = workspace(tmp_path, [source])
    first = build(selected)
    second = replace(first, number=2)
    valid, invalid = (second, first) if number == 1 else (first, second)
    store = DurableStore(selected.directory)
    try:
        for value in (first, second):
            finish_revision(store, asdict(value))
        payload = dict(kind="shared_revision", revision=asdict(invalid))
        expected = invalid.digest
        if fault == "kind":
            payload = dict(kind="shared_membership", members=())
        elif fault == "shape":
            payload["revision"] = None
        elif fault == "graph":
            payload["revision"]["graph"] = encode(dict(snapshot=None))
        else:
            changed = replace(invalid, **({"workspace": "other"} if fault == "workspace" else {"number": 7}))
            payload["revision"] = asdict(changed)
            expected = changed.digest
        chunk = store._write(encode(payload))
        with store.db:
            store.db.execute("INSERT INTO chunks VALUES (?,?,?)", chunk)
            store.db.execute("UPDATE shared_revisions SET chunk=?,digest=? WHERE number=?",
                             (chunk[0], expected, number.to_bytes(8, "big")))
        retained = tuple(store.db.iterdump())
    finally:
        store.close()
    with HistoryReader(source.directory) as reader:
        source_rows = tuple(reader.db.iterdump())
    monkeypatch.setenv("RRV2_CLIENT_API", "1")
    monkeypatch.setenv("RRV2_CLIENT_TOKEN", "k" * 32)
    monkeypatch.setenv("RRV2_CLIENT_PORT", "0")

    async def scenario():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path / "capture", shared_workspace=selected)
        await server.start("127.0.0.1", 0)
        remote = None
        try:
            recovered = await until(lambda: server.shared_maps.published)
            assert recovered == valid
            remote = (await connect(server._services._started[-1].endpoint, "k" * 32)).value
            query = Query(valid.frame, valid.number, -1., -1., 64, 64, .05)
            result = await response(lambda: remote.occupancy(KEY, query))
            assert type(result) is Ok and result.value.cells == valid.occupancy
            assert not server.shared_maps.restarts
            assert server.shared_maps.inventory["children"] == 1
        finally:
            if remote is not None:
                await remote.close()
            assert (await server.close()).settled
            assert server.shared_maps.worker.process.exitcode is not None

    asyncio.run(scenario())
    assert read_revisions(selected.directory, selected.name) == (valid,)
    with HistoryReader(selected.directory) as reader:
        assert tuple(reader.db.iterdump()) == retained
    with HistoryReader(source.directory) as reader:
        assert tuple(reader.db.iterdump()) == source_rows
