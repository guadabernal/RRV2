from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import stat
import uuid

import pytest

from rrv2.storage.bundles import BundleReader, BundleRef, SourceCut, file_name
from rrv2.storage.accounting import Budget
from rrv2.storage.ownership import mutating
from rrv2.storage.codec import encode
from rrv2.storage.coverage import Prefix
from rrv2.storage.replay import ReplayJob
from rrv2.storage.shared import SharedStore
from rrv2.storage.store import RESERVE, HistoryReader, StoreWorker, usage
from test_historical_bundle_inventory import begin_page, collect, install, seed
from test_historical_bundles import request, staged
from test_replay_enrichment import state
from test_storage_coverage import barrier


def begin(owner):
    return request(owner, dict(kind="history_begin", job=uuid.uuid4().hex, prefix=barrier(owner), robot=1))


def pending(owner):
    return owner.store.db.execute("SELECT hash,kind,bytes,state FROM historical_files WHERE state!='ready'").fetchall()


def reconcile_footprint(owner):
    account = owner.store.footprint
    for _ in range(64):
        assert request(owner, dict(kind="history_collect"))["status"] == "ok"
        if not account.migration and account.version == account.stamp():
            return
    pytest.fail("bounded footprint reconciliation did not finish")


@pytest.mark.parametrize("mode", ["retry", "raw_refusal"])
def test_partial_temporary_reservation_survives_reconciliation_and_retry(tmp_path, monkeypatch, mode):
    from test_historical_work_bounds import Work
    work = Work(monkeypatch, source_io=True)
    owner = StoreWorker(dict(directory=tmp_path, quota=1024 * 1024))
    try:
        seed(owner)
        job, page = begin_page(owner)
        original = Path.open

        class Partial:
            def __init__(self, stream):
                self.stream = stream
                self.calls = 0
            def __enter__(self):
                return self
            def __exit__(self, *args):
                self.stream.close()
            def write(self, value):
                self.calls += 1
                if self.calls > 1:
                    raise OSError("partial fixture write")
                return self.stream.write(value[:17])
            def flush(self):
                self.stream.flush()
            def fileno(self):
                return self.stream.fileno()

        def opened(path, mode="r", *args, **kwargs):
            stream = original(path, mode, *args, **kwargs)
            return Partial(stream) if path.name.startswith("history-page-") and path.suffix == ".tmp" and mode == "wb" else stream

        monkeypatch.setattr(Path, "open", opened)
        value = dict(kind="history_page", job=job, slot=0, page=page)
        assert request(owner, value)["status"] == "failed"
        monkeypatch.setattr(Path, "open", original)
        digest, kind, size, status = pending(owner)[0]
        temporary = tmp_path / (file_name(kind, digest) + ".tmp")
        assert status == "writing" and temporary.stat().st_size == 17 < size
        owner.store._checkpoint()
        charged = owner.store.measure()
        assert charged == usage(tmp_path) + size - 17
        filler = tmp_path / "between-requests.bin"
        candidate = state(4)
        requested = len(encode(dict(candidate, ticket=owner.last_ticket + 1)))
        headroom = requested + (size - 17) // 2 if mode == "raw_refusal" else 1
        filler.write_bytes(bytes(owner.store.quota - usage(tmp_path) - RESERVE - headroom))
        with pytest.raises(OverflowError, match="reconciliation"):
            owner.store.measure()
        reconcile_footprint(owner)
        physical, charged = usage(tmp_path), owner.store.measure()
        assert charged == physical + size - 17
        assert usage(tmp_path) + RESERVE < owner.store.quota
        if mode == "raw_refusal":
            assert physical + requested + RESERVE <= owner.store.quota < charged + requested + RESERVE
            (tmp_path.parent / (tmp_path.name + "-headroom.json")).write_text(json.dumps(dict(
                physical=physical, charged=charged, requested=requested, reserve=RESERVE, quota=owner.store.quota,
                intent_bytes=size, actual_temporary=17), indent=2))
            refused = request(owner, candidate)
            assert refused["status"] == "full" and not refused["coverage"]["healthy"]
            assert owner.incomplete
            assert owner.store.db.execute("SELECT count(*) FROM events WHERE kind='observation'").fetchone() == (3,)
            assert pending(owner) == [(digest, kind, size, "writing")]
            assert temporary.stat().st_size == 17
            assert owner.store.measure() == usage(tmp_path) + size - 17
            filler.unlink()
            assert request(owner, dict(kind="history_cancel", job=job))["status"] == "ok"
            collect(owner)
            assert pending(owner) == [] and not temporary.exists()
            return
        assert charged + RESERVE > owner.store.quota
        assert begin(owner)["status"] == "full"
        assert pending(owner)[0][2:] == (size, "writing")
        filler.unlink()
        reconcile_footprint(owner)
        assert request(owner, candidate)["status"] == "ok"
        result = request(owner, value)
        assert result["status"] == "ok" and result["digest"] == digest
        assert request(owner, value)["digest"] == digest
        assert owner.store.db.execute("SELECT refs,state FROM historical_files WHERE hash=?", (digest,)).fetchone() == (1, "ready")
        assert not temporary.exists()
        assert owner.store.measure() == usage(tmp_path)
    finally:
        work.save(tmp_path.parent / (tmp_path.name + "-work.json"))
        owner.store.close()


