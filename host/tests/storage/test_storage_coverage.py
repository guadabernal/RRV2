import asyncio
from dataclasses import asdict
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import signal
import time

import pytest

from rrv2.protocol.replay import ReplayGap, Source, encode as replay_bytes
from rrv2.protocol.types import Code, Error, Identity, Ok
from rrv2.storage.codec import decode, encode
from rrv2.storage.coverage import MAX_COUNTER, Prefix, SHARED_REQUESTS
from rrv2.storage.ownership import mutating
from rrv2.storage.recorder import Recorder
from rrv2.storage.store import DurableStore, HistoryReader, StoreWorker, usage
from test_replay_enrichment import state


def request(owner, value):
    return decode(owner(encode(dict(value, ticket=owner.last_ticket + 1))))


def barrier(owner):
    receipt = request(owner, dict(kind="history_barrier", cut=owner.last_ticket, revision=0))
    assert receipt["status"] == "ok"
    return receipt["certificate"]


def gap():
    value = ReplayGap(Identity(1, 2, 5), Source(1, 2, 2), 3, 3, 150000, 150000, 1, 90, 4)
    return dict(kind="retention_gap", payload=replay_bytes(value), identity=asdict(value.delivery), delivery={})


def test_exact_writer_cut_accepts_tail_and_rejects_older_mutation(tmp_path):
    owner = StoreWorker(dict(directory=tmp_path))
    try:
        assert request(owner, state(1))["inserted"]
        prefix = barrier(owner)
        assert prefix["through"] == 1
        assert request(owner, state(2))["inserted"]
        assert not request(owner, state(1))["changed"]
        with HistoryReader(tmp_path, prefix=prefix) as held:
            assert len(list(held.events(canonical=True))) == 1
            assert request(owner, state(1, origin=True))["changed"]
            assert next(held.events())[1]["observation"]["pose"] is None
            with pytest.raises(ValueError, match="prefix"):
                HistoryReader(tmp_path, prefix=prefix)
        newer = barrier(owner)
        assert newer["mutation"] == prefix["mutation"] + 1
        assert newer["through"] == 2
        with HistoryReader(tmp_path, prefix=newer) as reader:
            assert next(reader.events())[1]["observation"]["pose"] == (0., 0., 0.)
        request(owner, gap())
        with pytest.raises(ValueError, match="prefix"):
            HistoryReader(tmp_path, prefix=newer)
    finally:
        owner.store.close()


def test_prefix_binds_directory_object_and_stable_capture_identity(tmp_path):
    path = tmp_path / "capture"
    owner = StoreWorker(dict(directory=path))
    request(owner, state(1))
    prefix = barrier(owner)
    alias = tmp_path / "alias"
    alias.symlink_to(path, target_is_directory=True)
    with HistoryReader(alias, prefix=prefix) as reader:
        assert reader.source_watermark == 1
    assert request(owner, dict(kind="status", admission_loss=0))["completeness"] == "complete"
    owner.store.close()
    copied = tmp_path / "copied"
    shutil.copytree(path, copied)
    with pytest.raises(ValueError, match="prefix"):
        HistoryReader(copied, prefix=prefix)
    reopened = StoreWorker(dict(directory=path))
    try:
        current = barrier(reopened)
        assert current["source"] == prefix["source"] and current["epoch"] != prefix["epoch"]
        assert current["storage"] == prefix["storage"]
        with pytest.raises(ValueError, match="prefix"):
            HistoryReader(path, prefix=prefix)
    finally:
        reopened.store.close()


