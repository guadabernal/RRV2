import asyncio
from dataclasses import asdict, replace
import hashlib
import os
import signal
import math
import multiprocessing
import subprocess
import time

import numpy as np
import pytest

from rrv2.api.remote import connect
from rrv2.mapping.graph import Anchor, Constraint, Node, Snapshot, compose, inverse
from rrv2.mapping.registration import Pair, Policy
from rrv2.mapping.shared import SharedMaps
from rrv2.mapping.shared_values import Alignment, Limits, graph_plan
from rrv2.protocol.map_query import CostQuery, Query, TileRequest
from rrv2.protocol.types import Code, Error, Ok
from rrv2.runtime.server import DEMO_TOKEN, FleetServer
from rrv2.storage.codec import decode
from rrv2.storage.shared import commit_revision, read_revisions
from rrv2.storage.store import DurableStore, HistoryReader

from test_shared_maps import (KEY, build, capture, cell, event, membership, observation,
                             crash_revision, response, until, workspace)

COV = ((.0001, .00002, 0.), (.00002, .0004, .00001), (0., .00001, .0001))


def fixture(tmp_path, robots=2):
    sources = tuple(capture(tmp_path / f"source{i}", [replace(observation(1, robot=i),
                            pose=(.025, .025, 0.))],
                            f"source{i}") for i in range(1, robots + 1))
    alignments = tuple(Alignment(i, f"odom/r{i}", "relative/study", (0., (i - 1) * .4, 0.),
                                "synthetic") for i in range(1, robots + 1))
    selection = workspace(tmp_path, sources, transforms=alignments)
    original = build(selection)
    store = DurableStore(selection.directory)
    try:
        request = dict(workspace=asdict(selection), deadline=time.monotonic() + 30)
        for _ in range(512):
            receipt = commit_revision(store, asdict(original), **request)
            if not receipt.get("progress"):
                assert receipt["status"] == "ok" and receipt["committed"]
                break
        else:
            raise AssertionError("source publication exceeded finite proof allowance")
    finally:
        store.close()
    nodes = tuple(Node(*n) for n in original.nodes)
    by_robot = {n.robot: n for n in nodes}
    first = by_robot[1]
    edges = tuple(Constraint(f"edge{i}", first.key, by_robot[i].key, first.revision,
                            by_robot[i].revision, (0., 0., 0.), COV, "synthetic",
                            kind="odometry") for i in range(2, robots + 1))
    snapshot = Snapshot(original.graph_source, 0, nodes, edges,
        (Anchor(first.key, selection.frame, (0., 0., 0.), COV, "synthetic", "synthetic"),))
    return selection, original, snapshot


def test_complete_reprojection_keeps_membership_and_clears_wall(tmp_path):
    pytest.importorskip("gtsam")
    selection, original, snapshot = fixture(tmp_path)
    selection = replace(selection, graph_plan=graph_plan(snapshot, source_prefix=original.sources))
    corrected = build(selection, 2)
    assert cell(original, .5, .4) > 50 and cell(original, .5, .4) != 255
    assert cell(corrected, .5, .4) == 255
    assert cell(corrected, .5, 0) > cell(original, .5, 0)
    assert membership(selection, corrected) == membership(selection, original)
    evidence = decode(corrected.graph)
    assert len(evidence["result"]["poses"]) == 2
    assert evidence["result"]["digest"] == snapshot.digest
    assert corrected.nodes == original.nodes


def test_graph_prefix_support_survives_append_and_rejects_changed_evidence(tmp_path):
    pytest.importorskip("gtsam")
    selection, original, snapshot = fixture(tmp_path)
    selection = replace(selection, graph_plan=graph_plan(snapshot, source_prefix=original.sources))
    source = selection.sources[0]
    store = DurableStore(source.directory)
    try:
        watermark = store.commit(event(observation(2, x=.1)))["ordinal"]
        assert store.commit(dict(kind="status", admission_loss=0, writer_loss=0))["completeness"] == "complete"
    finally:
        store.close()
    appended = replace(selection, sources=(replace(source, watermark=watermark),) + selection.sources[1:])
    corrected = build(appended, 2)
    assert corrected.membership_count == 3
    assert cell(corrected, .5, .4) == 255
    assert corrected.graph and corrected.nodes != original.nodes
    store = DurableStore(source.directory)
    try:
        conflict = store.commit(event(observation(1, distance=700)))
        assert conflict["status"] == "conflict" and conflict["ordinal"] == source.watermark
        assert not conflict["inserted"] and conflict["changed"]
        assert store.commit(dict(kind="status", admission_loss=0, writer_loss=0))["completeness"] == "complete"
    finally:
        store.close()
    with HistoryReader(source.directory) as reader:
        _, rows = reader.observation_page(after=0, through=watermark)
        assert rows[0][0] == conflict["ordinal"] and rows[0][2] == 1
        assert rows[0][1]["observation"] == replace(observation(1), pose=(.025, .025, 0.)).value()
    with pytest.raises(ValueError, match="stale_graph_nodes"):
        build(appended, 3)


