"""Collection protects readers and finishes every physical deletion within its budget."""
import pytest

from rrv2.storage.bundles import BundleReader, BundleWriter, file_name, lock_name
from rrv2.storage.store import StoreWorker
from test_historical_bundle_inventory import install, seed
from test_historical_bundles import request
from test_historical_work_bounds import Work
from held_bundle_reader import closure


def finish(owner, work):
    for _ in range(64):
        writer, account = owner.bundles, owner.store.footprint
        before = (writer.collect_phase, writer.collect_cursor, owner.store.db.total_changes, account.version)
        certified = account.version is not None
        receipt = request(owner, dict(kind="history_collect"))
        assert receipt["status"] == "ok"
        assert owner.last_budget.used >= work.requests[-1]["total"]
        if not receipt["progress"]:
            return
        if certified and account.version is not None:
            assert before != (writer.collect_phase, writer.collect_cursor, owner.store.db.total_changes, account.version)
    raise AssertionError("collection did not settle within the finite fixture allowance")


@pytest.mark.parametrize("held", [False, True])
def test_source_aware_collection_preserves_and_reclaims_complete_closure(tmp_path, monkeypatch, held):
    work = Work(monkeypatch, source_io=True)
    owner = StoreWorker(dict(directory=tmp_path / "capture"))
    reader = None
    try:
        seed(owner)
        reference, prefix, _, _ = install(owner, "retained")
        reader = BundleReader(owner.store.directory, reference, prefix=prefix)
        expected = closure(reader)
        names = [file_name("descriptor", reference.digest), file_name("checkpoint", reader.value["checkpoint"]),
                 *(file_name("page", digest) for digest in reader.value["pages"]), lock_name(reference.digest)]
        assert request(owner, dict(kind="history_release", root="retained", digest=reference.digest))["status"] == "ok"
        if held:
            finish(owner, work)
            assert closure(reader) == expected
            assert all((owner.store.directory / name).exists() for name in names)
        reader.close()
        finish(owner, work)
        assert all(not (owner.store.directory / name).exists() for name in names)
        for table in ("historical_files", "historical_bundles", "historical_jobs", "historical_locks", "quota_reservations"):
            assert owner.store.db.execute("SELECT count(*) FROM " + table).fetchone() == (0,)
    finally:
        if reader is not None:
            reader.close()
        work.save(tmp_path / "source-work.json")
        owner.store.close()


@pytest.mark.parametrize("interrupt", [False, True])
def test_orphan_lock_deletion_resumes_after_unlink(tmp_path, monkeypatch, interrupt):
    work = Work(monkeypatch, source_io=True)
    owner = StoreWorker(dict(directory=tmp_path / "capture"))
    try:
        seed(owner)
        reference, _, _, _ = install(owner, "retained")
        assert request(owner, dict(kind="history_release", root="retained", digest=reference.digest))["status"] == "ok"
        name = lock_name(reference.digest)
        for _ in range(64):
            if (owner.bundles.collect_phase == "locks"
                    and owner.store.db.execute("SELECT 1 FROM quota_reservations WHERE name=?", (name,)).fetchone()):
                break
            assert request(owner, dict(kind="history_collect"))["status"] == "ok"
        else:
            raise AssertionError("lock deletion reservation was not reached")
        with monkeypatch.context() as patch:
            if interrupt:
                original = BundleWriter._sync_directory
                def fail(writer):
                    original(writer)
                    raise OSError("interrupted after lock unlink")
                patch.setattr(BundleWriter, "_sync_directory", fail)
            receipt = request(owner, dict(kind="history_collect"))
        assert receipt["status"] == ("failed" if interrupt else "ok")
        assert not (owner.store.directory / name).exists()
        assert owner.store.db.execute("SELECT 1 FROM historical_locks WHERE digest=?", (reference.digest,)).fetchone() == (1,)
        assert owner.store.db.execute("SELECT 1 FROM quota_reservations WHERE name=?", (name,)).fetchone() == (1,)
        finish(owner, work)
        assert owner.store.db.execute("SELECT count(*) FROM historical_locks").fetchone() == (0,)
        assert owner.store.db.execute("SELECT count(*) FROM quota_reservations").fetchone() == (0,)
    finally:
        work.save(tmp_path / "source-work.json")
        owner.store.close()
