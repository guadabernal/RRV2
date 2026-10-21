from dataclasses import asdict, replace
import multiprocessing
import sqlite3

import pytest

from rrv2.mapping.shared_values import SharedRevision
from rrv2.storage.codec import encode
from rrv2.storage.ownership import mutating
from rrv2.storage.shared import (
    SharedStore, commit_page, commit_revision, read_membership, read_revisions,
)
from rrv2.storage.store import DurableStore, HistoryReader


def finish_revision(store, value):
    for _ in range(len(value["membership_pages"]) + 16):
        receipt = commit_revision(store, value)
        if not receipt.get("progress"):
            return receipt
    raise AssertionError("bounded revision progress did not finish")


def members(key=b"a"):
    return ((key, b"d" * 32, "integrated", b"segment", 1, (0., 0., 0.), b"g" * 32),)


def revision(page, number=1):
    return SharedRevision("study", number, b"s" * 32, "relative/study",
        (0., 0., 1, 1, .05), (("source", "c" * 32, 1, "complete", 0, 0),),
        ((1, "odom/r1", "relative/study", (0., 0., 0.), "synthetic"),),
        (page,), 1, b"\x64", b"\x01", b"\x00", ())


@pytest.mark.parametrize("fault", ["chunk", "path", "size", "summary"])
def test_duplicate_page_repairs_only_verified_derived_metadata(tmp_path, fault):
    store = DurableStore(tmp_path)
    try:
        page = commit_page(store, members())["digest"]
        original = store.db.execute("SELECT * FROM shared_membership").fetchone()
        chunk = store.db.execute("SELECT * FROM chunks WHERE hash=?", (original[1],)).fetchone()
        with mutating(store), store.db:
            if fault == "chunk":
                wrong = store._write(encode(dict(kind="shared_membership", members=members(b"z"))))
                store.db.execute("INSERT INTO chunks VALUES (?,?,?)", wrong)
                store.db.execute("UPDATE shared_membership SET chunk=?", (wrong[0],))
            elif fault == "path":
                store.db.execute("UPDATE chunks SET path='unavailable.chunk'")
            elif fault == "size":
                store.db.execute("UPDATE chunks SET bytes=bytes+1")
            else:
                store.db.execute("UPDATE shared_membership SET first_key=?,last_key=?,count=2",
                                 (b"x", b"z"))
        for _ in range(2):
            assert commit_page(store, members())["digest"] == page
            assert tuple(read_membership(tmp_path, revision(page))) == (members(),)
            assert store.db.execute("SELECT * FROM shared_membership").fetchone() == original
            assert store.db.execute("SELECT * FROM chunks WHERE hash=?", (chunk[0],)).fetchone() == chunk
    finally:
        store.close()


def test_revision_refuses_unreadable_page_without_advancing_head(tmp_path):
    store = DurableStore(tmp_path)
    try:
        first = revision(commit_page(store, members())["digest"])
        finish_revision(store, asdict(first))
        second = revision(commit_page(store, members(b"b"))["digest"], 2)
        path = store.db.execute(
            "SELECT c.path FROM shared_membership m JOIN chunks c ON c.hash=m.chunk "
            "WHERE m.digest=?", (second.membership_pages[0],)).fetchone()[0]
        (tmp_path / path).write_bytes(b"corrupt")
        with pytest.raises(ValueError):
            finish_revision(store, asdict(second))
        assert read_revisions(tmp_path, "study") == (first,)
    finally:
        store.close()


def test_revision_uses_authenticated_count_instead_of_index_summary(tmp_path):
    store = DurableStore(tmp_path)
    try:
        page = commit_page(store, members())["digest"]
        with mutating(store), store.db:
            store.db.execute("UPDATE shared_membership SET count=2")
        with pytest.raises(ValueError):
            finish_revision(store, asdict(replace(revision(page), membership_count=2)))
        assert read_revisions(tmp_path, "study") == ()
    finally:
        store.close()