@pytest.mark.parametrize("legacy_complete", [False, True])
def test_unclean_or_old_complete_cannot_be_recertified(tmp_path, legacy_complete):
    original = DurableStore(tmp_path)
    original.commit(state(1))
    source = original.source
    if legacy_complete:
        with mutating(original), original.db:
            original.db.execute("DROP TABLE capture_current")
            original.db.execute("DROP TABLE capture_epochs")
            original.db.execute("UPDATE capture_status SET state='complete'")
    original.close()
    owner = StoreWorker(dict(directory=tmp_path))
    try:
        assert owner.store.source == source and not owner.store.coverage()["healthy"]
        result = request(owner, dict(kind="history_barrier", cut=0, revision=0))
        assert result["status"] == "failed"
        assert request(owner, dict(kind="status", admission_loss=0))["completeness"] == "incomplete"
        with HistoryReader(tmp_path) as reader:
            assert len(list(reader.events(canonical=True))) == 1
    finally:
        owner.store.close()


def test_required_loss_marker_is_idempotent_and_precedes_paired_receipt(tmp_path):
    from test_historical_bundle_inventory import collect

    owner = StoreWorker(dict(directory=tmp_path, quota=1024 * 1024))
    try:
        request(owner, state(1))
        marker = dict(epoch=owner.store.epoch, serial=1, reason="source_admission_refused")
        blocked = tmp_path / "quota.tmp"
        blocked.write_bytes(bytes(800000))
        paired = dict(kind="event", record=dict(event="after-loss"), coverage_loss=marker)
        assert request(owner, paired)["status"] == "full"
        assert owner.store.db.execute("SELECT count(*) FROM events").fetchone() == (1,)
        blocked.unlink()
        collect(owner)
        success = request(owner, paired)
        assert success["status"] == "ok" and not success["coverage"]["healthy"]
        assert request(owner, paired)["status"] == "ok"
        with HistoryReader(tmp_path) as reader:
            rows = list(reader.events())
        assert [value["kind"] for _, value in rows] == ["observation", "coverage_loss", "event", "event"]
        assert rows[1][1]["marker"] == marker
        assert "first" not in rows[1][1] and "count" not in rows[1][1]
    finally:
        owner.store.close()


async def certified(recorder):
    loop = asyncio.get_running_loop()
    future = loop.create_future()
    assert type(recorder.history_barrier(future.set_result)) is Ok
    receipt = await asyncio.wait_for(future, 2)
    assert receipt["status"] == "ok"
    return Prefix.read(receipt["certificate"])


def test_shared_maintenance_refusal_preserves_complete_source_capture(tmp_path):
    async def run():
        recorder = Recorder(tmp_path)
        try:
            assert type(await recorder.astart()) is Ok
            assert type(recorder.offer_replay(state(1))) is Ok
            assert type(await recorder.flush()) is Ok
            prefix = await certified(recorder)
            assert type(recorder.offer_replay(state(2))) is Ok
            assert not recorder.coverage.accepts(prefix)
            assert recorder.submit(dict(kind='shared_revision', prefixes=(prefix.value(),))) == Error(Code.NOT_READY)
            assert recorder.admission_loss == recorder.dropped == 0
            assert type(await recorder.flush()) is Ok
            assert recorder.coverage.accepts(prefix)
            for number in range(256):
                assert type(recorder.submit(dict(kind='event', record=dict(number=number)))) is Ok
            for kind in SHARED_REQUESTS:
                assert recorder.submit(dict(kind=kind)) == Error(Code.FULL)
            assert recorder.admission_loss == recorder.dropped == 0
            assert type(await recorder.flush()) is Ok
        finally:
            result = await recorder.aclose()
            assert result.settled and result.complete and recorder.worker.task.done()
        with HistoryReader(recorder.path) as reader:
            assert reader.completeness == dict(state='complete', admission_loss=0, writer_loss=0)
    asyncio.run(run())


