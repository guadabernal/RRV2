import asyncio
from dataclasses import asdict, replace
import multiprocessing
import os
import signal
import shutil
import subprocess
import threading
import time

import numpy as np
import pytest

from rrv2.api.framing import MAX_RESPONSE, encode as frame_encode
from rrv2.api.maps import query_value, result_value
from rrv2.api.remote import connect
from rrv2.mapping.fusion import Build, materialize
from rrv2.mapping.geometry import SensorGeometry
from rrv2.mapping.shared import SharedMaps
from rrv2.mapping.shared_values import Alignment, Limits, Source, Workspace
from rrv2.mapping.submaps import Submaps
from rrv2.mapping.values import Observation, ObservationId
from rrv2.protocol.map_query import Cost, CostQuery, Occupancy, Query, Readiness, Tile, TileRequest
from rrv2.protocol.types import Code, Error, Ok
from rrv2.runtime.server import FleetServer, DEMO_TOKEN
from rrv2.storage.codec import encode
from rrv2.storage.recorder import Recorder
from rrv2.storage.shared import commit_page, commit_revision, read_membership, read_revisions
from rrv2.storage.store import DurableStore


def finish_revision(store, value):
    for _ in range(len(value["membership_pages"]) + 16):
        receipt = commit_revision(store, value)
        if not receipt.get("progress"):
            return receipt
    raise AssertionError("bounded revision progress did not finish")

KEY = "000000000001"
GEOMETRY = (asdict(SensorGeometry("front", 0, (0., 0., 0.),
    ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.)), 1, "row", 1, 1, .5, .5,
    .01, 1.2, 1., 0., 0)),)


def observation(sequence, robot=1, *, x=0., distance=500, ms=None, pose=True):
    payload = encode(dict(sensor=0, dist=((distance,),), status=((5,),)))
    return Observation(ObservationId(robot, None, "tof:0", sequence, "a" * 32), None,
        None, f"odom/r{robot}", None, sequence * 100 if ms is None else ms, 123456789,
        (x, 0., 0.) if pose else None, payload, "tof")


def event(value):
    return dict(kind="observation", observation=value.value(), geometry=GEOMETRY,
                delivery=dict(session=9, generation=2, arrival_ns=987654321, historical=True))


def capture(path, values, name="source", geometry=GEOMETRY):
    store = DurableStore(path)
    watermark = 0
    for value in values:
        watermark = max(watermark, store.commit({**event(value), "geometry": geometry})["ordinal"])
    store.commit(dict(kind="status", admission_loss=0, writer_loss=0))
    source = Source(name, str(path), store.source, watermark)
    store.close()
    return source


def workspace(tmp_path, sources, *, transforms=None):
    return Workspace("study", str(tmp_path / "workspace"), tuple(sources),
        transforms or (Alignment(1, "odom/r1", "relative/study", (0., 0., 0.), "synthetic"),),
        "relative/study", -1., -1., 64, 64, .05)


def build(selection, number=1, limits=Limits()):
    candidate = Build(selection, number, limits)
    try:
        for _ in range(10000):
            result = candidate.advance()
            if type(result) is tuple:
                store = DurableStore(selection.directory)
                try:
                    commit_page(store, result)
                finally:
                    store.close()
            elif result is not None:
                return result
        raise AssertionError("build did not finish")
    finally:
        candidate.close()


def membership(selection, revision):
    return tuple(member for page in read_membership(selection.directory, revision) for member in page)


def cell(revision, x, y):
    x0, y0, width, _, resolution = revision.region
    return revision.occupancy[int(round((y - y0) / resolution)) * width + int(round((x - x0) / resolution))]


