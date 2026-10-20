import asyncio
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from rrv2.api.remote import connect
from rrv2.mapping.values import ObservationId
from rrv2.protocol.map_query import Query
from rrv2.protocol.types import Ok
from rrv2.runtime.server import FleetServer, DEMO_TOKEN
from rrv2.simulation.robot import SimRobot, demo_profiles
from rrv2.storage.shared import commit_revision
from rrv2.storage.store import DurableStore, HistoryReader
from test_shared_maps import (KEY, GEOMETRY, build, capture, event, membership,
                             observation, response, until, workspace)


def save_revision(selected, revision, *, corrupt=False):
    store = DurableStore(selected.directory)
    try:
        commit_revision(store, asdict(revision))
        if corrupt:
            path = store.db.execute(
                "SELECT c.path FROM shared_revisions r JOIN chunks c ON c.hash=r.chunk "
                "WHERE r.number=?", (revision.number.to_bytes(8, "big"),)).fetchone()[0]
            (Path(selected.directory) / path).write_bytes(b"corrupt")
    finally:
        store.close()


def restart_query(tmp_path, monkeypatch, selected):
    monkeypatch.setenv("RRV2_CLIENT_API", "1")
    monkeypatch.setenv("RRV2_CLIENT_TOKEN", "k" * 32)
    monkeypatch.setenv("RRV2_CLIENT_PORT", "0")

    async def scenario():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path / "capture",
                             shared_workspace=selected)
        await server.start("127.0.0.1", 0)
        remote = None
        try:
            recovered = await until(lambda: server.shared_maps.published)
            remote = (await connect(server._services._started[-1].endpoint, "k" * 32)).value
            query = Query(recovered.frame, recovered.number, -1., -1., 64, 64, .05)
            result = await response(lambda: remote.occupancy(KEY, query))
            assert type(result) is Ok
            readiness = (await remote.map_readiness(KEY)).value
            assert readiness.available and readiness.historical and not readiness.ready
            return recovered, result.value.cells
        finally:
            if remote is not None:
                await remote.close()
            assert (await server.close()).settled

    return asyncio.run(scenario())


@pytest.mark.parametrize("variant", ["content", "gap", "pose", "frame", "geometry"])
@pytest.mark.parametrize("include_later", [False, True])
@pytest.mark.parametrize("corrupt_head", [False, True])
def test_restart_checks_same_key_evidence_within_current_selection(
        tmp_path, monkeypatch, variant, include_later, corrupt_head):
    native = replace(observation(1), id=ObservationId(1, 71, "tof:0", 1),
        payload=b"\0" + SimRobot(1, demo_profiles(1)[KEY], DEMO_TOKEN)._tof(0))
    geometry = (dict(GEOMETRY[0], rows=8),)
    a = capture(tmp_path / "a", [native], "a", geometry)
    b = capture(tmp_path / "b", [], "b", geometry)
    selected = workspace(tmp_path, [a, b])
    first = build(selected)
    assert any(value != 255 for value in first.occupancy)
    save_revision(selected, first)
    if corrupt_head:
        save_revision(selected, build(selected, 2), corrupt=True)
    changes = {
        "content": dict(payload=native.payload[:-1] + bytes([native.payload[-1] ^ 1])),
        "gap": dict(gap=True),
        "pose": dict(pose=(.2, 0., 0.)),
        "frame": dict(frame="odom/other"),
        "geometry": {},
    }
    changed_geometry = (dict(geometry[0], origin=(.1, 0., 0.)),) if variant == "geometry" else geometry
    store = DurableStore(b.directory)
    result = store.commit(dict(event(replace(native, **changes[variant])), geometry=changed_geometry))
    store.close()
    assert result["ordinal"] == 1 and b.watermark == 0
    if include_later:
        selected = replace(selected, sources=(a, replace(b, watermark=result["ordinal"])))
    with HistoryReader(b.directory) as reader:
        retained = tuple(reader.observation_page(after=0, through=1)[1])

    recovered, cells = restart_query(tmp_path, monkeypatch, selected)

    if include_later:
        assert recovered.number > (2 if corrupt_head else 1)
        assert cells == bytes([255]) * 4096
        expected = "conflict" if variant == "content" else "projection_conflict"
        assert [row[2] for row in membership(selected, recovered)] == [expected]
    else:
        assert recovered == first and cells == first.occupancy
        assert membership(selected, recovered) == membership(selected, first)
    with HistoryReader(b.directory) as reader:
        assert tuple(reader.observation_page(after=0, through=1)[1]) == retained


@pytest.mark.parametrize("addition", ["identical", "unrelated"])
def test_restart_preserves_original_membership_with_nonconflicting_additions(
        tmp_path, monkeypatch, addition):
    a = capture(tmp_path / "a", [observation(1)], "a")
    b = capture(tmp_path / "b", [observation(3, pose=False)], "b")
    selected = workspace(tmp_path, [a, b])
    first = build(selected)
    saved_membership = membership(selected, first)
    save_revision(selected, first)
    store = DurableStore(b.directory)
    value = observation(1) if addition == "identical" else observation(2, x=.4)
    result = store.commit(event(value))
    store.close()
    assert result["ordinal"] > b.watermark
    selected = replace(selected, sources=(a, replace(b, watermark=result["ordinal"])))

    recovered, cells = restart_query(tmp_path, monkeypatch, selected)

    assert recovered == first and cells == first.occupancy
    assert membership(selected, recovered) == saved_membership


def test_later_identical_record_cannot_replace_missing_frozen_contribution(tmp_path, monkeypatch):
    a = capture(tmp_path / "a", [observation(1)], "a")
    selected = workspace(tmp_path, [a])
    first = build(selected)
    unproven = replace(first, sources=((a.name, a.capture, 0, *first.sources[0][3:]),))
    save_revision(selected, unproven)

    recovered, cells = restart_query(tmp_path, monkeypatch, selected)

    assert recovered.number > unproven.number
    assert recovered.sources == first.sources
    assert cells == first.occupancy
    assert membership(selected, recovered) == membership(selected, first)