def test_existing_final_retry_repeats_directory_sync_before_ready(tmp_path, monkeypatch):
    owner = StoreWorker(dict(directory=tmp_path))
    try:
        seed(owner)
        job, page = begin_page(owner)
        original = os.fsync
        calls = []
        failed = False

        def sync(fd):
            nonlocal failed
            directory = stat.S_ISDIR(os.fstat(fd).st_mode)
            if directory and not failed:
                failed = True
                calls.append("failed_directory_sync")
                raise OSError("rename completed, directory sync did not")
            if directory:
                calls.append("directory_sync")
            return original(fd)

        monkeypatch.setattr(os, "fsync", sync)
        value = dict(kind="history_page", job=job, slot=0, page=page)
        assert request(owner, value)["status"] == "failed"
        digest, kind, size, status = pending(owner)[0]
        assert status == "writing" and (tmp_path / file_name(kind, digest)).stat().st_size == size
        owner.store.db.set_trace_callback(lambda sql: calls.append("ready") if sql.startswith("UPDATE historical_files SET state='ready'") else None)
        try:
            assert request(owner, value)["status"] == "ok"
        finally:
            owner.store.db.set_trace_callback(None)
        assert calls.index("failed_directory_sync") < calls.index("directory_sync") < calls.index("ready")
        assert owner.store.measure() == usage(tmp_path)
    finally:
        owner.store.close()


@pytest.mark.parametrize("fault", ["directory_sync", "inventory_delete"])
def test_unlinked_file_keeps_charge_until_sync_and_inventory_removal(tmp_path, monkeypatch, fault):
    owner = StoreWorker(dict(directory=tmp_path))
    try:
        seed(owner)
        job, page = begin_page(owner)
        assert request(owner, dict(kind="history_page", job=job, slot=0, page=page))["status"] == "ok"
        assert request(owner, dict(kind="history_cancel", job=job))["status"] == "ok"
        original, armed = owner.store.boundary, False

        def boundary(name):
            nonlocal armed
            if name == "history_deleting":
                armed = True
            original(name)

        owner.store.boundary = boundary
        sync = owner.bundles._sync_directory
        if fault == "directory_sync":
            def interrupted():
                if armed:
                    raise OSError("unlink completed, directory sync did not")
                sync()
            monkeypatch.setattr(owner.bundles, "_sync_directory", interrupted)
        else:
            owner.store.db.set_authorizer(lambda action, table, *args:
                sqlite3.SQLITE_DENY if armed and action == sqlite3.SQLITE_DELETE and table == "historical_files" else sqlite3.SQLITE_OK)
        for _ in range(12):
            receipt = request(owner, dict(kind="history_collect"))
            if receipt["status"] == "failed":
                break
        assert receipt["status"] == "failed" and armed
        digest, kind, size, status = pending(owner)[0]
        assert status == "deleting" and not (tmp_path / file_name(kind, digest)).exists()
        assert owner.store.measure() == usage(tmp_path) + size
        owner.store.db.set_authorizer(None)
        monkeypatch.setattr(owner.bundles, "_sync_directory", sync)
        collect(owner)
        assert pending(owner) == []
        assert owner.store.measure() == usage(tmp_path)
    finally:
        owner.store.close()