def test_actual_writer_pending_classification_and_clean_close(tmp_path):
    async def run():
        recorder = Recorder(tmp_path)
        try:
            assert type(await recorder.astart()) is Ok
            assert type(recorder.offer_replay(state(1))) is Ok
            assert type(await recorder.flush()) is Ok
            prefix = await certified(recorder)
            assert recorder.coverage.accepts(prefix)
            assert type(recorder.offer_replay(state(1))) is Ok
            assert not recorder.coverage.accepts(prefix)
            assert type(await recorder.flush()) is Ok
            assert recorder.coverage.accepts(prefix)
            assert type(recorder.offer_replay(state(2))) is Ok
            assert type(await recorder.flush()) is Ok
            assert recorder.coverage.accepts(prefix)
            changes = []
            recorder.coverage_changed = lambda: changes.append(recorder.coverage.revision)
            assert type(recorder.offer_replay(state(1, origin=True))) is Ok
            assert type(await recorder.flush()) is Ok
            assert changes and not recorder.coverage.accepts(prefix)
            latest = await certified(recorder)
            assert recorder.coverage.accepts(latest)
            with HistoryReader(recorder.path, prefix=latest.value()) as reader:
                assert len(list(reader.events())) == 2
        finally:
            result = await recorder.aclose()
            assert result.settled and result.complete and recorder.worker.task.done()
    asyncio.run(run())


@pytest.mark.parametrize("bound", ["entries", "bytes"])
@pytest.mark.parametrize("kind", ["observation", "gap"])
def test_actual_admission_refusal_retracts_before_optional_delivery_returns(tmp_path, bound, kind):
    async def run():
        recorder = Recorder(tmp_path)
        try:
            assert type(await recorder.astart()) is Ok
            prefix = await certified(recorder)
            revoked = []
            recorder.coverage_changed = lambda: revoked.append(not recorder.coverage.accepts(prefix))
            if bound == "entries":
                for number in range(256):
                    assert type(recorder.submit(dict(kind="event", record=dict(number=number)))) is Ok
            else:
                raw = bytes(65536 - 512)
                while type(recorder.submit(dict(kind="event", record=dict(payload=raw)))) is Ok:
                    pass
                assert recorder.worker.inventory["entries"] < 256
            value = state(1) if kind == "observation" else gap()
            if bound == "bytes":
                value = dict(value, bounded_test_padding=bytes(65000 - len(encode(value))))
            result = recorder.offer_replay(value)
            assert type(result) is Error and result.code is Code.FULL
            assert type(recorder.optional_result(result)) is Ok
            assert revoked == [True] and recorder.coverage.state == "quarantined"
            assert recorder.worker.inventory["entries"] <= 256
            assert recorder.worker.inventory["bytes"] <= 4 * 1024 * 1024
            assert type(await recorder.flush()) is Ok
            assert type(recorder.write("robot", "after-refusal")) is Ok
            assert type(await recorder.flush()) is Ok
            with HistoryReader(recorder.path) as reader:
                assert any(value["kind"] == "coverage_loss" for _, value in reader.events())
        finally:
            result = await recorder.aclose()
            assert result.settled and not result.complete and recorder.worker.task.done()
    asyncio.run(run())


def crash_parent_before_marker(directory, receipt):
    os.setsid()
    Path(receipt).with_name('parent.json').write_text(json.dumps(dict(pid=os.getpid())))
    async def run():
        recorder = Recorder(Path(directory))
        assert type(await recorder.astart()) is Ok
        assert type(recorder.offer_replay(state(1))) is Ok
        assert type(await recorder.flush()) is Ok
        prefix = await certified(recorder)
        for number in range(256):
            assert type(recorder.submit(dict(kind="event", record=dict(number=number)))) is Ok
        assert recorder.offer_replay(gap()).code is Code.FULL
        Path(receipt).write_text(json.dumps(dict(path=str(recorder.path), prefix=prefix.value(),
                                                writer=recorder.worker.process.pid)))
        os._exit(74)
    asyncio.run(run())


