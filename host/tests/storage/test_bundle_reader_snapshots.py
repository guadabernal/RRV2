"""Short SQLite snapshots retain the independently held physical closure."""
import shutil

import pytest

from rrv2.mapping.values import Observation
from rrv2.storage.bundles import BundleReader, file_name
from rrv2.storage.store import HistoryReader, StoreWorker
from rrv2.storage.ownership import mutating
from test_historical_bundles import request
from test_historical_bundle_inventory import collect, install, seed
from held_bundle_reader import HeldReader, closure
from test_replay_enrichment import state


@pytest.fixture
def installed(tmp_path):
    owner = StoreWorker(dict(directory=tmp_path / "capture"))
    seed(owner)
    reference, prefix, _, _ = install(owner, "retained")
    try:
        yield owner, reference, prefix
    finally:
        owner.store.close()


def truncate(owner):
    with mutating(owner.store):
        db = owner.store.db
        timeout = db.execute("PRAGMA busy_timeout").fetchone()[0]
        db.execute("PRAGMA busy_timeout=0")
        try:
            return db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        finally:
            db.execute(f"PRAGMA busy_timeout={timeout}")


def test_continuously_held_child_reclaims_wal_and_protects_closure(installed, tmp_path):
    owner, reference, prefix = installed
    directory = owner.store.directory
    held = HeldReader(directory, reference, prefix, tmp_path / "held")
    try:
        assert request(owner, dict(kind="history_release", root="retained", digest=reference.digest))["status"] == "ok"
        for number in range(4, 8):
            assert request(owner, state(number))["status"] == "ok"
            collect(owner)
            held.verify()
            assert truncate(owner) == (0, 0, 0)
            assert (directory / "capture.sqlite-wal").stat().st_size == 0
            assert (directory / file_name("descriptor", reference.digest)).exists()
        with HistoryReader(directory) as ordinary:
            watermark = ordinary.watermark
            assert request(owner, state(8))["status"] == "ok"
            blocked = truncate(owner)
            assert blocked[0] == 1 and blocked[1] > 0
            assert ordinary.watermark == watermark
            assert ordinary.db.execute("SELECT max(ordinal) FROM events").fetchone() == (watermark,)
        assert truncate(owner) == (0, 0, 0)
        held.verify()
    finally:
        held.close()
    collect(owner)
    assert not (directory / file_name("descriptor", reference.digest)).exists()


def test_later_raw_and_derived_append_duplicate_install_and_key_lookup(installed):
    owner, reference, prefix = installed
    with BundleReader(owner.store.directory, reference, prefix=prefix) as reader:
        expected = closure(reader)
        assert not reader.history.db.in_transaction
        duplicate, _, _, _ = install(owner, "duplicate")
        assert duplicate == reference
        assert request(owner, state(4))["status"] == "ok"
        assert closure(reader) == expected
        row = reader.page(0)[0]
        key = Observation.read(row["observation"]).id.key
        assert row in reader.page_for_key(key)
        assert reader.page_for_key(b"absent") == ()
        with pytest.raises(ValueError, match="page index"):
            reader.page(-1)
        assert not reader.history.db.in_transaction
        assert truncate(owner) == (0, 0, 0)


@pytest.mark.parametrize("change", ["mutation", "through", "epoch", "source", "health"])
def test_fresh_active_snapshot_rejects_changed_source(installed, change):
    owner, reference, prefix = installed
    with BundleReader(owner.store.directory, reference, prefix=prefix) as reader:
        db = owner.store.db
        with mutating(owner.store), db:
            if change == "source":
                db.execute("UPDATE capture_identity SET source=?", ("f" * 32,))
            elif change == "epoch":
                db.execute("INSERT INTO capture_epochs SELECT ?,predecessor,previous_state,state,"
                    "healthy,mutation,through FROM capture_epochs LIMIT 1", ("f" * 32,))
                db.execute("UPDATE capture_current SET epoch=?", ("f" * 32,))
            else:
                column = dict(mutation="mutation=mutation+1", through="through=through+1", health="healthy=0")[change]
                db.execute("UPDATE capture_epochs SET " + column)
        with pytest.raises((ValueError, TypeError)):
            reader.page(0)
        assert not reader.history.db.in_transaction
        with pytest.raises((ValueError, TypeError)):
            reader.checkpoint()
        assert not reader.history.db.in_transaction