def test_unique_physical_votes_pending_and_transform_replacement(tmp_path):
    source = capture(tmp_path / "source", [observation(1), observation(2, x=.1, ms=110),
                                          observation(3, x=.2, ms=120)])
    shutil.copytree(source.directory, tmp_path / "copy")
    copy = replace(source, name="copy", directory=str(tmp_path / "copy"))
    original = build(workspace(tmp_path, [source]))
    duplicate = build(workspace(tmp_path, [source, copy]))
    assert original.occupancy == duplicate.occupancy
    assert [m[2] for m in membership(workspace(tmp_path, [source]), original)] == ["integrated", "pending_replaced", "integrated"]
    assert len({m[0] for m in membership(workspace(tmp_path, [source, copy]), duplicate)}) == 3
    moved_selection = replace(workspace(tmp_path, [source]), alignments=(
        Alignment(1, "odom/r1", "relative/study", (0., 1., 0.), "synthetic"),))
    moved = build(moved_selection, 2)
    assert cell(original, .5, 0) > 50 and cell(original, .5, 0) != 255
    assert cell(moved, .5, 0) == 255
    assert cell(moved, .5, 1) == cell(original, .5, 0)


def test_conflicts_and_missing_pose_never_vote(tmp_path):
    a = capture(tmp_path / "a", [observation(1), observation(2, pose=False)])
    b = capture(tmp_path / "b", [observation(1, distance=600)], "b")
    result = build(workspace(tmp_path, [a, b]))
    assert [m[2] for m in membership(workspace(tmp_path, [a, b]), result)] == ["conflict", "unprojected"]
    assert set(result.occupancy) == {255}
    store = DurableStore(a.directory)
    assert store.commit(event(observation(1, distance=700)))["status"] == "conflict"
    store.close()
    assert membership(workspace(tmp_path, [a]), build(workspace(tmp_path, [a])))[0][2] == "conflict"


def test_source_completeness_and_loss_counts_remain_historical(tmp_path):
    source = capture(tmp_path / "source", [observation(1)])
    store = DurableStore(source.directory)
    store.commit(dict(kind="status", admission_loss=7, writer_loss=3))
    store.close()
    revision = build(workspace(tmp_path, [source]))
    assert revision.sources == ((source.name, source.capture, source.watermark, "incomplete", 7, 3),)
    assert revision.diagnostics == (("capture_incomplete", source.name),)


def test_projection_ambiguity_is_distinct_from_raw_conflict(tmp_path):
    first = observation(1)
    first = replace(first, id=replace(first.id, boot=123, legacy_source=None))
    a = capture(tmp_path / "a", [first])
    b = capture(tmp_path / "b", [replace(first, pose=(1., 0., 0.))], "b")
    result = build(workspace(tmp_path, [a, b]))
    assert membership(workspace(tmp_path, [a, b]), result)[0][2] == "projection_conflict"
    assert set(result.occupancy) == {255}


def test_canonical_late_rebuild_two_robot_conflict_and_resolution(tmp_path):
    a = capture(tmp_path / "a", [observation(2, x=.1), observation(1)])
    b = capture(tmp_path / "b", [observation(1, robot=2)], "b")
    transforms = (Alignment(1, "odom/r1", "relative/study", (0., 0., 0.), "synthetic"),
                  Alignment(2, "odom/r2", "relative/study", (.5, 0., np.pi), "synthetic"))
    result = build(workspace(tmp_path, [a, b], transforms=transforms))
    assert result.membership_count == 3
    assert all(m[2] == "integrated" for m in membership(workspace(tmp_path, [a, b], transforms=transforms), result))
    assert any(result.conflicts)
    q = Query(result.frame, result.number, -1., -1., 128, 128, .025)
    upsampled = materialize(result, "occupancy", asdict(q))
    original = np.frombuffer(result.occupancy, dtype="u1").reshape(64, 64)
    assert np.array_equal(np.frombuffer(upsampled, dtype="u1").reshape(128, 128),
                          np.repeat(np.repeat(original, 2, 0), 2, 1))
    q = Query(result.frame, result.number, -.1, -.1, 8, 8, .05)
    cost = materialize(result, "cost", asdict(CostQuery(q, .05, historical=True)))
    assert all(v in (0, 254, 255) for v in cost)
    assert 254 in cost and 255 in cost