def test_parent_death_before_marker_preserves_unknown_open_epoch(tmp_path):
    receipt = tmp_path / "crash.json"
    process = multiprocessing.get_context("spawn").Process(
        target=crash_parent_before_marker, args=(str(tmp_path), str(receipt)))
    process.start()
    saved = None
    try:
        process.join(5)
        assert process.exitcode == 74
        saved = json.loads(receipt.read_text())
        prefix = dict(saved["prefix"], storage=tuple(saved["prefix"]["storage"]))
        with HistoryReader(saved["path"]) as reader:
            assert reader.completeness["state"] == "open"
            assert [value["kind"] for _, value in reader.events()] == ["observation"]
        owner = StoreWorker(dict(directory=saved["path"]))
        try:
            assert owner.store.source == prefix["source"]
            assert not owner.store.coverage()["healthy"]
            with pytest.raises(ValueError, match="prefix"):
                HistoryReader(saved["path"], prefix=prefix)
        finally:
            owner.store.close()
    finally:
        if process.is_alive():
            process.kill()
        process.join(1)
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        deadline = time.monotonic() + 2
        while True:
            try:
                os.killpg(process.pid, 0)
                group_present = True
            except ProcessLookupError:
                group_present = False
            writer_present = False
            if saved is not None:
                try:
                    os.kill(saved['writer'], 0)
                    writer_present = True
                except ProcessLookupError:
                    pass
            if not group_present and not writer_present or time.monotonic() >= deadline:
                break
            time.sleep(.01)
        (tmp_path / 'settlement.json').write_text(json.dumps(dict(parent=process.pid,
            parent_exit=process.exitcode, writer=None if saved is None else saved['writer'],
            group_present=group_present, writer_present=writer_present)))
        assert not group_present and not writer_present


@pytest.mark.parametrize('prior_failure', [False, True])
def test_writer_death_revokes_and_settles_pending_callback(tmp_path, prior_failure):
    async def run():
        recorder = Recorder(tmp_path, fault='disk_full' if prior_failure else None)
        saved = {}
        try:
            assert type(await recorder.astart()) is Ok
            prefix = await certified(recorder)
            if prior_failure:
                assert type(recorder.offer_replay(state(1))) is Ok
                assert await recorder.flush() == Error(Code.FAILED)
                assert recorder.last_error == 'failed'
            received = []
            admitted = recorder.offer_replay(state(2), received.append)
            assert type(admitted) is Ok
            recorder.worker.process.kill()
            await asyncio.wait_for(asyncio.shield(recorder.worker.task), 2)
            await asyncio.sleep(0)
            flushed = [await recorder.flush(timeout=.1) for _ in range(2)]
            with HistoryReader(recorder.path) as reader:
                durable = len(list(reader.events(canonical=True)))
            saved.update(ticket=admitted.value, callbacks=received, durable_observations=durable,
                         flush=[repr(value) for value in flushed], pending=len(recorder.pending),
                         unreceived=recorder._unreceived, last_error=recorder.last_error)
            assert not recorder.coverage.accepts(prefix)
            assert len(received) == 1 and received[0]["status"] == "failed"
            assert not recorder.pending
            assert durable == 0 and recorder._unreceived == 1
            assert flushed == [Error(Code.FAILED), Error(Code.FAILED)]
            assert recorder.last_error == ('failed' if prior_failure else 'writer_retired')
        finally:
            result = await recorder.aclose()
            pid = recorder.worker.process.pid
            try:
                os.kill(pid, 0)
                absent = False
            except ProcessLookupError:
                absent = True
            saved.update(writer=pid, writer_exit=recorder.worker.process.exitcode,
                         writer_absent=absent, task_done=recorder.worker.task.done(),
                         close_complete=result.complete, close_settled=result.settled)
            (tmp_path / 'writer-death-flush.json').write_text(json.dumps(saved, indent=2))
            assert result.settled and not result.complete
            assert absent and recorder.worker.task.done()
    asyncio.run(run())


