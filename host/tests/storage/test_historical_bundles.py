import asyncio
from dataclasses import replace
import json
import os
from pathlib import Path
import uuid

import pytest

from rrv2.mapping.values import Observation, STATE_BYTES
from rrv2.mapping.worker import MapperWorker, decode_result
from rrv2.protocol.types import Ok
from rrv2.storage.bundles import BundleReader, BundleRef, PAGE_BYTES, SourceCut
from rrv2.storage.codec import decode, encode
from rrv2.storage.coverage import Prefix
from rrv2.storage.recorder import Recorder
from rrv2.storage.replay import ReplayJob
from rrv2.storage.store import HistoryReader, StoreWorker
from rrv2.workers import MapperSlots
from test_replay_enrichment import state
from test_storage_coverage import barrier, gap


def request(owner, value):
    limit = {"history_checkpoint": STATE_BYTES, "history_page": PAGE_BYTES}.get(value["kind"], 65536)
    staged = value["kind"] in ("history_begin", "history_page", "history_checkpoint", "history_install", "history_pin",
                               "shared_prepare", "shared_pin", "shared_revision")
    for _ in range(64 if staged else 1):
        result = decode(owner(encode(dict(value, ticket=owner.last_ticket + 1), limit, 32768)))
        if result["status"] != "ok" or not staged or not result.get("progress"):
            return result
    raise AssertionError("bounded request progress did not finish")


class Pipeline:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.recorder = Recorder(directory)
        self.slots = MapperSlots(1)
        self.mapper = None

    async def start(self, *, anchored=True):
        assert type(await self.recorder.astart()) is Ok
        self.mapper = self.slots.create(MapperWorker, {},
            lambda raw: self.recorder.history_result(decode_result(raw)))
        for number in (1, 2, 3):
            assert type(self.recorder.offer_replay(state(number, origin=anchored and number == 1))) is Ok
        assert type(await self.recorder.flush()) is Ok

    def begin(self, *, intercept=None, current=lambda: True):
        completed = asyncio.get_running_loop().create_future()
        def complete(*result):
            if not completed.done():
                completed.set_result(result)
        def dispatch(raw):
            if intercept is not None:
                intercept(decode(raw))
            return self.mapper.submit(raw)
        operation = self.recorder.reconstruct(1, 1, dispatch, self.mapper.submit, current, complete)
        return operation, completed

    async def reconstruct(self):
        operation, completed = self.begin()
        result = await asyncio.wait_for(completed, 5)
        assert operation.finished and not self.recorder.histories
        return result

    async def close(self):
        mapped = await self.slots.close()
        stored = await self.recorder.aclose()
        children = []
        for role, worker in (("mapper", self.mapper), ("writer", self.recorder.worker)):
            if worker is None:
                continue
            try:
                os.kill(worker.process.pid, 0)
                present = True
            except ProcessLookupError:
                present = False
            children.append(dict(role=role, pid=worker.process.pid,
                exit=worker.process.exitcode, present=present, task_done=worker.task.done()))
        (self.directory / "settlement.json").write_text(json.dumps(dict(
            mapper_settled=mapped.settled, writer_settled=stored.settled, children=children), indent=2))
        assert mapped.settled and stored.settled
        assert all(not child["present"] and child["task_done"] for child in children)