def test_actual_mapper_reports_keyframe_saturation_and_pose_settle():
    results = []
    maps = Submaps(lambda *value: results.append(value))
    maps.apply(observation(1), GEOMETRY)
    maps.apply(observation(2), GEOMETRY)
    assert [r[1] for r in results] == ["integrated", "keyframe_skip"]
    maps.live.cfg.match = False
    for index in range(3, 20):
        maps.apply(observation(index), GEOMETRY)
    assert maps.live.grid.max() == 8
    assert len([r for r in results if r[1] == "integrated"]) == 18
    maps.live.cfg.match = True
    maps.live.cfg.match_min_points = 1
    maps.live.rays = 600
    maps.live._search = lambda *args: (.02, 0., 0.)
    maps.apply(observation(20, x=.1), GEOMETRY)
    assert results[-1][1] == "pose_settle"


def crash_revision(directory, revision, fault):
    store = DurableStore(directory, fault=fault)
    finish_revision(store, asdict(revision))


@pytest.mark.parametrize("fault,committed", [
    ("before_file", False), ("file", False), ("fsync", False), ("rename", False),
    ("manifest", False), ("index", False), ("commit", True), ("receipt", True)])
def test_revision_crash_atomicity(tmp_path, fault, committed):
    source = capture(tmp_path / "source", [observation(1)])
    selection = workspace(tmp_path, [source])
    first = build(selection)
    store = DurableStore(selection.directory)
    finish_revision(store, asdict(first))
    store.close()
    second = build(replace(selection, alignments=(
        replace(selection.alignments[0], pose=(0., 1., 0.)),)), 2)
    process = multiprocessing.get_context("spawn").Process(
        target=crash_revision, args=(selection.directory, second, fault))
    process.start()
    process.join(10)
    assert process.exitcode == 73
    recovered = read_revisions(selection.directory, selection.name)[0]
    assert recovered == (second if committed else first)


async def until(predicate, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        await asyncio.sleep(.01)
    raise AssertionError("condition did not complete")


async def response(call):
    answer = await call()
    for _ in range(200):
        if type(answer) is Ok or answer.code != Code.NOT_READY:
            return answer
        await asyncio.sleep(.01)
        answer = await call()
    return answer


def test_actual_authenticated_service_queries_and_historical_restart(tmp_path, monkeypatch):
    source = capture(tmp_path / "source", [observation(1)])
    selection = workspace(tmp_path, [source])
    monkeypatch.setenv("RRV2_CLIENT_API", "1")
    monkeypatch.setenv("RRV2_CLIENT_TOKEN", "k" * 32)
    monkeypatch.setenv("RRV2_CLIENT_PORT", "0")
    async def scenario():
        for index in range(2):
            server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path / f"capture{index}", shared_workspace=selection)
            await server.start("127.0.0.1", 0)
            client = None
            try:
                await until(lambda: server.shared_maps.published)
                assert server._services._navigation.ports.map_query is server.shared_maps.port
                service = server._services._started[-1]
                client = (await connect(service.endpoint, "k" * 32)).value
                ready = (await client.map_readiness(KEY)).value
                assert ready.available and ready.historical and not ready.ready
                assert ready.age_ms == 2**32 - 1
                query = Query(ready.frame, ready.revision, -1., -1., 256, 256, .05)
                numeric = await response(lambda: client.occupancy(KEY, query))
                assert type(numeric) is Ok
                assert len(numeric.value.cells) == 65536
                assert np.array_equal(np.frombuffer(numeric.value.cells, dtype="u1").reshape(256, 256)[:64, :64],
                    np.frombuffer(server.shared_maps.published.occupancy, dtype="u1").reshape(64, 64))
                costs = await response(lambda: client.cost(KEY, CostQuery(query, .05, historical=True)))
                assert type(costs) is Ok and len(costs.value.cells) == 65536
                assert await client.cost(KEY, CostQuery(query, .05)) == Error(Code.NOT_READY)
                tile = await response(lambda: client.tile(KEY, TileRequest(ready.frame, ready.revision, 0, 0, 512)))
                assert type(tile) is Ok and tile.value.bytes.startswith(b"\x89PNG")
                assert await client.occupancy(KEY, replace(query, revision=ready.revision + 100)) == Error(Code.STALE)
                assert type(await client.list_robots()) is Ok
            finally:
                if client is not None:
                    await client.close()
                result = await server.close()
                assert result.settled
                assert server.shared_maps.inventory["children"] == 0
    asyncio.run(scenario())