def test_foreign_entries_restart_bounded_reconciliation(tmp_path, monkeypatch):
    owner = StoreWorker(dict(directory=tmp_path))
    try:
        seed(owner, 40)
        reference, prefix, _, _ = install(owner, "retained")
        original = os.scandir
        visits = []

        class Entries:
            def __init__(self, directory):
                self.inner = original(directory)
                visits.append("open")
            def __iter__(self):
                return self
            def __next__(self):
                item = next(self.inner)
                visits.append(item.name)
                return item
            def close(self):
                self.inner.close()
            def __enter__(self):
                return self
            def __exit__(self, *args):
                self.close()

        extra = tmp_path / "foreign.bin"
        extra.write_bytes(b"a" * 4096)
        assert begin(owner)["status"] == "full"
        monkeypatch.setattr(os, "scandir", Entries)
        visits.clear()
        assert request(owner, dict(kind="history_collect"))["progress"]
        assert 0 < len(visits) <= 32
        replacement = tmp_path / "replacement.bin"
        replacement.write_bytes(b"b" * 8192)
        replacement.replace(extra)
        assert begin(owner)["status"] == "full"
        for _ in range(3):
            visits.clear()
            assert request(owner, dict(kind="history_collect"))["status"] == "ok"
            assert len(visits) <= 32
            assert begin(owner)["status"] == "full"
        monkeypatch.setattr(os, "scandir", original)
        collect(owner)
        assert request(owner, state(41))["status"] == "ok"
        assert begin(owner)["status"] == "ok"
        assert owner.store.measure() == usage(tmp_path)
        with BundleReader(tmp_path, reference, prefix=prefix) as reader:
            assert reader.checkpoint() and reader.page(0)
    finally:
        owner.store.close()


def test_unknown_historical_filename_never_becomes_admitted_inventory(tmp_path):
    owner = StoreWorker(dict(directory=tmp_path))
    try:
        seed(owner)
        (tmp_path / ("history-page-" + "f" * 64 + ".chunk")).write_bytes(b"unowned")
        assert begin(owner)["status"] == "full"
        for _ in range(8):
            assert request(owner, dict(kind="history_collect"))["status"] == "ok"
        assert begin(owner)["status"] == "full"
        refused = request(owner, state(1, origin=True))
        assert refused["status"] == "full" and not refused["coverage"]["healthy"]
        assert owner.incomplete
        blocked = request(owner, dict(kind="history_barrier", cut=owner.last_ticket, revision=0))
        assert blocked["status"] == "failed" and not blocked["coverage"]["healthy"]
        with pytest.raises(OverflowError, match="reconciliation"):
            owner.store.measure()
        assert owner.store.db.execute("SELECT count(*) FROM events WHERE kind='observation'").fetchone() == (3,)
    finally:
        owner.store.close()


