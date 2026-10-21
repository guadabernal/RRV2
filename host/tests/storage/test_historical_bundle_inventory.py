from contextlib import contextmanager
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import signal
import uuid

import pytest

from rrv2.storage import bundles, store
from rrv2.storage.bundles import BundleReader, BundleRef, file_name
from rrv2.storage.replay import ReplayJob
from rrv2.storage.store import HistoryReader, StoreWorker
from test_historical_bundles import request, staged
from test_replay_enrichment import state
from test_storage_coverage import barrier


def seed(owner, through=3):
    for number in range(1, through + 1):
        assert request(owner, state(number, origin=number == 1))["status"] == "ok"


def install(owner, root):
    job, prefix, pages, checkpoint = staged(owner)
    receipt = request(owner, dict(kind="history_install", job=job, root=root))
    assert receipt["status"] == "ok"
    return BundleRef.read(receipt["installed"]), prefix, pages, checkpoint


def begin_page(owner):
    prefix = barrier(owner)
    job = uuid.uuid4().hex
    assert request(owner, dict(kind="history_begin", job=job, prefix=prefix, robot=1))["status"] == "ok"
    replay = ReplayJob(owner.store.directory, 1, prefix=prefix)
    try:
        rows = replay.advance()
        assert rows
        return job, dict(version=1, rows=rows)
    finally:
        replay.close()


def collect(owner, calls=64):
    for _ in range(calls):
        receipt = request(owner, dict(kind="history_collect"))
        assert receipt["status"] == "ok"
        if not receipt["progress"]:
            return
    pytest.fail("collection did not settle within the finite fixture allowance")


def closure(reader):
    pairs = [("descriptor", reader.reference.digest), ("checkpoint", reader.value["checkpoint"])]
    pairs.extend(("page", digest) for digest in reader.value["pages"])
    return {file_name(kind, digest): (reader.history.directory / file_name(kind, digest)).read_bytes()
            for kind, digest in pairs}


def assert_bytes(directory, expected):
    assert all((directory / name).read_bytes() == raw for name, raw in expected.items())


def test_collect_has_one_aggregate_budget_for_locked_candidates_and_key_cleanup(tmp_path, monkeypatch):
    from test_historical_work_bounds import Work
    owner = StoreWorker(dict(directory=tmp_path))
    observer = None
    try:
        seed(owner, 1)
        reference, prefix, _, _ = install(owner, "held")
        with BundleReader(tmp_path, reference, prefix=prefix) as reader:
            retained = closure(reader)
            assert request(owner, dict(kind="history_release", root="held", digest=reference.digest))["status"] == "ok"
            for number in range(2, 34):
                assert request(owner, state(number))["status"] == "ok"
            job, _, _, _ = staged(owner)
            assert request(owner, dict(kind="history_cancel", job=job))["status"] == "ok"
            inspected = []
            original_lock = bundles.InventoryLock

            class CountedLock(original_lock):
                def __init__(self, directory, **kwargs):
                    if kwargs.get("exclusive") and kwargs.get("bundle") is not None:
                        inspected.append(kwargs["bundle"].hex())
                    super().__init__(directory, **kwargs)

            monkeypatch.setattr(bundles, "InventoryLock", CountedLock)
            observer = Work(monkeypatch)
            statements = []
            owner.store.db.set_trace_callback(statements.append)
            phases = []
            try:
                for _ in range(32):
                    phases.append(owner.bundles.collect_phase)
                    receipt = request(owner, dict(kind="history_collect"))
                    assert receipt["status"] == "ok"
                    assert_bytes(tmp_path, retained)
                    if not receipt["progress"]:
                        break
            finally:
                owner.store.db.set_trace_callback(None)
            removed = sum(sql.startswith("DELETE FROM historical_keys WHERE") for sql in statements)
            work = len(inspected) + removed
            (tmp_path / "aggregate-work.json").write_text(json.dumps(dict(
                candidate_inspections=inspected, removed_keys=removed, work=work, receipt=receipt,
                phases=phases), indent=2))
            assert not receipt["progress"] and inspected and removed
            assert phases[0] == "descriptors" and "cleanup" in phases and phases[-1] == "locks"
            assert owner.store.db.execute("SELECT 1 FROM historical_jobs WHERE id=?", (job,)).fetchone() is None
            assert {file_name(kind, digest) for digest, kind in owner.store.db.execute(
                "SELECT hash,kind FROM historical_files")} == set(retained)
            assert {path.name for path in tmp_path.glob("history-*.chunk*")} == set(retained)
            assert_bytes(tmp_path, retained)
            assert reader.checkpoint()
            assert all(item["total"] <= 32 for item in observer.requests)
    finally:
        if observer is not None:
            observer.save(tmp_path / "observed-work.json")
        owner.store.close()