@pytest.mark.parametrize("fault,committed", [
    ("before_file", False), ("file", False), ("fsync", False), ("rename", False),
    ("manifest", False), ("index", False), ("commit", True), ("receipt", True)])
def test_graph_and_cells_recover_together_after_writer_crash(tmp_path, fault, committed):
    pytest.importorskip("gtsam")
    selection, original, snapshot = fixture(tmp_path)
    configured = replace(selection, graph_plan=graph_plan(snapshot, source_prefix=original.sources))
    corrected = build(configured, 2)
    process = multiprocessing.get_context("spawn").Process(
        target=crash_revision, args=(selection.directory, corrected, fault))
    process.start()
    process.join(5)
    assert not process.is_alive() and process.exitcode == 73
    recovered = read_revisions(selection.directory, selection.name)[0]
    assert recovered == (corrected if committed else original)
    assert bool(recovered.graph) == committed


def test_configured_fleet_service_optimizes_and_recovers_one_complete_revision(tmp_path, monkeypatch):
    pytest.importorskip("gtsam")
    selection, original, snapshot = fixture(tmp_path)
    configured = replace(selection, graph_plan=graph_plan(snapshot, source_prefix=original.sources))
    monkeypatch.setenv("RRV2_CLIENT_API", "1")
    monkeypatch.setenv("RRV2_CLIENT_TOKEN", "k" * 32)
    monkeypatch.setenv("RRV2_CLIENT_PORT", "0")
    async def scenario():
        committed = None
        for index in range(2):
            server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path / f"capture{index}", shared_workspace=configured)
            await server.start("127.0.0.1", 0)
            client = None
            try:
                corrected = await until(lambda: server.shared_maps.published
                    if server.shared_maps.published and server.shared_maps.published.graph else None)
                client = (await connect(server._services._started[-1].endpoint, "k" * 32)).value
                ready = (await client.map_readiness(KEY)).value
                assert ready.available and ready.historical and not ready.ready
                q = Query(ready.frame, ready.revision, -1., -1., 64, 64, .05)
                answer = await response(lambda: client.occupancy(KEY, q))
                assert answer.value.cells == corrected.occupancy
                assert cell(corrected, .5, .4) == 255 and corrected.membership_count == 2
                assert type(await response(lambda: client.cost(KEY, CostQuery(q, .05, historical=True)))) is Ok
                assert type(await response(lambda: client.tile(KEY, TileRequest(q.frame, q.revision, 0, 0, 128)))) is Ok
                assert type(await client.list_robots()) is Ok
                if committed is not None:
                    assert corrected == committed
                committed = corrected
            finally:
                if client is not None:
                    await client.close()
                assert (await server.close()).settled
    asyncio.run(scenario())
    assert read_revisions(selection.directory, selection.name)[0].graph


def test_failed_stale_candidate_and_killed_graph_preserve_cached_publication(tmp_path):
    pytest.importorskip("gtsam")
    from rrv2.storage.recorder import Recorder
    selection, original, snapshot = fixture(tmp_path)
    async def scenario():
        recorder = Recorder(tmp_path / "capture")
        assert type(await recorder.astart()) is Ok
        shared = SharedMaps(recorder, selection, limits=Limits(slice_timeout=.2))
        shared.start()
        try:
            first = await until(lambda: shared.published)
            await until(lambda: shared.phase == "idle" and not shared.dirty)
            q = Query(first.frame, first.number, -1., -1., 64, 64, .05)
            await until(lambda: type(shared.query("occupancy", KEY, q)) is Ok)
            assert shared.optimize(replace(snapshot, source=bytes(32))) == Error(Code.STALE)
            assert shared.optimize(snapshot) == Ok(None)
            await until(lambda: shared.phase == "building")
            child = shared.worker.process
            os.kill(child.pid, signal.SIGSTOP)
            await until(lambda: child.exitcode is not None, 3)
            assert shared.published is first
            assert shared.query("occupancy", KEY, q).value.cells == first.occupancy
            assert shared.readiness(KEY).value.historical
            assert shared.inventory["children"] <= 1
        finally:
            assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(scenario())