def test_exhausted_mutation_and_request_id_never_certify(tmp_path):
    owner = StoreWorker(dict(directory=tmp_path / "direct"))
    try:
        request(owner, state(1))
        with mutating(owner.store), owner.store.db:
            owner.store.db.execute("UPDATE capture_epochs SET mutation=?", (MAX_COUNTER,))
        result = request(owner, state(1, origin=True))
        assert result["status"] == "full" and not result["coverage"]["healthy"]
        assert request(owner, dict(kind="history_barrier", cut=owner.last_ticket, revision=0))["status"] == "failed"
        with HistoryReader(owner.store.directory) as reader:
            assert next(reader.events())[1]["observation"]["pose"] is None
    finally:
        owner.store.close()
    async def run():
        recorder = Recorder(tmp_path / "parent")
        try:
            assert type(await recorder.astart()) is Ok
            recorder.count = MAX_COUNTER
            assert recorder.offer_replay(state(1)).code is Code.FULL
            assert recorder.count == MAX_COUNTER and recorder.coverage.state == "quarantined"
        finally:
            result = await recorder.aclose()
            assert result.settled and not result.complete
    asyncio.run(run())


def test_flush_timeout_publishes_absorbing_ambiguity(tmp_path):
    async def run():
        recorder = Recorder(tmp_path, fault='slow')
        try:
            assert type(await recorder.astart()) is Ok
            prefix = await certified(recorder)
            changes = []
            recorder.coverage_changed = lambda: changes.append(recorder.coverage.state)
            assert type(recorder.offer_replay(state(1))) is Ok
            result = await recorder.flush(timeout=.05)
            assert result == Error(Code.TIMEOUT)
            assert recorder.coverage.state == 'quarantined'
            assert changes == ['quarantined'] and not recorder.coverage.accepts(prefix)
        finally:
            started = time.monotonic()
            result = await recorder.aclose()
            assert result.settled and not result.complete
            assert time.monotonic() - started < 2.2
    asyncio.run(run())


def test_full_actual_queue_refuses_clean_seal_and_reopen_stays_unknown(tmp_path):
    async def run():
        recorder = Recorder(tmp_path)
        assert type(await recorder.astart()) is Ok
        source = recorder.coverage.head.source
        for number in range(256):
            assert type(recorder.submit(dict(kind='event', record=dict(number=number)))) is Ok
        assert recorder.worker.inventory['entries'] == 256
        started = time.monotonic()
        result = await recorder.aclose()
        assert result.settled and not result.complete and time.monotonic() - started < 2.2
        assert recorder.worker.task.done() and recorder.worker.process.exitcode is not None
        with HistoryReader(recorder.path) as reader:
            assert reader.completeness['state'] != 'complete'
        reopened = StoreWorker(dict(directory=recorder.path))
        try:
            assert reopened.store.source == source
            assert not reopened.store.coverage()['healthy']
        finally:
            reopened.store.close()
    asyncio.run(run())


@pytest.mark.parametrize('field,value', [('healthy', 2), ('state', 'invalid'),
    ('mutation', -1), ('through', 99)])
def test_malformed_persisted_epoch_never_opens_healthy(tmp_path, field, value):
    original = DurableStore(tmp_path)
    original.commit(state(1))
    original.commit(dict(kind='status', admission_loss=0, writer_loss=0))
    with mutating(original), original.db:
        original.db.execute(f'UPDATE capture_epochs SET {field}=?', (value,))
    original.close()
    try:
        reopened = DurableStore(tmp_path)
    except (ValueError, OverflowError):
        return
    try:
        assert not reopened.coverage()['healthy']
    finally:
        reopened.close()


def test_metadata_reopen_under_held_snapshot_refuses_before_quota(tmp_path):
    quota = 512 * 1024
    capture = tmp_path / 'capture'
    initial = DurableStore(capture, quota)
    initial.commit(state(1))
    reader = HistoryReader(capture)
    initial.close()
    samples, refused = [], False
    try:
        for _ in range(96):
            try:
                owner = DurableStore(capture, quota)
            except OverflowError:
                refused = True
            else:
                owner.close()
            samples.append(usage(capture))
            if refused:
                break
        assert refused and max(samples) <= quota
    finally:
        reader.close()
        (tmp_path / 'metadata-quota.json').write_text(json.dumps(dict(quota=quota,
            samples=samples, refused=refused, peak=max(samples, default=0))))
    resumed = DurableStore(capture, quota)
    try:
        assert not resumed.coverage()['healthy'] and usage(capture) <= quota
    finally:
        resumed.close()