def test_historical_admission_counts_actual_capture_directory_enumeration(tmp_path, monkeypatch):
    owner = StoreWorker(dict(directory=tmp_path))
    try:
        seed(owner, 40)
        reference, prefix, _, _ = install(owner, "retained")
        original_scandir = os.scandir
        visits = []

        @contextmanager
        def counted_scandir(directory):
            with original_scandir(directory) as entries:
                def counted():
                    for entry in entries:
                        if Path(directory) == tmp_path:
                            visits.append(entry.name)
                        yield entry
                yield counted()

        quota = owner.store.quota
        monkeypatch.setattr(os, "scandir", counted_scandir)
        receipt = request(owner, dict(kind="history_collect"))
        monkeypatch.setattr(os, "scandir", original_scandir)
        (tmp_path / "admission-enumeration.json").write_text(json.dumps(dict(
            visited=visits, count=len(visits), quota=quota, receipt=receipt), indent=2))
        assert receipt["status"] == "ok" and owner.store.quota == quota
        with BundleReader(tmp_path, reference, prefix=prefix) as reader:
            assert reader.checkpoint()
        assert len(visits) <= 32, f"one historical request enumerated {len(visits)} capture entries during admission"
    finally:
        owner.store.close()


def test_quota_refusal_preserves_raw_evidence_and_installed_closure(tmp_path):
    owner = StoreWorker(dict(directory=tmp_path, quota=1024 * 1024))
    try:
        seed(owner)
        reference, prefix, _, _ = install(owner, "retained")
        with BundleReader(tmp_path, reference, prefix=prefix) as reader:
            retained = closure(reader)
            (tmp_path / "quota.tmp").write_bytes(bytes(800000))
            job = uuid.uuid4().hex
            receipt = request(owner, dict(kind="history_begin", job=job, prefix=barrier(owner), robot=1))
            assert receipt["status"] == "full" and owner.store.quota == 1024 * 1024
            assert owner.store.db.execute("SELECT count(*) FROM historical_jobs WHERE id=?", (job,)).fetchone() == (0,)
            assert_bytes(tmp_path, retained)
            assert reader.checkpoint()
        with HistoryReader(tmp_path) as reader:
            assert len(tuple(reader.events(canonical=True))) == 3
    finally:
        owner.store.close()


def test_real_descriptor_locks_preserve_closures_while_unrelated_inventory_reuses(tmp_path):
    owner = StoreWorker(dict(directory=tmp_path))
    try:
        seed(owner, 1)
        held, prefix, _, _ = install(owner, "held")
        with BundleReader(tmp_path, held, prefix=prefix) as reader:
            retained = closure(reader)
            request(owner, dict(kind="history_release", root="held", digest=held.digest))
            request(owner, state(2))
            rooted, rooted_prefix, _, _ = install(owner, "selected")
            request(owner, state(3))
            retired, _, _, _ = install(owner, "unrelated")
            request(owner, dict(kind="history_release", root="unrelated", digest=retired.digest))
            collect(owner)
            assert owner.store.db.execute("SELECT state FROM historical_bundles WHERE digest=?", (retired.digest,)).fetchone() is None
            assert owner.store.db.execute("SELECT state FROM historical_bundles WHERE digest=?", (held.digest,)).fetchone() == ("installed",)
            with BundleReader(tmp_path, rooted, prefix=rooted_prefix) as selected:
                assert selected.checkpoint()
                for index in range(len(selected.value["pages"])):
                    assert selected.page(index)
            assert_bytes(tmp_path, retained)
            assert reader.checkpoint() and reader.page(0)
        collect(owner)
        assert owner.store.db.execute("SELECT 1 FROM historical_bundles WHERE digest=?", (held.digest,)).fetchone() is None
        assert not (tmp_path / bundles.lock_name(held.digest)).exists()
        request(owner, state(4))
        reused, latest, _, _ = install(owner, "reused")
        with BundleReader(tmp_path, reused, prefix=latest) as reader:
            assert reader.checkpoint() and reader.page(0)
    finally:
        owner.store.close()