def test_configured_registration_uses_actual_canonical_rays(tmp_path, monkeypatch):
    pytest.importorskip("gtsam")
    truth = (.15, -.1, .08)
    poses = [(float(x), -.5, math.pi / 2) for x in np.linspace(.01, 1.1, 50)]
    poses += [(-.5, float(y), 0.) for y in np.linspace(.01, 1.1, 50)]
    sources = []
    for robot in (1, 2):
        observations = [replace(observation(i, robot), pose=p if robot == 1 else compose(inverse(truth), p))
                        for i, p in enumerate(poses, 1)]
        sources.append(capture(tmp_path / f"source{robot}", observations, f"source{robot}"))
    selection = workspace(tmp_path, sources, transforms=tuple(
        Alignment(robot, f"odom/r{robot}", "relative/study", (0., 0., 0.), "synthetic") for robot in (1, 2)))
    original = build(selection)
    assert len(original.nodes) == 2
    nodes = tuple(Node(*node) for node in original.nodes)
    a, b = sorted(nodes, key=lambda n: n.robot)
    snapshot = Snapshot(original.graph_source, 0, nodes, anchors=(
        Anchor(a.key, selection.frame, (0., 0., 0.), COV, "synthetic", "synthetic"),))
    pair = Pair("registered", a.key, b.key, (0., 0., 0.),
                Policy(sigma_m=.01, uncertainty="synthetic", systematic=COV, minimum=32))
    selection = replace(selection, graph_plan=graph_plan(snapshot, (pair,), source_prefix=original.sources))
    monkeypatch.setenv("RRV2_CLIENT_API", "1")
    monkeypatch.setenv("RRV2_CLIENT_TOKEN", "k" * 32)
    monkeypatch.setenv("RRV2_CLIENT_PORT", "0")
    async def scenario():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path / "capture", shared_workspace=selection)
        await server.start("127.0.0.1", 0)
        client = None
        try:
            revision = await until(lambda: server.shared_maps.published)
            evidence = decode(revision.graph)
            edge = evidence["snapshot"]["constraints"][0]
            assert evidence["plan"] == hashlib.sha256(selection.graph_plan).digest()
            assert not snapshot.constraints and evidence["snapshot"] != asdict(snapshot)
            assert edge["key"] == pair.key and edge["support"] >= 32
            assert np.allclose(edge["measurement"], truth, atol=.02)
            assert abs(edge["covariance"][0][1]) > 1e-8
            client = (await connect(server._services._started[-1].endpoint, "k" * 32)).value
            q = Query(revision.frame, revision.number, -1., -1., 64, 64, .05)
            answer = await response(lambda: client.occupancy(KEY, q))
            assert answer.value.cells == revision.occupancy
            assert revision.membership_count == 200
            assert read_revisions(selection.directory, selection.name)[0] == revision
        finally:
            if client is not None:
                await client.close()
            assert (await server.close()).settled
            assert server.shared_maps.worker.process.exitcode is not None
            assert server.shared_maps.worker.task.done() and server.shared_maps.task.done()
    asyncio.run(scenario())


def test_new_submap_falls_back_without_applying_old_correction(tmp_path, monkeypatch):
    pytest.importorskip("gtsam")
    selection, original, snapshot = fixture(tmp_path)
    configured = replace(selection, graph_plan=graph_plan(snapshot, source_prefix=original.sources))
    monkeypatch.setenv("RRV2_CLIENT_API", "1")
    monkeypatch.setenv("RRV2_CLIENT_TOKEN", "k" * 32)
    monkeypatch.setenv("RRV2_CLIENT_PORT", "0")
    async def scenario():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path / "capture", shared_workspace=configured)
        await server.start("127.0.0.1", 0)
        client = None
        try:
            shared = server.shared_maps
            corrected = await until(lambda: shared.published if shared.published and shared.published.graph else None)
            client = (await connect(server._services._started[-1].endpoint, "k" * 32)).value
            old_query = Query(corrected.frame, corrected.number, -1., -1., 64, 64, .05)
            assert type(await response(lambda: client.occupancy(KEY, old_query))) is Ok
            source = selection.sources[0]
            def append():
                store = DurableStore(source.directory)
                watermark = store.commit(event(replace(observation(2), pose=(.025, 1.825, 0.))))["ordinal"]
                store.close()
                return watermark
            watermark = await asyncio.to_thread(append)
            assert shared.notice(source.name, watermark) == Ok(None)
            fallback = await until(lambda: shared.published if shared.published.membership_count == 3 else None)
            assert fallback.graph == b"" and not shared.workspace.graph_plan
            assert ("graph_unresolved", "graph_node_set_changed") in fallback.diagnostics
            assert len(fallback.nodes) == 3
            assert cell(fallback, .5, 1.8) != 255
            assert cell(fallback, .5, .4) != 255
            assert shared.previous is corrected and cell(corrected, .5, .4) == 255
            old_answer = await response(lambda: client.occupancy(KEY, old_query))
            new_query = replace(old_query, revision=fallback.number)
            new_answer = await response(lambda: client.occupancy(KEY, new_query))
            assert old_answer.value.cells == corrected.occupancy
            assert new_answer.value.cells == fallback.occupancy
            assert not (await client.map_readiness(KEY)).value.ready
        finally:
            if client is not None:
                await client.close()
            assert (await server.close()).settled
    asyncio.run(scenario())


