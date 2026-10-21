"""Keep physical preparation separate from authoritative writer indexes."""
import hashlib

import pytest

from rrv2.storage.codec import encode
from rrv2.storage.shared import SharedStore
from rrv2.storage.store import StoreWorker
from test_historical_bundle_inventory import seed
from test_historical_bundles import request, staged
from test_historical_work_bounds import Work
from test_shared_commit import members


def opened(owner, directory):
    for _ in range(64):
        receipt = request(owner, dict(kind="shared_reconcile", directory=str(directory)))
        assert receipt["status"] == "ok"
        if owner.shared.initialized:
            return
    raise AssertionError("shared opening did not finish")


def test_history_pages_checkpoint_and_verification_count_source_io(tmp_path, monkeypatch):
    work = Work(monkeypatch, source_io=True)
    owner = StoreWorker(dict(directory=tmp_path / "capture"))
    try:
        seed(owner)
        job, prefix, pages, checkpoint = staged(owner)
        assert pages and checkpoint and prefix
        assert owner.store.db.execute("SELECT state FROM historical_jobs WHERE id=?", (job,)).fetchone() == ("verified",)
        assert any(event == "source descriptor close" for item in work.requests for event, _ in item["events"])
    finally:
        work.save(tmp_path / "source-work.json")
        owner.store.close()


def test_shared_open_and_membership_preparation_count_source_io(tmp_path, monkeypatch):
    work = Work(monkeypatch, source_io=True)
    owner = StoreWorker(dict(directory=tmp_path / "capture"))
    directory = tmp_path / "workspace"
    try:
        opened(owner, directory)
        assert request(owner, dict(kind="shared_budget", directory=str(directory), scratch_bytes=1024 * 1024))["status"] == "ok"
        scratch = directory / ".shared-build.sqlite"
        scratch.write_bytes(bytes(4096))
        for _ in range(64):
            receipt = request(owner, dict(kind="shared_reconcile", directory=str(directory)))
            assert receipt["status"] == "ok"
            if not receipt["progress"]:
                break
        else:
            raise AssertionError("scratch reconciliation did not finish")
        page = dict(kind="shared_membership", directory=str(directory), members=members())
        progress = []
        for _ in range(4):
            receipt = request(owner, page)
            assert receipt["status"] == "ok"
            if not receipt.get("progress"):
                break
            progress.append(receipt)
            assert "digest" not in receipt
            assert owner.shared.db.execute("SELECT count(*) FROM shared_membership").fetchone() == (0,)
        else:
            raise AssertionError("membership preparation did not finish")
        assert progress
        assert receipt["digest"] == hashlib.sha256(encode(members())).digest()
        assert owner.shared.db.execute("SELECT count(*) FROM shared_membership").fetchone() == (1,)
    finally:
        work.save(tmp_path / "source-work.json")
        if owner.shared is not None:
            owner.shared.close()
        owner.store.close()


@pytest.mark.parametrize("phase", ["schema", "identity", "epoch", "accounting"])
def test_open_failure_has_one_connection_close_owner(tmp_path, monkeypatch, phase):
    work = Work(monkeypatch, source_io=True)
    owner = StoreWorker(dict(directory=tmp_path / "capture"))
    directory = tmp_path / "workspace"
    try:
        for _ in range(64):
            if (owner.shared is not None and owner.shared.open_phase == phase
                    and owner.shared.footprint.version == owner.shared.footprint.stamp()):
                break
            receipt = request(owner, dict(kind="shared_reconcile", directory=str(directory)))
            assert receipt["status"] == "ok"
        else:
            raise AssertionError("opening phase was not reached")
        target = {"schema": "_initialize", "identity": "_initialize_identity", "epoch": "_open_epoch"}.get(phase)
        if target:
            original = getattr(SharedStore, target)
            def fail(self, *args, **kwargs):
                original(self, *args, **kwargs)
                raise OSError("injected opening failure")
            monkeypatch.setattr(SharedStore, target, fail)
        else:
            from rrv2.storage.accounting import Footprint
            original = Footprint.__init__
            def fail(self, *args, **kwargs):
                original(self, *args, **kwargs)
                raise OSError("injected accounting failure")
            monkeypatch.setattr(Footprint, "__init__", fail)
        receipt = request(owner, dict(kind="shared_reconcile", directory=str(directory)))
        assert receipt["status"] == "failed"
        assert owner.shared.db is None
        assert sum(count for event, count in work.requests[-1]["events"] if event == "SQLite connection close") == 1
    finally:
        work.save(tmp_path / "source-work.json")
        if owner.shared is not None:
            owner.shared.close()
        owner.store.close()


def test_history_install_and_two_successors_count_source_io(tmp_path, monkeypatch):
    from test_historical_bundle_inventory import install
    from test_replay_enrichment import state
    work = Work(monkeypatch, source_io=True)
    owner = StoreWorker(dict(directory=tmp_path / "capture"))
    references = []
    try:
        seed(owner)
        for number in (3, 4, 5):
            if number > 3:
                assert request(owner, state(number))["status"] == "ok"
            reference, prefix, _, _ = install(owner, "selection")
            references.append(reference)
            assert owner.store.db.execute("SELECT digest FROM historical_roots WHERE token='selection'").fetchone() == (reference.digest,)
        assert len({reference.digest for reference in references}) == 3
        assert owner.store.db.execute("SELECT digest FROM historical_roots WHERE token='selection/previous'").fetchone() == (references[-2].digest,)
    finally:
        work.save(tmp_path / "source-work.json")
        owner.store.close()