@pytest.mark.parametrize("kind", ["descriptor", "page", "checkpoint"])
def test_physical_replacement_refuses_and_exception_keeps_lock(installed, kind):
    owner, reference, prefix = installed
    directory = owner.store.directory
    with BundleReader(directory, reference, prefix=prefix) as reader:
        digest = reference.digest if kind == "descriptor" else reader.value["pages"][0] if kind == "page" else reader.value["checkpoint"]
        path = directory / file_name(kind, digest)
        original = path.read_bytes()
        replacement = path.with_suffix(".replacement")
        replacement.write_bytes(bytes([original[0] ^ 1]) + original[1:])
        replacement.replace(path)
        operation = reader.checkpoint if kind == "checkpoint" else lambda: reader.page(0)
        with pytest.raises(ValueError, match="corrupt"):
            operation()
        assert not reader.history.db.in_transaction
        path.write_bytes(original)
        assert request(owner, dict(kind="history_release", root="retained", digest=reference.digest))["status"] == "ok"
        collect(owner)
        assert closure(reader)
    collect(owner)
    assert not (directory / file_name("descriptor", reference.digest)).exists()


@pytest.mark.parametrize("kind", ["descriptor", "page", "checkpoint"])
def test_fresh_inventory_refuses_removed_ready_file(installed, kind):
    owner, reference, prefix = installed
    with BundleReader(owner.store.directory, reference, prefix=prefix) as reader:
        digest = reference.digest if kind == "descriptor" else reader.value["pages"][0] if kind == "page" else reader.value["checkpoint"]
        with mutating(owner.store), owner.store.db:
            owner.store.db.execute("UPDATE historical_files SET state='deleting' WHERE hash=?", (digest,))
        operation = reader.checkpoint if kind == "checkpoint" else lambda: reader.page(0)
        with pytest.raises(ValueError):
            operation()
        assert not reader.history.db.in_transaction


def test_external_sealed_source_revalidates_status(installed):
    owner, reference, _ = installed
    assert request(owner, dict(kind="status", admission_loss=0, writer_loss=0))["status"] == "ok"
    with BundleReader(owner.store.directory, reference) as reader:
        assert closure(reader)
        with mutating(owner.store), owner.store.db:
            owner.store.db.execute("UPDATE capture_status SET admission_loss=1")
        with pytest.raises(ValueError, match="sealed"):
            reader.checkpoint()
        assert not reader.history.db.in_transaction


def test_constructor_exception_releases_descriptor_lock(installed):
    owner, reference, prefix = installed
    path = owner.store.directory / file_name("descriptor", reference.digest)
    original = path.read_bytes()
    path.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="corrupt"):
        BundleReader(owner.store.directory, reference, prefix=prefix)
    path.write_bytes(original)
    assert request(owner, dict(kind="history_release", root="retained", digest=reference.digest))["status"] == "ok"
    collect(owner)
    assert not path.exists()


def test_original_raw_corruption_remains_a_refusal(installed):
    owner, reference, prefix = installed
    with BundleReader(owner.store.directory, reference, prefix=prefix) as reader:
        projected = reader.page(0)[0]
        key = Observation.read(projected["observation"]).id.key
        name = owner.store.db.execute("SELECT c.path FROM events e JOIN chunks c ON c.hash=e.chunk "
            "WHERE e.key=?", (key,)).fetchone()[0]
        path = owner.store.directory / name
        original = path.read_bytes()
        path.write_bytes(b"corrupt")
        try:
            with pytest.raises(ValueError, match="corrupt"):
                reader.page_for_key(key)
            assert not reader.history.db.in_transaction
        finally:
            path.write_bytes(original)
        assert reader.page_for_key(key)


@pytest.mark.parametrize("target", ["database", "directory"])
def test_selected_object_replacement_refuses_even_identical_bytes(installed, tmp_path, target):
    owner, reference, prefix = installed
    directory = owner.store.directory
    assert truncate(owner) == (0, 0, 0)
    with BundleReader(directory, reference, prefix=prefix) as reader:
        if target == "database":
            path = directory / "capture.sqlite"
            backup = directory / "original.sqlite"
            copy = directory / "replacement.sqlite"
            shutil.copyfile(path, copy)
            path.rename(backup)
            copy.rename(path)
        else:
            backup = tmp_path / "original-capture"
            directory.rename(backup)
            shutil.copytree(backup, directory)
        try:
            with pytest.raises(ValueError, match="object changed"):
                reader.page(0)
            assert not reader.history.db.in_transaction
        finally:
            if target == "database":
                path.unlink()
                backup.rename(path)
            else:
                shutil.rmtree(directory)
                backup.rename(directory)
        assert closure(reader)