def test_actual_writer_mapper_installs_complete_bundle_and_keeps_raw_facts(tmp_path):
    async def run():
        pipeline = Pipeline(tmp_path)
        try:
            await pipeline.start()
            status, result, prefix, reference = await pipeline.reconstruct()
            assert status == "ok" and type(reference) is BundleRef
            assert pipeline.recorder.coverage.accepts(prefix)
            with BundleReader(pipeline.recorder.path, reference, prefix=prefix) as reader:
                rows = tuple(row for index in range(len(reader.value["pages"])) for row in reader.page(index))
                assert [row["observation"]["pose"][0] for row in rows] == pytest.approx([0., .1, .2])
                assert reader.checkpoint() == result["checkpoint"]
                assert reader.history.checkpoint(1) == (0, None)
                with pytest.raises(ValueError, match="durable seal"):
                    reader.history.export_jsonl(tmp_path / "unsupported.jsonl")
                assert not (tmp_path / "unsupported.jsonl").exists()
            with HistoryReader(pipeline.recorder.path) as reader:
                raw = [value["observation"] for _, value in reader.events(canonical=True)]
                assert [value["pose"] for value in raw] == [(0., 0., 0.), None, None]
                assert [value["received_ns"] for value in raw] == [10, None, None]
            assert type(pipeline.recorder.offer_replay(state(4))) is Ok
            assert type(await pipeline.recorder.flush()) is Ok
            assert pipeline.recorder.coverage.accepts(prefix)
            with BundleReader(pipeline.recorder.path, reference, prefix=prefix) as reader:
                assert reader.checkpoint() == result["checkpoint"]
        finally:
            await pipeline.close()
        with BundleReader(pipeline.recorder.path, reference) as reader:
            assert reader.checkpoint() == result["checkpoint"]
    asyncio.run(run())


def test_unknown_only_actual_operation_finishes_without_bundle_or_raw_loss(tmp_path):
    async def run():
        pipeline = Pipeline(tmp_path)
        try:
            await pipeline.start(anchored=False)
            status, _, prefix, reference = await pipeline.reconstruct()
            assert status == "unknown" and reference is None
            assert pipeline.recorder.coverage.accepts(prefix)
            assert pipeline.recorder.admission_loss == 0 and pipeline.recorder.last_error is None
            assert type(await pipeline.recorder.flush()) is Ok
            with HistoryReader(pipeline.recorder.path) as reader:
                assert reader.db.execute("SELECT count(*) FROM historical_bundles").fetchone() == (0,)
        finally:
            await pipeline.close()
    asyncio.run(run())


@pytest.mark.parametrize("change", ["mutation", "native_gap", "parent_loss", "retire"])
def test_late_actual_mapper_result_never_restores_retired_permission(tmp_path, change):
    async def run():
        pipeline = Pipeline(tmp_path)
        current = [True]
        try:
            await pipeline.start()
            admitted = []
            def intercept(value):
                if value["kind"] != "history":
                    return
                if change == "mutation":
                    changed = state(2)
                    changed["observation"] = replace(Observation.read(changed["observation"]), sensor_generation=4).value()
                    admitted.append(pipeline.recorder.offer_replay(changed))
                elif change == "native_gap":
                    admitted.append(pipeline.recorder.offer_replay(gap()))
                elif change == "parent_loss":
                    pipeline.recorder.coverage.quarantine("test_admission_refused")
                else:
                    current[0] = False
            operation, completed = pipeline.begin(intercept=intercept, current=lambda: current[0])
            status, _, prefix, reference = await asyncio.wait_for(completed, 5)
            assert status != "ok" and reference is None and operation.finished
            assert all(type(value) is Ok for value in admitted)
            assert type(await pipeline.recorder.flush()) is Ok
            assert not pipeline.recorder.histories
            if change != "retire":
                assert not pipeline.recorder.coverage.accepts(prefix)
            with HistoryReader(pipeline.recorder.path) as reader:
                assert reader.db.execute("SELECT count(*) FROM historical_bundles").fetchone() == (0,)
        finally:
            await pipeline.close()
    asyncio.run(run())