def test_writing_retry_and_deleting_hash_never_adds_an_edge(tmp_path):
    owner = StoreWorker(dict(directory=tmp_path))
    try:
        seed(owner)
        job, page = begin_page(owner)
        original = owner.store.boundary

        def interrupt(name):
            if name == "history_registration":
                raise OSError("finite reserved-intent interruption")
            original(name)

        owner.store.boundary = interrupt
        value = dict(kind="history_page", job=job, slot=0, page=page)
        assert request(owner, value)["status"] == "failed"
        assert owner.store.db.execute("SELECT refs,state FROM historical_files").fetchall() == [(0, "writing")]
        assert not tuple(tmp_path.glob("history-page-*.chunk*"))
        owner.store.boundary = original
        first = request(owner, value)
        assert first["status"] == "ok" and request(owner, value)["status"] == "ok"
        digest = first["digest"]
        assert owner.store.db.execute("SELECT refs FROM historical_files WHERE hash=?", (digest,)).fetchone() == (1,)
        request(owner, dict(kind="history_cancel", job=job))

        def deleting(name):
            if name == "history_deleting":
                raise OSError("finite deleting-intent interruption")
            original(name)

        owner.store.boundary = deleting
        for _ in range(8):
            result = request(owner, dict(kind="history_collect"))
            if result["status"] == "failed":
                break
        assert result["status"] == "failed"
        assert owner.store.db.execute("SELECT refs,state FROM historical_files WHERE hash=?", (digest,)).fetchone() == (0, "deleting")
        owner.store.boundary = original
        next_job, same = begin_page(owner)
        assert same == page
        retry = dict(kind="history_page", job=next_job, slot=0, page=same)
        assert request(owner, retry)["status"] == "failed"
        assert owner.store.db.execute("SELECT count(*) FROM historical_pages WHERE owner=?", (next_job,)).fetchone() == (0,)
        assert owner.store.db.execute("SELECT refs,state FROM historical_files WHERE hash=?", (digest,)).fetchone() == (0, "deleting")
        collect(owner)
        assert request(owner, retry)["status"] == "ok"
        assert owner.store.db.execute("SELECT refs,state FROM historical_files WHERE hash=?", (digest,)).fetchone() == (1, "ready")
    finally:
        owner.store.close()


def test_retiring_descriptor_finishes_before_identical_closure_recreation(tmp_path):
    owner = StoreWorker(dict(directory=tmp_path))
    try:
        seed(owner)
        reference, prefix, _, _ = install(owner, "retiring")
        with BundleReader(tmp_path, reference, prefix=prefix) as reader:
            retained = closure(reader)
        request(owner, dict(kind="history_release", root="retiring", digest=reference.digest))
        assert request(owner, dict(kind="history_collect"))["progress"]
        assert owner.store.db.execute("SELECT state FROM historical_bundles WHERE digest=?", (reference.digest,)).fetchone() == ("retired",)
        job, _, _, _ = staged(owner)
        value = dict(kind="history_install", job=job, root="recreated")
        assert request(owner, value)["status"] == "failed"
        collect(owner)
        assert request(owner, value)["installed"] == reference.value()
        assert_bytes(tmp_path, retained)
        with BundleReader(tmp_path, reference, prefix=prefix) as reader:
            assert reader.checkpoint() and reader.page(0)
        assert owner.store.db.execute("SELECT min(refs) FROM historical_files").fetchone()[0] >= 1
    finally:
        owner.store.close()


def crash_at_boundary(directory, seam):
    os.setsid()
    directory = Path(directory)
    (directory / "parent.json").write_text(json.dumps(dict(pid=os.getpid())))
    owner = StoreWorker(dict(directory=directory))
    seed(owner)
    reference, prefix, _, _ = install(owner, "retained")
    with BundleReader(directory, reference, prefix=prefix) as reader:
        retained = {name: hashlib.sha256(raw).hexdigest() for name, raw in closure(reader).items()}
    assert request(owner, state(4))["status"] == "ok"
    job, page = begin_page(owner)
    operation = dict(kind="history_page", job=job, slot=0, page=page)
    if seam == "history_lock_registration" or seam.startswith("history_ret") or seam.startswith("history_edge") or seam in ("history_deleting", "history_unlinked", "history_inventory_removed"):
        request(owner, dict(kind="history_cancel", job=job))
        collect(owner)
        job, _, _, _ = staged(owner)
        operation = dict(kind="history_install", job=job, root="candidate")
        if seam != "history_lock_registration":
            receipt = request(owner, operation)
            assert receipt["status"] == "ok"
            reference = BundleRef.read(receipt["installed"])
            request(owner, dict(kind="history_release", root="candidate", digest=reference.digest))
            operation = dict(kind="history_collect")
    retained_row = owner.store.db.execute("SELECT digest,cut,robot FROM historical_bundles WHERE digest IN (SELECT digest FROM historical_roots WHERE token='retained')").fetchone()
    from rrv2.storage.codec import decode
    retained_ref = dict(digest=retained_row[0].hex(), source_cut=decode(retained_row[1]),
                        robot=int.from_bytes(retained_row[2], "big"))
    (directory / "crash-input.json").write_text(json.dumps(dict(seam=seam, retained=retained, reference=retained_ref)))
    if operation["kind"] != "history_collect":
        collect(owner)
    owner.store.fault = seam
    for _ in range(32):
        request(owner, operation)
    os._exit(75)


