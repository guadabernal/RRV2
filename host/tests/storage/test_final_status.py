import asyncio
import sqlite3

import pytest

from rrv2.protocol.types import Error, Ok
from rrv2.storage.coverage import Prefix
from rrv2.storage.ownership import mutating
from rrv2.storage.recorder import Recorder
from rrv2.storage.source_authority import SourceFact
from rrv2.storage.store import HistoryReader, StoreWorker
from test_source_authority import authority, drain, prove
from test_storage_coverage import request


def terminal(owner, admission_loss=0):
    marker = dict(epoch=owner.store.epoch, serial=1, reason="source_write_failed")
    return request(owner, dict(kind="status", admission_loss=admission_loss, coverage_loss=marker))


@pytest.mark.parametrize("failure", ["raised", "refused"])
def test_first_terminal_marker_failure_persists_incomplete(tmp_path, monkeypatch, failure):
    owner = StoreWorker(dict(directory=tmp_path, fault="disk_full" if failure == "raised" else None))
    commit = owner.store.commit
    if failure == "refused":
        def refuse_marker(value):
            return dict(status="full", ordinal=0, inserted=False) if value["kind"] == "coverage_loss" else commit(value)
        monkeypatch.setattr(owner.store, "commit", refuse_marker)
    try:
        result = terminal(owner, admission_loss=3)
        assert result["status"] == "ok" and result["completeness"] == "incomplete"
        assert not result["inserted"] and not result["coverage"]["healthy"]
        assert request(owner, dict(kind="status", admission_loss=0))["completeness"] == "incomplete"
        with HistoryReader(tmp_path) as reader:
            assert reader.completeness == dict(state="incomplete", admission_loss=3, writer_loss=1)
            assert list(reader.events()) == []
        assert owner.store.db.execute("SELECT state,healthy FROM capture_epochs WHERE epoch=?",
                                      (owner.store.epoch,)).fetchone() == ("open", 0)
    finally:
        owner.store.close()


def test_terminal_preserves_known_failures_without_claiming_marker(tmp_path):
    owner = StoreWorker(dict(directory=tmp_path, fault="disk_full"))
    try:
        for number in range(2):
            assert request(owner, dict(kind="event", record=dict(number=number)))["status"] == "failed"
        result = terminal(owner)
        assert result["status"] == "ok" and result["completeness"] == "incomplete"
        assert not result["inserted"] and not result["coverage"]["healthy"]
        with HistoryReader(tmp_path) as reader:
            assert reader.completeness == dict(state="incomplete", admission_loss=0, writer_loss=2)
            assert list(reader.events()) == []
        prefix = Prefix.read(result["coverage"]["prefix"])
        fact = SourceFact("source", str(tmp_path), owner.store.source, owner.store.storage,
                          owner.store.database, prefix.epoch, prefix.mutation, prefix.through)
    finally:
        owner.store.close()
    proof = authority((fact,))
    try:
        assert prove(proof)[-1] == "refused_draining"
    finally:
        drain(proof)
    reopened = StoreWorker(dict(directory=tmp_path))
    try:
        assert not reopened.store.coverage()["healthy"]
        assert request(reopened, dict(kind="history_barrier", cut=0, revision=0))["status"] == "failed"
        assert request(reopened, dict(kind="status", admission_loss=0))["completeness"] == "incomplete"
        with HistoryReader(tmp_path) as reader:
            assert reader.completeness == dict(state="incomplete", admission_loss=0, writer_loss=2)
    finally:
        reopened.store.close()


@pytest.mark.parametrize("table", ["capture_status", "capture_epochs"])
def test_terminal_metadata_failure_rolls_back_without_seal(tmp_path, table):
    owner = StoreWorker(dict(directory=tmp_path, fault="disk_full"))
    try:
        assert request(owner, dict(kind="event", record=dict(event="lost")))["status"] == "failed"
        with mutating(owner.store), owner.store.db:
            owner.store.db.execute(f"CREATE TRIGGER refuse_final BEFORE UPDATE ON {table} "
                                   "BEGIN SELECT RAISE(ABORT, 'metadata unavailable'); END")
        result = terminal(owner)
        assert result["status"] == "failed" and "completeness" not in result
        assert not result["inserted"] and not result["coverage"]["healthy"]
        with HistoryReader(tmp_path) as reader:
            assert reader.completeness == dict(state="open", admission_loss=0, writer_loss=0)
            assert list(reader.events()) == []
        assert owner.store.db.execute("SELECT state FROM capture_epochs WHERE epoch=?",
                                      (owner.store.epoch,)).fetchone() == ("open",)
    finally:
        owner.store.close()


@pytest.mark.parametrize("fault,metadata_failure", [(None, False), ("disk_full", False), ("disk_full", True)])
def test_actual_recorder_final_status_and_reopen(tmp_path, fault, metadata_failure):
    async def run():
        recorder = Recorder(tmp_path, fault=fault)
        try:
            assert type(await recorder.astart()) is Ok
            assert type(recorder.write("robot", "event")) is Ok
            assert type(await recorder.flush()) is (Ok if fault is None else Error)
            if metadata_failure:
                db = sqlite3.connect(recorder.path / "capture.sqlite")
                try:
                    with db:
                        db.execute("CREATE TRIGGER refuse_final BEFORE UPDATE ON capture_epochs "
                                   "BEGIN SELECT RAISE(ABORT, 'metadata unavailable'); END")
                finally:
                    db.close()
        finally:
            closed = await recorder.aclose()
        assert closed.settled and closed.complete is (fault is None)
        assert recorder.worker.task.done() and recorder.worker.process.exitcode == 0
        assert recorder.durable_count == (1 if fault is None else 0)
        with HistoryReader(recorder.path) as reader:
            assert reader.completeness == dict(state="open" if metadata_failure else
                                              "complete" if fault is None else "incomplete",
                                              admission_loss=0, writer_loss=int(fault is not None and not metadata_failure))
            assert reader.db.execute("SELECT state,healthy FROM capture_epochs").fetchone() == (
                ("open", 1) if metadata_failure else ("sealed", 1) if fault is None else ("open", 0))
        if metadata_failure:
            db = sqlite3.connect(recorder.path / "capture.sqlite")
            try:
                with db:
                    db.execute("DROP TRIGGER refuse_final")
            finally:
                db.close()
        reopened = StoreWorker(dict(directory=recorder.path))
        try:
            assert reopened.store.coverage()["healthy"] is (fault is None)
            result = request(reopened, dict(kind="history_barrier", cut=0, revision=0))
            assert result["status"] == ("ok" if fault is None else "failed")
        finally:
            reopened.store.close()
    asyncio.run(run())