@pytest.mark.parametrize("kind", ["page", "revision"])
def test_retry_does_not_replace_corrupt_canonical_file(tmp_path, kind):
    store = DurableStore(tmp_path)
    try:
        value = revision(commit_page(store, members())["digest"])
        finish_revision(store, asdict(value))
        table = "shared_membership" if kind == "page" else "shared_revisions"
        path = store.db.execute(
            f"SELECT c.path FROM {table} r JOIN chunks c ON c.hash=r.chunk").fetchone()[0]
        (tmp_path / path).write_bytes(b"corrupt")
        with pytest.raises(ValueError, match="existing chunk is corrupt"):
            if kind == "page":
                commit_page(store, members())
            else:
                finish_revision(store, asdict(value))
        assert (tmp_path / path).read_bytes() == b"corrupt"
    finally:
        store.close()


@pytest.mark.parametrize("fault", ["chunk", "path", "size"])
def test_exact_revision_retry_repairs_metadata_without_rolling_back_head(tmp_path, fault):
    store = DurableStore(tmp_path)
    try:
        first = revision(commit_page(store, members())["digest"])
        original_receipt = finish_revision(store, asdict(first))
        second = replace(first, number=2, occupancy=b"\x00")
        finish_revision(store, asdict(second))
        number = first.number.to_bytes(8, "big")
        original = store.db.execute(
            "SELECT c.hash,c.path,c.bytes FROM shared_revisions r "
            "JOIN chunks c ON c.hash=r.chunk WHERE r.number=?", (number,)).fetchone()
        with mutating(store), store.db:
            if fault == "chunk":
                store.db.execute("UPDATE shared_revisions SET chunk="
                                 "(SELECT chunk FROM shared_membership) WHERE number=?", (number,))
            elif fault == "path":
                store.db.execute("UPDATE chunks SET path='unavailable.chunk' WHERE hash=?", (original[0],))
            else:
                store.db.execute("UPDATE chunks SET bytes=bytes+1 WHERE hash=?", (original[0],))
        for _ in range(2):
            assert finish_revision(store, asdict(first)) == original_receipt
            assert original_receipt["inserted"] is True
            assert read_revisions(tmp_path, "study") == (second, first)
        assert finish_revision(store, asdict(replace(first, occupancy=b"\x00"))) == dict(
            status="conflict", ordinal=0, inserted=False)
        assert read_revisions(tmp_path, "study") == (second, first)
    finally:
        store.close()


@pytest.mark.parametrize("retry", [False, True])
def test_revision_verification_failure_closes_reader(tmp_path, monkeypatch, retry):
    from rrv2.storage import shared
    readers = []

    class Reader(HistoryReader):
        def __init__(self, directory, **options):
            super().__init__(directory, **options)
            readers.append(self)

    store = SharedStore(tmp_path, 1024**3)
    try:
        value = revision(commit_page(store, members())["digest"])
        if retry:
            finish_revision(store, asdict(value))
        with mutating(store), store.db:
            store.db.execute("UPDATE chunks SET bytes=bytes+1")
        monkeypatch.setattr(shared, "HistoryReader", Reader)
        with pytest.raises(ValueError):
            finish_revision(store, asdict(value))
        assert len(readers) == 1
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            readers[0].db.execute("SELECT 1")
        with mutating(store):
            assert store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
    finally:
        store.close()


def test_revision_uses_authenticated_page_order(tmp_path):
    store = DurableStore(tmp_path)
    try:
        a = commit_page(store, members())["digest"]
        b = commit_page(store, members(b"b"))["digest"]
        with mutating(store), store.db:
            store.db.execute("UPDATE shared_membership SET first_key=?,last_key=? WHERE digest=?",
                             (b"a", b"a", b))
            store.db.execute("UPDATE shared_membership SET first_key=?,last_key=? WHERE digest=?",
                             (b"b", b"b", a))
        value = replace(revision(a), membership_pages=(b, a), membership_count=2)
        with pytest.raises(ValueError):
            finish_revision(store, asdict(value))
        assert read_revisions(tmp_path, "study") == ()
    finally:
        store.close()


def crash_page(directory, page, fault):
    store = SharedStore(directory, 1024**3)
    store.fault = fault
    commit_page(store, page)


@pytest.mark.parametrize("fault,committed", [
    ("before_file", False), ("file", False), ("fsync", False), ("rename", False),
    ("index", False), ("commit", True), ("receipt", True)])