@pytest.mark.parametrize("explicit", [False, True, "restart"])
def test_changed_original_support_revokes_corrected_publication(tmp_path, explicit):
    pytest.importorskip("gtsam")
    from rrv2.storage.recorder import Recorder
    selection, original, snapshot = fixture(tmp_path)
    configured = replace(selection, graph_plan=graph_plan(snapshot, source_prefix=original.sources))
    async def scenario():
        recorder = Recorder(tmp_path / "capture")
        assert type(await recorder.astart()) is Ok
        shared = SharedMaps(recorder, configured)
        shared.start()
        try:
            corrected = await until(lambda: shared.published if shared.published and shared.published.graph else None)
            q = Query(corrected.frame, corrected.number, -1., -1., 64, 64, .05)
            await until(lambda: type(shared.query("occupancy", KEY, q)) is Ok)
            source = selection.sources[0]
            def conflict():
                store = DurableStore(source.directory)
                assert store.commit(event(observation(1, distance=700)))["status"] == "conflict"
                store.close()
            await asyncio.to_thread(conflict)
            if explicit == "restart":
                shared.worker.process.kill()
            elif explicit:
                shared.notice(source.name, source.watermark, retracted=True)
                assert shared.published is None and shared.previous is None
            else:
                shared.select(shared.workspace)
            await until(lambda: shared.error == "stale_graph_nodes")
            assert shared.published is None and shared.previous is None
            assert shared.query("occupancy", KEY, q) == Error(Code.NOT_READY)
            assert shared.workspace.graph_plan
        finally:
            assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(scenario())


def test_graph_catalog_cap_does_not_cap_ordinary_membership(tmp_path):
    samples = [replace(observation(i), pose=(.025, .025 + (i % 2) * 1.8, 0.))
               for i in range(1, 258)]
    source = capture(tmp_path / "source", samples)
    selection = workspace(tmp_path, (source,))
    revision = build(selection)
    assert revision.membership_count == 257 and len(membership(selection, revision)) == 257
    assert not revision.nodes and ("graph_catalog_limit", "256") in revision.diagnostics
    assert any(cell != 255 for cell in revision.occupancy)


@pytest.mark.parametrize("pose", [(0., 0., 4.), (1e7, 0., 0.)])
def test_graph_initial_pose_bounds_do_not_restrict_supplied_alignment(tmp_path, pose):
    source = capture(tmp_path / "source", [observation(1)])
    selection = workspace(tmp_path, (source,), transforms=(
        Alignment(1, "odom/r1", "relative/study", pose, "synthetic"),))
    revision = build(selection)
    assert revision.membership_count == 1 and membership(selection, revision)[0][2] == "integrated"
    assert bool(revision.nodes) == (pose[0] == 0.)
    if not revision.nodes:
        assert ("graph_catalog_unavailable", "pose_extent") in revision.diagnostics