@pytest.mark.parametrize("excess", [-RESERVE // 2, 65536])
def test_open_writer_reclaims_under_pressure_but_cold_start_refuses_without_headroom(tmp_path, excess):
    owner = StoreWorker(dict(directory=tmp_path, quota=1024 * 1024))
    reopened = None
    try:
        seed(owner)
        reference, _, _, _ = install(owner, "release")
        pressure = tmp_path / "pressure.bin"
        pressure.write_bytes(bytes(owner.store.quota - usage(tmp_path) + excess))
        assert usage(tmp_path) + RESERVE > owner.store.quota
        assert begin(owner)["status"] == "full"
        assert request(owner, dict(kind="history_release", root="release", digest=reference.digest))["status"] == "ok"
        collect(owner)
        assert owner.store.db.execute("SELECT count(*) FROM historical_files").fetchone() == (0,)
        assert begin(owner)["status"] == "full"
        with HistoryReader(tmp_path) as reader:
            assert len(tuple(reader.events(canonical=True))) == 3
        owner.store.close()
        owner = None
        with pytest.raises(OverflowError, match="metadata quota"):
            StoreWorker(dict(directory=tmp_path, quota=1024 * 1024))
        pressure.unlink()
        reopened = StoreWorker(dict(directory=tmp_path, quota=1024 * 1024))
        assert not reopened.store.coverage()["healthy"]
        assert request(reopened, dict(kind="history_collect"))["status"] == "ok"
    finally:
        if owner is not None:
            owner.store.close()
        if reopened is not None:
            reopened.store.close()


def test_prepared_descriptor_and_key_indexes_have_no_reader_authority(tmp_path):
    owner = StoreWorker(dict(directory=tmp_path))
    try:
        seed(owner)
        job, prefix, _, _ = staged(owner)
        digest = owner.store.db.execute("SELECT digest FROM historical_descriptors WHERE owner=?", (job,)).fetchone()[0]
        reference = BundleRef(digest, 1, SourceCut.from_prefix(Prefix.read(prefix)))
        with pytest.raises((ValueError, FileNotFoundError)):
            BundleReader(tmp_path, reference, prefix=prefix)
        assert owner.store.db.execute("SELECT count(*) FROM historical_keys WHERE owner=?", (job,)).fetchone() == (3,)
        assert request(owner, dict(kind="history_cancel", job=job))["status"] == "ok"
        collect(owner)
        assert owner.store.db.execute("SELECT count(*) FROM historical_descriptors").fetchone() == (0,)
        assert owner.store.db.execute("SELECT count(*) FROM historical_files").fetchone() == (0,)
    finally:
        owner.store.close()


def test_full_page_key_verification_is_bounded_and_resumes_before_install(tmp_path):
    owner = StoreWorker(dict(directory=tmp_path))
    try:
        seed(owner, 32)
        prefix, job = barrier(owner), uuid.uuid4().hex
        assert request(owner, dict(kind="history_begin", job=job, prefix=prefix, robot=1))["status"] == "ok"
        replay = ReplayJob(tmp_path, 1, prefix=prefix)
        rows = []
        try:
            while not replay.done:
                rows.extend(replay.advance())
            saved = replay.reconstruction.checkpoint()
        finally:
            replay.close()
        assert len(rows) == 32
        assert request(owner, dict(kind="history_page", job=job, slot=0, page=dict(version=1, rows=tuple(rows))))["status"] == "ok"
        checkpoint = dict(version=1, cut=SourceCut.from_prefix(Prefix.read(prefix)).value(), robot=1,
                          state=saved.state, checksum=saved.checksum)
        assert request(owner, dict(kind="history_checkpoint", job=job, checkpoint=checkpoint))["status"] == "ok"
        first = request(owner, dict(kind="history_verify", job=job))
        assert first["status"] == "ok" and not first["verified"]
        count = owner.store.db.execute("SELECT count(*) FROM historical_keys WHERE owner=?", (job,)).fetchone()[0]
        assert 0 < count < 32
        assert request(owner, dict(kind="history_install", job=job, root="premature"))["status"] == "failed"
        for _ in range(40):
            verified = request(owner, dict(kind="history_verify", job=job))
            assert verified["status"] == "ok"
            if verified["verified"]:
                break
        assert verified["verified"]
        result = request(owner, dict(kind="history_install", job=job, root="complete"))
        assert result["status"] == "ok"
        with BundleReader(tmp_path, result["installed"], prefix=prefix) as reader:
            assert len(reader.page(0)) == 32 and reader.checkpoint()
    finally:
        owner.store.close()


def test_shared_fixed_scratch_is_charged_once_and_repeated_grants_do_not_shrink(tmp_path):
    store = SharedStore(tmp_path, 1024 * 1024)

    def reconcile():
        with pytest.raises(OverflowError, match="reconciliation"):
            store.measure()
        try:
            with mutating(store):
                for _ in range(64):
                    store.budget = Budget()
                    progress = store.footprint.refresh()
                    store.budget.receipt()
                    assert store.budget.used <= 32
                    if not progress:
                        return
                pytest.fail("scratch reconciliation did not finish")
        finally:
            store.budget = None

    try:
        first = store.reserve_scratch(1024 * 1024)["scratch_bytes"]
        assert store.reserve_scratch(1024 * 1024)["scratch_bytes"] == first
        scratch = tmp_path / ".shared-build.sqlite"
        scratch.write_bytes(bytes(8192))
        reconcile()
        assert store.measure() == usage(tmp_path) + first - 8192
        scratch.unlink()
        reconcile()
        assert store.measure() == usage(tmp_path) + first
        scratch.write_bytes(bytes(first + 4096))
        reconcile()
        assert store.measure() == usage(tmp_path)
        scratch.unlink()
        reconcile()
        assert store.reserve_scratch(1024 * 1024)["scratch_bytes"] == first
    finally:
        store.close()