@pytest.mark.parametrize("seam", ["history_registration", "before_file", "file", "fsync", "rename",
    "history_lock_registration", "history_retired", "history_edges", "history_edges_committed",
    "history_deleting", "history_unlinked", "history_inventory_removed"])
def test_crash_intents_are_charged_and_reopen_cannot_grant_incomplete_authority(tmp_path, seam):
    process = multiprocessing.get_context("spawn").Process(target=crash_at_boundary, args=(str(tmp_path), seam))
    process.start()
    try:
        process.join(8)
        assert process.exitcode == 73, f"fault seam {seam} did not execute, exit={process.exitcode}"
        saved = json.loads((tmp_path / "crash-input.json").read_text())
        owner = StoreWorker(dict(directory=tmp_path))
        try:
            assert not owner.store.coverage()["healthy"]
            reference = dict(saved["reference"], digest=bytes.fromhex(saved["reference"]["digest"]))
            with pytest.raises(ValueError, match="sealed"):
                BundleReader(tmp_path, reference)
            inventory = owner.store.db.execute("SELECT hash,kind,bytes,refs,state FROM historical_files").fetchall()
            for digest, kind, size, refs, status in inventory:
                assert refs >= 0 and size > 0
            if seam in ("history_registration", "before_file", "file", "fsync", "rename"):
                assert any(status == "writing" and refs == 0 for _, _, _, refs, status in inventory)
            if seam in ("history_registration", "before_file"):
                assert any(not (tmp_path / file_name(kind, digest)).exists() for digest, kind, _, _, status in inventory if status == "writing")
            if seam == "history_lock_registration":
                reservations = owner.store.db.execute("SELECT digest FROM historical_locks").fetchall()
                assert sum(not (tmp_path / bundles.lock_name(row[0])).exists() for row in reservations) == 1
            for path in tmp_path.glob("history-*.chunk*"):
                name = path.name.removesuffix(".tmp")
                assert any(file_name(kind, digest) == name for digest, kind, _, _, _ in inventory)
            for path in tmp_path.glob("history-*.lock"):
                if path.name != "history-inventory.lock":
                    assert owner.store.db.execute("SELECT 1 FROM historical_locks WHERE digest=?",
                        (bytes.fromhex(path.name[8:-5]),)).fetchone() == (1,)
            collect(owner)
            for name, digest in saved["retained"].items():
                assert hashlib.sha256((tmp_path / name).read_bytes()).hexdigest() == digest
            assert owner.store.db.execute("SELECT min(refs) FROM historical_files").fetchone()[0] >= 1
            with HistoryReader(tmp_path) as reader:
                assert len(tuple(reader.events(canonical=True))) == 4
            (tmp_path / "reopened-inventory.json").write_text(json.dumps(dict(
                seam=seam, charged_before_cleanup=[dict(hash=row[0].hex(), kind=row[1], bytes=row[2], refs=row[3], state=row[4]) for row in inventory]), indent=2))
        finally:
            owner.store.close()
    finally:
        required_cleanup = process.is_alive()
        if required_cleanup:
            process.kill()
        process.join(1)
        try:
            os.killpg(process.pid, 0)
            group_present = True
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            group_present = False
        (tmp_path / "settlement.json").write_text(json.dumps(dict(children=[dict(
            pid=process.pid, exit=process.exitcode, present=process.is_alive())],
            required_cleanup=required_cleanup, group_present=group_present)))
        assert not required_cleanup and not group_present