def test_maximum_wire_envelopes_and_lossless_revision():
    revision = 2**64 - 1
    query = Query("relative/test", revision, 0., 0., 256, 256, .01)
    values = (Occupancy(query, bytes(65536), revision),
              Cost(CostQuery(query, 0., historical=True), bytes(65536), revision),
              Tile(TileRequest(query.frame, revision, 0, 0, 512), "image/png", b"x" * (96 * 1024)))
    for value in values:
        packet = frame_encode(dict(id=revision, ok=True, value=result_value(value), code=None))
        assert len(packet) <= MAX_RESPONSE + 4
        assert str(revision).encode() in packet
    assert query_value(query)["revision"] == str(revision)
    with pytest.raises(ValueError):
        Tile(values[-1].request, "image/png", b"x" * (96 * 1024 + 1))


def test_streamed_full_history_and_explicit_scratch_capacity(tmp_path):
    source = capture(tmp_path / "source", (observation(i) for i in range(1, 2201)))
    selection = workspace(tmp_path, [source])
    revision = build(selection)
    members = membership(selection, revision)
    assert revision.membership_count == len(members) == 2200
    assert len(revision.membership_pages) == 18
    assert len({m[0] for m in members}) == 2200
    assert all(m[2] in ("integrated", "keyframe_skip") for m in members)
    assert any(m[4] == 2 for m in members)
    with pytest.raises(OverflowError, match="scratch inventory full"):
        build(selection, 2, Limits(scratch_bytes=32768))
    store = DurableStore(selection.directory)
    try:
        finish_revision(store, asdict(revision))
        with pytest.raises(ValueError, match="incomplete membership"):
            finish_revision(store, asdict(replace(revision, number=2,
                            membership_count=revision.membership_count - 1)))
    finally:
        store.close()
    assert read_revisions(selection.directory, selection.name)[0] == revision


def test_corrupt_membership_falls_back_to_complete_prior_revision(tmp_path):
    source = capture(tmp_path / "source", [observation(1)])
    selection = workspace(tmp_path, [source])
    first = build(selection)
    store = DurableStore(selection.directory)
    finish_revision(store, asdict(first))
    raw = DurableStore(source.directory)
    watermark = raw.commit(event(observation(2, x=.1)))["ordinal"]
    raw.close()
    second = build(replace(selection, sources=(replace(source, watermark=watermark),)), 2)
    finish_revision(store, asdict(second))
    path = store.db.execute("SELECT c.path FROM shared_membership m JOIN chunks c ON c.hash=m.chunk "
                            "WHERE m.digest=?", (second.membership_pages[0],)).fetchone()[0]
    (store.directory / path).write_bytes(b"corrupt")
    store.close()
    assert read_revisions(selection.directory, selection.name) == (first,)


