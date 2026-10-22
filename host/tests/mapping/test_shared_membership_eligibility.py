from dataclasses import replace
import hashlib
from pathlib import Path
import sqlite3

import pytest

from rrv2.mapping.fusion import Eligibility
from rrv2.storage.codec import encode
from rrv2.storage.shared import read_membership
from rrv2.storage.store import DurableStore, HEADER, HistoryReader, MAGIC, chunk

from test_shared_maps import build, capture, event, observation, workspace


def damage_page(selected, revision, index, fault):
    with sqlite3.connect(Path(selected.directory) / "capture.sqlite") as db:
        digest, path = db.execute(
            "SELECT c.hash,c.path FROM shared_membership m "
            "JOIN chunks c ON c.hash=m.chunk WHERE m.digest=?",
            (revision.membership_pages[index],)).fetchone()
        if fault == "missing_metadata":
            db.execute("DELETE FROM shared_membership WHERE digest=?",
                       (revision.membership_pages[index],))
        elif fault == "missing_chunk_metadata":
            db.execute("DELETE FROM chunks WHERE hash=?", (digest,))
        elif fault == "corrupt_metadata":
            db.execute("UPDATE chunks SET bytes=bytes+1 WHERE hash=?", (digest,))
        elif fault == "missing_bytes":
            (Path(selected.directory) / path).unlink()
        elif fault in ("zlib", "container", "missing_members"):
            if fault == "zlib":
                body = b"invalid-zlib"
                raw = HEADER.pack(MAGIC, 1, 1, len(body), hashlib.sha256(b"x").digest()) + body
            else:
                raw = chunk(encode(None if fault == "container" else {}))
            digest = hashlib.sha256(raw).digest()
            path = f"{fault}.chunk"
            (Path(selected.directory) / path).write_bytes(raw)
            db.execute("INSERT OR IGNORE INTO chunks VALUES (?,?,?)", (digest, path, len(raw)))
            db.execute("UPDATE shared_membership SET chunk=? WHERE digest=?",
                       (digest, revision.membership_pages[index]))
        else:
            (Path(selected.directory) / path).write_bytes(b"corrupt")


def finish(check):
    for _ in range(1000):
        result = check.advance()
        if result is not None:
            return result
    raise AssertionError("membership eligibility did not finish")


@pytest.mark.parametrize("fault", [
    "missing_metadata", "missing_chunk_metadata", "corrupt_metadata", "missing_bytes", "corrupt_bytes",
    "zlib", "container", "missing_members"])
@pytest.mark.parametrize("damaged,conflicted", [(0, 2), (1, 2), (2, 0)])
@pytest.mark.parametrize("conflict", [False, True])
def test_unavailable_page_preserves_later_negative_evidence(
        tmp_path, fault, damaged, conflicted, conflict):
    values = [observation(i, x=.15) for i in range(1, 258)]
    source = capture(tmp_path / "source", values)
    selected = workspace(tmp_path, (source,))
    revision = build(selected)
    pages = tuple(read_membership(selected.directory, revision))
    assert len(pages) == 3
    if conflict:
        key = pages[conflicted][0][0]
        value = next(value for value in values if value.id.key == key)
        store = DurableStore(source.directory)
        try:
            changed = replace(value, payload=observation(1, distance=700).payload)
            assert store.commit(event(changed))["status"] == "conflict"
        finally:
            store.close()
    damage_page(selected, revision, damaged, fault)
    with pytest.raises((ValueError, OSError)):
        tuple(read_membership(selected.directory, revision))
    check = Eligibility(selected, revision)
    try:
        if conflict:
            assert finish(check) is False
        else:
            with pytest.raises(ValueError):
                finish(check)
            assert check.result is not True
    finally:
        check.close()


@pytest.mark.parametrize("conflict", [False, True])
@pytest.mark.parametrize("fault", ["missing_metadata", "zlib"])
def test_failed_pages_consume_turn_budget_and_close_reader(tmp_path, monkeypatch, conflict, fault):
    from rrv2.storage import shared
    values = [observation(i, x=.15) for i in range(1, 1154)]
    source = capture(tmp_path / "source", values)
    selected = workspace(tmp_path, (source,))
    revision = build(selected)
    pages = tuple(read_membership(selected.directory, revision))
    assert len(pages) == 10
    key = pages[-1][0][0]
    if conflict:
        value = next(value for value in values if value.id.key == key)
        store = DurableStore(source.directory)
        try:
            assert store.commit(event(replace(value,
                payload=observation(1, distance=700).payload)))["status"] == "conflict"
        finally:
            store.close()
    for index in range(9):
        damage_page(selected, revision, index, fault)
    attempts, readers = [], []
    page = shared.membership_page

    def counted_page(reader, expected):
        attempts.append(expected)
        return page(reader, expected)

    class Reader(HistoryReader):
        def __init__(self, directory):
            super().__init__(directory)
            readers.append(self)
            with pytest.raises(sqlite3.OperationalError, match="readonly"):
                self.db.execute("CREATE TABLE forbidden (value)")

    monkeypatch.setattr(shared, "membership_page", counted_page)
    monkeypatch.setattr(shared, "HistoryReader", Reader)
    check = Eligibility(selected, revision)
    try:
        assert check.advance() is None
        assert attempts == list(revision.membership_pages[:8])
        if conflict:
            assert check.advance() is False
        else:
            with pytest.raises(ValueError):
                finish(check)
        assert attempts == list(revision.membership_pages)
    finally:
        check.close()
    assert len(readers) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        readers[0].db.execute("SELECT 1")


