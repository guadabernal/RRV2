from dataclasses import asdict, replace

import pytest

from rrv2.mapping.shared_values import SharedRevision
from rrv2.storage.codec import encode
from rrv2.storage.shared import commit_page, commit_revision, read_membership, read_revisions
from rrv2.storage.store import DurableStore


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
        with store.db:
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
        commit_revision(store, asdict(first))
        second = revision(commit_page(store, members(b"b"))["digest"], 2)
        path = store.db.execute(
            "SELECT c.path FROM shared_membership m JOIN chunks c ON c.hash=m.chunk "
            "WHERE m.digest=?", (second.membership_pages[0],)).fetchone()[0]
        (tmp_path / path).write_bytes(b"corrupt")
        with pytest.raises(ValueError):
            commit_revision(store, asdict(second))
        assert read_revisions(tmp_path, "study") == (first,)
    finally:
        store.close()


def test_revision_uses_authenticated_count_instead_of_index_summary(tmp_path):
    store = DurableStore(tmp_path)
    try:
        page = commit_page(store, members())["digest"]
        with store.db:
            store.db.execute("UPDATE shared_membership SET count=2")
        with pytest.raises(ValueError):
            commit_revision(store, asdict(replace(revision(page), membership_count=2)))
        assert read_revisions(tmp_path, "study") == ()
    finally:
        store.close()