@pytest.mark.parametrize("robots", [4, 8, 16])
def test_continuous_sources_publish_past_inventory_boundary(tmp_path, robots):
    geometry = tuple(asdict(replace(SensorGeometry(**GEOMETRY[0]), slot=index,
                                    sensor_id=f"sensor{index}")) for index in range(3))
    def sample(sequence, robot, sensor):
        value = observation(sequence, robot)
        return replace(value, id=replace(value.id, stream=f"tof:{sensor}"),
                       payload=encode(dict(sensor=sensor, dist=((500,),), status=((5,),))))

    seeds, ticks = 1536 // (robots * 3), 160 if robots == 4 else 100
    sources = tuple(capture(tmp_path / f"source{robot}",
                    (sample(sequence, robot, sensor) for sequence in range(1, seeds + 1) for sensor in range(3)),
                    f"robot{robot}", geometry)
                    for robot in range(1, robots + 1))
    alignments = tuple(Alignment(robot, f"odom/r{robot}", "relative/study",
                                 (0., robot * .02, 0.), "synthetic")
                       for robot in range(1, robots + 1))
    selection = workspace(tmp_path, sources, transforms=alignments)
    expected = robots * (seeds + ticks) * 3
    stopped = threading.Event()

    def produce(loop, shared):
        stores = [DurableStore(source.directory) for source in sources]
        try:
            next_tick = time.monotonic()
            for sequence in range(seeds + 1, seeds + ticks + 1):
                if stopped.is_set():
                    return
                for robot, (store, source) in enumerate(zip(stores, sources), 1):
                    for sensor in range(3):
                        value = sample(sequence, robot, sensor)
                        result = store.commit({**event(value), "geometry": geometry})
                        assert result["status"] == "ok"
                    loop.call_soon_threadsafe(shared.notice, source.name, result["ordinal"])
                next_tick += .1
                stopped.wait(max(0, next_tick - time.monotonic()))
            for store in stores:
                store.commit(dict(kind="status", admission_loss=0, writer_loss=0))
        finally:
            for store in stores:
                store.close()

    async def scenario():
        recorder = Recorder(tmp_path / "capture")
        assert type(await recorder.astart()) is Ok
        shared = SharedMaps(recorder, selection)
        shared.start()
        producer = asyncio.create_task(asyncio.to_thread(produce, asyncio.get_running_loop(), shared))
        seen, rss, peak_cache, errors = [], [], 0, []
        started = time.monotonic()
        try:
            while not producer.done() or not shared.published or shared.published.membership_count < expected:
                await asyncio.sleep(.05)
                assert time.monotonic() - started < 60
                inventory = shared.inventory
                assert inventory["children"] <= 1 and inventory["pending_queries"] <= 16
                assert inventory["cache_entries"] <= 64 and inventory["cache_bytes"] <= 16 * 1024 * 1024
                peak_cache = max(peak_cache, inventory["cache_bytes"])
                if inventory["error"]:
                    errors.append(inventory["error"])
                revision = shared.published
                if revision and (not seen or seen[-1][0] != revision.number):
                    seen.append((revision.number, revision.membership_count, not producer.done()))
                    output = await asyncio.to_thread(subprocess.check_output,
                        ["ps", "-o", "rss=", "-p", str(shared.worker.process.pid)], text=True)
                    rss.append(int(output.strip()))
                if revision:
                    query = Query(revision.frame, revision.number, -1., -1., 64, 64, .05)
                    answer = shared.port.occupancy(KEY, query)
                    assert type(answer) is Ok or answer.code == Code.NOT_READY
            await producer
            assert shared.published.membership_count > 2048
            assert len([item for item in seen if item[1] > 0 and item[2]]) >= 2
            assert any(item[1] > 2048 and item[2] for item in seen)
            assert shared.failures == 0 and not errors
            assert sum(len(page) for page in read_membership(selection.directory, shared.published)) == expected
            print(dict(robots=robots, streams=3, requested_hz=10, observations=expected,
                       publications=seen, child_rss_kib=rss, cache_bytes=peak_cache,
                       elapsed_s=round(time.monotonic() - started, 3), errors=errors))
        finally:
            stopped.set()
            await producer
            assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(scenario())