def test_page_interruption_preserves_head_and_retry_completes(tmp_path, fault, committed):
    store = SharedStore(tmp_path, 1024**3)
    try:
        first = revision(commit_page(store, members())["digest"])
        finish_revision(store, asdict(first))
    finally:
        store.close()
    process = multiprocessing.get_context("spawn").Process(
        target=crash_page, args=(tmp_path, members(b"b"), fault))
    process.start()
    try:
        process.join(10)
        assert process.exitcode == 73
    finally:
        if process.is_alive():
            process.kill()
            process.join(5)
        assert process.exitcode is not None
    assert read_revisions(tmp_path, "study") == (first,)
    store = SharedStore(tmp_path, 1024**3)
    try:
        assert store.db.execute("SELECT count(*) FROM shared_membership").fetchone()[0] == (
            2 if committed else 1)
        page = commit_page(store, members(b"b"))["digest"]
        second = revision(page, 2)
        finish_revision(store, asdict(second))
        assert read_revisions(tmp_path, "study") == (second, first)
        assert tuple(read_membership(tmp_path, second)) == (members(b"b"),)
    finally:
        store.close()


@pytest.mark.parametrize("fault,committed", [("index", False), ("commit", True), ("receipt", True)])
def test_page_repair_interruption_is_atomic_and_retryable(tmp_path, fault, committed):
    store = SharedStore(tmp_path, 1024**3)
    try:
        value = revision(commit_page(store, members())["digest"])
        finish_revision(store, asdict(value))
        with mutating(store), store.db:
            store.db.execute("UPDATE chunks SET path='unavailable.chunk'")
            store.db.execute("UPDATE shared_membership SET count=2")
    finally:
        store.close()
    process = multiprocessing.get_context("spawn").Process(
        target=crash_page, args=(tmp_path, members(), fault))
    process.start()
    try:
        process.join(10)
        assert process.exitcode == 73
    finally:
        if process.is_alive():
            process.kill()
            process.join(5)
        assert process.exitcode is not None
    store = SharedStore(tmp_path, 1024**3)
    try:
        assert store.db.execute("SELECT count FROM shared_membership").fetchone()[0] == (
            1 if committed else 2)
        if committed:
            assert tuple(read_membership(tmp_path, value)) == (members(),)
        else:
            with pytest.raises(OSError):
                tuple(read_membership(tmp_path, value))
        commit_page(store, members())
        finish_revision(store, asdict(value))
        assert read_revisions(tmp_path, "study") == (value,)
    finally:
        store.close()


def crash_revision_retry(directory, value, fault):
    store = SharedStore(directory, 1024**3)
    store.fault = fault
    finish_revision(store, asdict(value))


@pytest.mark.parametrize("fault,committed", [
    ("manifest", False), ("index", False), ("commit", True), ("receipt", True)])
@pytest.mark.parametrize("replacement", ["revision", "membership"])
def test_revision_repair_interruption_preserves_newer_head(tmp_path, fault, committed, replacement):
    store = SharedStore(tmp_path, 1024**3)
    try:
        first = revision(commit_page(store, members())["digest"])
        original_receipt = finish_revision(store, asdict(first))
        second = replace(first, number=2, occupancy=b"\x00")
        finish_revision(store, asdict(second))
        first_number = first.number.to_bytes(8, "big")
        with mutating(store), store.db:
            store.db.execute("UPDATE chunks SET path='unavailable.chunk' WHERE hash="
                             "(SELECT chunk FROM shared_revisions WHERE number=?)", (first_number,))
            if replacement == "membership":
                store.db.execute("UPDATE shared_revisions SET chunk="
                                 "(SELECT chunk FROM shared_membership) WHERE number=?", (first_number,))
            else:
                store.db.execute("UPDATE shared_revisions SET chunk="
                                 "(SELECT chunk FROM shared_revisions WHERE number=?) WHERE number=?",
                                 (second.number.to_bytes(8, "big"), first_number))
    finally:
        store.close()
    process = multiprocessing.get_context("spawn").Process(
        target=crash_revision_retry, args=(tmp_path, first, fault))
    process.start()
    try:
        process.join(10)
        assert process.exitcode == 73
    finally:
        if process.is_alive():
            process.kill()
            process.join(5)
        assert process.exitcode is not None
    assert read_revisions(tmp_path, "study") == ((second, first) if committed else (second,))
    store = SharedStore(tmp_path, 1024**3)
    try:
        assert finish_revision(store, asdict(first)) == original_receipt
        assert original_receipt["inserted"] is True
        assert read_revisions(tmp_path, "study") == (second, first)
    finally:
        store.close()