def staged(owner):
    prefix = barrier(owner)
    job = uuid.uuid4().hex
    assert request(owner, dict(kind="history_begin", job=job, prefix=prefix, robot=1))["status"] == "ok"
    replay = ReplayJob(owner.store.directory, 1, prefix=prefix)
    pages = []
    try:
        while not replay.done:
            rows = replay.advance()
            if rows:
                page = dict(version=1, rows=rows)
                assert request(owner, dict(kind="history_page", job=job, slot=len(pages), page=page))["status"] == "ok"
                pages.append(page)
        saved = replay.reconstruction.checkpoint()
    finally:
        replay.close()
    checkpoint = dict(version=1, cut=SourceCut.from_prefix(Prefix.read(prefix)).value(), robot=1,
                      state=saved.state, checksum=saved.checksum)
    assert request(owner, dict(kind="history_checkpoint", job=job, checkpoint=checkpoint))["status"] == "ok"
    for _ in range(len(pages) * 32 + 8):
        verified = request(owner, dict(kind="history_verify", job=job))
        assert verified["status"] == "ok"
        if verified["verified"]:
            break
    assert verified["verified"]
    return job, prefix, pages, checkpoint


def test_repeated_stage_install_and_checkpoint_cut_conflict(tmp_path):
    owner = StoreWorker(dict(directory=tmp_path))
    try:
        for number in (1, 2, 3):
            assert request(owner, state(number, origin=number == 1))["status"] == "ok"
        job, prefix, pages, checkpoint = staged(owner)
        install = dict(kind="history_install", job=job, root="output/1")
        first = request(owner, install)
        assert first["status"] == "ok"
        assert request(owner, install)["installed"] == first["installed"]
        assert request(owner, dict(kind="history_page", job=job, slot=0, page=pages[0]))["status"] == "ok"
        assert request(owner, dict(kind="history_checkpoint", job=job, checkpoint=checkpoint))["status"] == "ok"
        bad = dict(checkpoint, cut=dict(checkpoint["cut"], mutation=1))
        assert request(owner, dict(kind="history_checkpoint", job=job, checkpoint=bad))["status"] == "failed"
        assert owner.store.coverage()["healthy"]
        second, _, _, _ = staged(owner)
        repeated = dict(kind="history_install", job=second, root="output/1")
        assert request(owner, repeated)["installed"] == first["installed"]
        assert request(owner, repeated)["installed"] == first["installed"]
        with BundleReader(tmp_path, first["installed"], prefix=prefix) as reader:
            assert reader.checkpoint() == checkpoint["state"]
    finally:
        owner.store.close()


def test_held_reader_does_not_make_incremental_collection_spin(tmp_path, monkeypatch):
    from test_historical_work_bounds import Work
    from test_historical_bundle_inventory import closure, assert_bytes
    owner = StoreWorker(dict(directory=tmp_path))
    work = None
    try:
        request(owner, state(1, origin=True))
        job, prefix, _, _ = staged(owner)
        receipt = request(owner, dict(kind="history_install", job=job, root="selection"))
        reference = BundleRef.read(receipt["installed"])
        with BundleReader(tmp_path, reference, prefix=prefix) as reader:
            retained = closure(reader)
            assert request(owner, dict(kind="history_release", root="selection", digest=reference.digest))["status"] == "ok"
            work = Work(monkeypatch)
            phases = []
            for _ in range(5):
                phases.append(owner.bundles.collect_phase)
                held = request(owner, dict(kind="history_collect"))
                assert held["status"] == "ok"
                assert_bytes(tmp_path, retained)
                if not held["progress"]:
                    break
            assert phases == ["descriptors", "descriptors", "cleanup", "locks", "locks"]
            assert not held["progress"]
            assert reader.checkpoint()
        receipts = []
        for _ in range(32):
            result = request(owner, dict(kind="history_collect"))
            receipts.append(result)
            assert result["status"] == "ok"
            if not result["progress"]:
                break
        assert not receipts[-1]["progress"]
        assert owner.store.db.execute("SELECT count(*) FROM historical_files").fetchone() == (0,)
        assert owner.store.db.execute("SELECT count(*) FROM historical_locks").fetchone() == (0,)
        assert not tuple(tmp_path.glob("history-*.chunk*"))
    finally:
        if work is not None:
            work.save(tmp_path / "observed-work.json")
        owner.store.close()