def test_query_capacity_retraction_and_worker_recovery(tmp_path):
    source = capture(tmp_path / "source", [observation(1)])
    selection = workspace(tmp_path, [source])
    async def scenario():
        recorder = Recorder(tmp_path / "capture")
        assert type(await recorder.astart()) is Ok
        shared = SharedMaps(recorder, selection, limits=Limits(pending_queries=2, cache_entries=2))
        shared.start()
        try:
            first = await until(lambda: shared.published)
            q = Query(first.frame, first.number, 0., 0., 16, 16, .05)
            assert shared.query("occupancy", KEY, q) == Error(Code.NOT_READY)
            assert shared.query("occupancy", KEY, replace(q, x0_m=.1)) == Error(Code.NOT_READY)
            assert shared.query("occupancy", KEY, replace(q, x0_m=.2)) == Error(Code.FULL)
            await until(lambda: type(shared.query("occupancy", KEY, q)) is Ok)
            child = shared.worker.process
            child.kill()
            await until(lambda: shared.worker is not None and shared.worker.process.pid != child.pid, 5)
            await until(lambda: shared.phase == "idle")
            assert child.exitcode is not None and shared.inventory["children"] == 1
            assert shared.published.occupancy == first.occupancy
            moved = replace(selection, alignments=(replace(selection.alignments[0], pose=(0., 1., 0.)),))
            assert shared.select(moved) == Ok(None)
            assert shared.query("occupancy", KEY, q) == Error(Code.NOT_READY)
            await until(lambda: shared.published is not None and shared.published.number > first.number)
            assert cell(shared.published, .5, 0) == 255
            assert cell(shared.published, .5, 1) != 255
            assert shared.published.selection == moved.selection
        finally:
            assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(scenario())


def test_capacity_failure_keeps_prior_revision_and_reports_full(tmp_path):
    source = capture(tmp_path / "source", [observation(1)])
    selection = workspace(tmp_path, [source])
    async def scenario():
        recorder = Recorder(tmp_path / "capture")
        assert type(await recorder.astart()) is Ok
        shared = SharedMaps(recorder, selection, limits=Limits(scratch_bytes=32768))
        shared.start()
        try:
            first = await until(lambda: shared.published)
            def append():
                store = DurableStore(source.directory)
                try:
                    for sequence in range(2, 102):
                        result = store.commit(event(observation(sequence)))
                    return result["ordinal"]
                finally:
                    store.close()
            watermark = await asyncio.to_thread(append)
            shared.notice(source.name, watermark)
            await until(lambda: shared.inventory["error"] == "full")
            assert shared.published is first and shared.publications == 1 and shared.failures == 1
            query = Query(first.frame, first.number, -1., -1., 64, 64, .05)
            await until(lambda: type(shared.query("occupancy", KEY, query)) is Ok)
            assert shared.query("occupancy", KEY, query).value.cells == first.occupancy
            assert recorder.last_error is None
        finally:
            assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(scenario())


def test_stalled_shared_worker_and_writer_preserve_actual_control_and_close(tmp_path, monkeypatch):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "control"))
    from test_client_api import Rig, TOKEN
    from rrv2.simulation.robot import SimRobot, demo_profiles
    source = capture(tmp_path / "source", [observation(1)])
    monkeypatch.setenv("RRV2_CLIENT_API", "1")
    monkeypatch.setenv("RRV2_CLIENT_TOKEN", TOKEN)
    monkeypatch.setenv("RRV2_CLIENT_PORT", "0")
    async def scenario():
        rig = Rig(tmp_path / "capture")
        server = rig.server
        server.shared_maps = SharedMaps(server.recorder, workspace(tmp_path, [source]))
        await rig.start()
        robot = SimRobot(2, demo_profiles(2)["000000000002"], DEMO_TOKEN)
        task = asyncio.create_task(robot.run("127.0.0.1", server.port))
        try:
            await until(lambda: len(server.sessions) == 2 and all(s.state for s in server.sessions.values()))
            await until(lambda: server.shared_maps.published)
            client = await rig.client()
            child = server.shared_maps.worker.process
            writer = server.recorder.worker.process
            os.kill(child.pid, signal.SIGSTOP)
            os.kill(writer.pid, signal.SIGSTOP)
            before = [s.packets for s in server.sessions.values()]
            start = time.monotonic()
            assert await client.stop(1) == Ok(None)
            await server.stop(["000000000002"])
            await until(lambda: all(not s.pending for s in server.sessions.values()), .5)
            await until(lambda: all(s.packets > count for s, count in zip(server.sessions.values(), before)), .5)
            assert type(await client.list_robots()) is Ok
            assert any(getattr(command, "opcode", None) == "stop" for command in rig.commands)
            print(dict(stalled_stop_and_two_robot_progress_s=time.monotonic() - start))
        finally:
            await rig.close()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            assert server.close_result.settled
            assert server.shared_maps.worker.process.exitcode is not None
            assert server.recorder.worker.process.exitcode is not None
            assert server.shared_maps.inventory["children"] == 0
    asyncio.run(scenario())