@pytest.mark.parametrize("fault", ["shape", "manifest_digest"])
def test_unverified_page_contents_cannot_disprove_eligibility(tmp_path, fault):
    values = [observation(i, x=.15) for i in range(1, 130)]
    source = capture(tmp_path / "source", values)
    selected = workspace(tmp_path, (source,))
    revision = build(selected)
    pages = tuple(read_membership(selected.directory, revision))
    key = pages[0 if fault == "shape" else 1][0][0]
    value = next(value for value in values if value.id.key == key)
    store = DurableStore(source.directory)
    try:
        assert store.commit(event(replace(value,
            payload=observation(1, distance=700).payload)))["status"] == "conflict"
    finally:
        store.close()
    store = DurableStore(selected.directory)
    try:
        if fault == "shape":
            digest, path, size = store._write(encode(
                dict(kind="shared_membership", members=tuple(reversed(pages[0])))))
            store.db.execute("INSERT INTO chunks VALUES (?,?,?)", (digest, path, size))
        else:
            digest = store.db.execute("SELECT chunk FROM shared_membership WHERE digest=?",
                                      (revision.membership_pages[1],)).fetchone()[0]
            store.db.execute("DELETE FROM shared_membership WHERE digest=?",
                             (revision.membership_pages[1],))
        store.db.execute("UPDATE shared_membership SET chunk=? WHERE digest=?",
                         (digest, revision.membership_pages[0]))
        store.db.commit()
    finally:
        store.close()
    with pytest.raises(ValueError):
        tuple(read_membership(selected.directory, revision))
    check = Eligibility(selected, revision)
    try:
        with pytest.raises(ValueError):
            finish(check)
        assert check.result is not False and check.result is not True
    finally:
        check.close()


def test_available_page_uses_selected_source_prefix(tmp_path):
    values = [observation(i, x=.15) for i in range(1, 130)]
    source = capture(tmp_path / "source", values)
    later = capture(tmp_path / "later", [], "later")
    selected = workspace(tmp_path, (source, later))
    revision = build(selected)
    pages = tuple(read_membership(selected.directory, revision))
    key = pages[1][0][0]
    value = next(value for value in values if value.id.key == key)
    store = DurableStore(later.directory)
    try:
        watermark = store.commit(event(replace(value,
            payload=observation(1, distance=700).payload)))["ordinal"]
    finally:
        store.close()
    damage_page(selected, revision, 0, "corrupt_bytes")
    check = Eligibility(selected, revision)
    try:
        with pytest.raises(ValueError):
            finish(check)
    finally:
        check.close()
    selected = replace(selected, sources=(source, replace(later, watermark=watermark)))
    check = Eligibility(selected, revision)
    try:
        assert finish(check) is False
    finally:
        check.close()


@pytest.mark.parametrize("fault", ["order", "count"])
@pytest.mark.parametrize("conflict", [False, True])
def test_complete_membership_proof_is_required_for_true_eligibility(tmp_path, fault, conflict):
    values = [observation(i, x=.15) for i in range(1, 130)]
    source = capture(tmp_path / "source", values)
    selected = workspace(tmp_path, (source,))
    revision = build(selected)
    if conflict:
        store = DurableStore(source.directory)
        try:
            assert store.commit(event(replace(values[-1],
                payload=observation(1, distance=700).payload)))["status"] == "conflict"
        finally:
            store.close()
    if fault == "order":
        revision = replace(revision, membership_pages=tuple(reversed(revision.membership_pages)))
    else:
        revision = replace(revision, membership_count=revision.membership_count + 1)
    with pytest.raises(ValueError):
        tuple(read_membership(selected.directory, revision))
    check = Eligibility(selected, revision)
    try:
        if conflict:
            with pytest.raises(ValueError, match="^source seal does not match frozen build facts$"):
                finish(check)
        else:
            with pytest.raises(ValueError):
                finish(check)
    finally:
        check.close()