@pytest.mark.parametrize("conflict", [False, True])
def test_failed_graph_preserves_only_eligible_appended_publication(tmp_path, conflict):
    pytest.importorskip("gtsam")
    from rrv2.storage.recorder import Recorder
    selection, original, snapshot = fixture(tmp_path)
    configured = replace(selection, graph_plan=graph_plan(snapshot, source_prefix=original.sources))
    async def scenario():
        recorder = Recorder(tmp_path / "capture")
        assert type(await recorder.astart()) is Ok
        shared = SharedMaps(recorder, configured)
        shared.start()
        try:
            await until(lambda: shared.published if shared.published and shared.published.graph else None)
            source = selection.sources[0]
            def append():
                store = DurableStore(source.directory)
                watermark = store.commit(event(observation(2, x=.1)))["ordinal"]
                store.close()
                return watermark
            watermark = await asyncio.to_thread(append)
            shared.notice(source.name, watermark)
            corrected = await until(lambda: shared.published
                if shared.published and shared.published.membership_count == 3 else None)
            q = Query(corrected.frame, corrected.number, -1., -1., 64, 64, .05)
            await until(lambda: type(shared.query("occupancy", KEY, q)) is Ok)
            if conflict:
                def change():
                    store = DurableStore(source.directory)
                    assert store.commit(event(observation(2, x=.1, distance=700)))["status"] == "conflict"
                    store.close()
                await asyncio.to_thread(change)
            other = next(n for n in snapshot.nodes if n.robot == 2)
            impossible = replace(snapshot, anchors=snapshot.anchors + (
                Anchor(other.key, selection.frame, (0., 10., 0.), COV, "synthetic", "synthetic"),))
            shared.select(replace(shared.workspace, graph_plan=graph_plan(
                impossible, source_prefix=original.sources)))
            await until(lambda: shared.error == "invalid")
            assert shared.workspace.graph_plan
            if conflict:
                assert shared.published is None and shared.previous is None
                assert shared.query("occupancy", KEY, q) == Error(Code.NOT_READY)
            else:
                assert shared.published is corrected
                assert shared.query("occupancy", KEY, q).value.cells == corrected.occupancy
        finally:
            assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(scenario())


@pytest.mark.parametrize("robots", [4, 8, 16])
def test_graph_publication_with_continuous_append(tmp_path, robots, monkeypatch):
    pytest.importorskip("gtsam")
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "control"))
    from test_client_api import Rig, TOKEN
    from rrv2.simulation.robot import SimRobot, demo_profiles
    monkeypatch.setenv("RRV2_CLIENT_API", "1")
    monkeypatch.setenv("RRV2_CLIENT_TOKEN", TOKEN)
    monkeypatch.setenv("RRV2_CLIENT_PORT", "0")
    selection, original, snapshot = fixture(tmp_path, robots)
    async def scenario():
        rig = Rig(tmp_path / "capture")
        shared = rig.server.shared_maps = SharedMaps(rig.server.recorder, selection)
        await rig.start()
        robot = SimRobot(2, demo_profiles(2)["000000000002"], DEMO_TOKEN)
        robot_task = asyncio.create_task(robot.run("127.0.0.1", rig.server.port))
        try:
            await until(lambda: len(rig.server.sessions) == 2 and all(s.state for s in rig.server.sessions.values()))
            client = await rig.client()
            await until(lambda: shared.published and shared.phase == "idle")
            assert shared.optimize(snapshot) == Ok(None)
            publications, stops, rss = [], [], []
            started = time.monotonic()
            for sequence in range(2, 10):
                def append():
                    notices = []
                    for source, robot in zip(selection.sources, range(1, robots + 1)):
                        store = DurableStore(source.directory)
                        watermark = store.commit(event(observation(sequence, robot, x=sequence * .05)))["ordinal"]
                        store.close()
                        notices.append((source.name, watermark))
                    return notices
                for name, watermark in await asyncio.to_thread(append):
                    assert shared.notice(name, watermark) == Ok(None)
                await asyncio.sleep(.1)
                if shared.published.graph:
                    publications.append(shared.published.number)
                assert shared.inventory["children"] <= 1
                before = [s.packets for s in rig.server.sessions.values()]
                start = time.monotonic()
                assert await client.stop(1) == Ok(None)
                await until(lambda: all(not s.pending for s in rig.server.sessions.values()), 1)
                await until(lambda: all(s.packets > count for s, count in zip(rig.server.sessions.values(), before)), 1)
                stops.append(time.monotonic() - start)
                assert type(await client.list_robots()) is Ok
                output = await asyncio.to_thread(subprocess.check_output,
                    ["ps", "-o", "rss=", "-p", str(shared.worker.process.pid)], text=True)
                rss.append(int(output.strip()))
            await until(lambda: shared.published.membership_count == robots * 9, 20)
            assert shared.published.graph and shared.failures == 0
            assert publications
            assert cell(shared.published, .5, .4) == 255
            print(dict(robots=robots, observations=robots * 9, graph_publications=shared.publications,
                       during_append=publications, elapsed_s=time.monotonic() - started,
                       worker=shared.worker.inventory, child_rss_kib=rss, stop_and_progress_s=stops))
        finally:
            await rig.close()
            robot_task.cancel()
            await asyncio.gather(robot_task, return_exceptions=True)
            assert rig.server.close_result.settled
    asyncio.run(scenario())