def test_writer_delay_fences_retracted_candidate_and_restart_limit(tmp_path):
    source = capture(tmp_path / "source", [observation(1)])
    selection = workspace(tmp_path, [source])
    async def scenario():
        recorder = Recorder(tmp_path / "capture")
        assert type(await recorder.astart()) is Ok
        shared = SharedMaps(recorder, selection)
        shared.start()
        try:
            first = await until(lambda: shared.published)
            os.kill(recorder.worker.process.pid, signal.SIGSTOP)
            shared.notice(source.name, source.watermark, retracted=True)
            await until(lambda: shared.phase == "budget")
            assert shared.published is None
            moved = replace(selection, alignments=(replace(selection.alignments[0], pose=(0., 1., 0.)),))
            shared.select(moved)
            os.kill(recorder.worker.process.pid, signal.SIGCONT)
            await until(lambda: shared.published)
            assert shared.published.selection == moved.selection and shared.published.number > first.number
            assert cell(shared.published, .5, 0) == 255
            for count in range(3):
                child = shared.worker.process
                child.kill()
                await until(lambda: child.exitcode is not None)
                if count < 2:
                    await until(lambda: shared.worker is not None and shared.worker.process.pid != child.pid, 6)
                    await until(lambda: shared.phase == "idle")
            await until(lambda: shared.inventory["error"] == "restart_limit")
            assert shared.inventory["children"] == 0 and shared.failures == 3
        finally:
            assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(scenario())


def test_slow_api_reader_has_bounded_map_replies_and_other_client_progress(tmp_path, monkeypatch):
    from rrv2.api.framing import read
    source = capture(tmp_path / "source", [observation(1)])
    monkeypatch.setenv("RRV2_CLIENT_API", "1")
    monkeypatch.setenv("RRV2_CLIENT_TOKEN", "k" * 32)
    monkeypatch.setenv("RRV2_CLIENT_PORT", "0")
    async def scenario():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path / "capture",
                             shared_workspace=workspace(tmp_path, [source]))
        await server.start("127.0.0.1", 0)
        client = writer = None
        try:
            revision = await until(lambda: server.shared_maps.published)
            service = server._services._started[-1]
            client = (await connect(service.endpoint, "k" * 32)).value
            query = Query(revision.frame, revision.number, -1., -1., 256, 256, .05)
            assert type(await response(lambda: client.occupancy(KEY, query))) is Ok
            previous = set(service.clients)
            address, port = service.endpoint.address.rsplit(":", 1)
            reader, writer = await asyncio.open_connection(address, int(port))
            writer.write(frame_encode(dict(id=0, op="auth", args=dict(credential="k" * 32))))
            await writer.drain()
            assert (await read(reader, MAX_RESPONSE))["ok"]
            peer = next(iter(service.clients - previous))
            blocked = asyncio.Event()
            monkeypatch.setattr(peer.writer, "drain", blocked.wait)
            maximum = 0
            for index in range(1, 8):
                if peer.closed:
                    break
                writer.write(frame_encode(dict(id=index, op="occupancy",
                    args=dict(robot=KEY, request=query_value(query)))))
                await writer.drain()
                await until(lambda: peer.last_id == index)
                await until(lambda: peer.operation.done())
                maximum = max(maximum, sum(len(packet) for packet in peer.replies))
                assert len(peer.replies) <= 4 and maximum <= 4 * (MAX_RESPONSE + 4)
            assert peer.closed and maximum >= 3 * 131072
            assert type(await client.list_robots()) is Ok
            assert type(await client.occupancy(KEY, query)) is Ok
        finally:
            if writer is not None:
                writer.close()
                await writer.wait_closed()
            if client is not None:
                await client.close()
            assert (await server.close()).settled
    asyncio.run(scenario())
