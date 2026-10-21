from dataclasses import asdict, replace
import asyncio
import sqlite3

import pytest

from rrv2.mapping.graph import Node, Snapshot
from rrv2.storage.codec import encode
from rrv2.storage.shared import SharedStore, commit_page, read_revisions
from rrv2.storage.store import HistoryReader
from test_shared_commit import finish_revision, members, revision


def redirect(store, number, value, digest=None):
    chunk = store._write(encode(value))
    with store.db:
        store.db.execute("INSERT OR IGNORE INTO chunks VALUES (?,?,?)", chunk)
        store.db.execute("UPDATE shared_revisions SET chunk=? WHERE number=?",
                         (chunk[0], number.to_bytes(8, "big")))
        if digest is not None:
            store.db.execute("UPDATE shared_revisions SET digest=? WHERE number=?",
                             (digest, number.to_bytes(8, "big")))


def record(value):
    return dict(kind="shared_revision", revision=asdict(value))


def malformed(value, fault):
    result = record(value)
    fields = result["revision"]
    if fault == "missing_kind":
        result.pop("kind")
    elif fault == "wrong_kind":
        result["kind"] = "shared_membership"
    elif fault == "missing_revision":
        result.pop("revision")
    elif fault == "null_revision":
        result["revision"] = None
    elif fault == "tuple_revision":
        result["revision"] = ()
    elif fault == "missing_field":
        fields.pop("selection")
    elif fault == "extra_field":
        fields["unexpected"] = 1
    elif fault == "number_type":
        fields["number"] = True
    elif fault == "region":
        fields["region"] = (0., 0., "1", 1, .05)
    elif fault == "source":
        fields["sources"] = (None,)
    elif fault == "transform":
        fields["transforms"] = ((),)
    elif fault == "node_empty":
        fields["nodes"] = ((),)
    elif fault == "node_scalar":
        fields["nodes"] = (None,)
    elif fault == "node_key":
        fields["nodes"] = (({},),)
    elif fault == "membership":
        fields["membership_pages"] = (None,)
    elif fault == "occupancy":
        fields["occupancy"] = b"\x65"
    elif fault == "diagnostic":
        fields["diagnostics"] = (None,)
    else:
        snapshot = Snapshot(b"s" * 32, 1, (Node("n", b"r" * 32, (0., 0., 0.), 1, "odom/r1"),))
        evidence = dict(snapshot=asdict(snapshot), result=dict(
            status="ok", digest=snapshot.digest, poses=(("n", value.frame, (0., 0., 0.)),)),
            plan=b"p" * 32, source_prefix=())
        if fault == "graph_scalar":
            evidence = None
        elif fault == "graph_missing":
            evidence.pop("snapshot")
        elif fault == "graph_snapshot":
            evidence["snapshot"] = ()
        elif fault == "graph_node":
            evidence["snapshot"]["nodes"] = (None,)
        elif fault == "graph_result":
            evidence["result"] = None
        elif fault == "graph_poses":
            evidence["result"]["poses"] = ((),)
        elif fault == "graph_pose":
            evidence["result"]["poses"] = (("n", value.frame, ()),)
        else:
            raise AssertionError(fault)
        fields["graph"] = encode(evidence)
    return result


@pytest.mark.parametrize("fault", [
    "missing_kind", "wrong_kind", "missing_revision", "null_revision", "tuple_revision",
    "missing_field", "extra_field", "number_type", "region", "source", "transform",
    "node_empty", "node_scalar", "node_key", "membership", "occupancy", "diagnostic",
    "graph_scalar", "graph_missing", "graph_snapshot", "graph_node", "graph_result",
    "graph_poses", "graph_pose",
])
@pytest.mark.parametrize("companion", [None, "older", "newer"])
def test_invalid_record_does_not_hide_checked_companion(tmp_path, fault, companion):
    store = SharedStore(tmp_path, 1024**3)
    try:
        first = revision(commit_page(store, members())["digest"])
        second = replace(first, number=2)
        finish_revision(store, asdict(first))
        if companion is not None:
            finish_revision(store, asdict(second))
        invalid = second if companion == "older" else first
        valid = first if companion == "older" else second
        redirect(store, invalid.number, malformed(invalid, fault))
        before = tuple(store.db.iterdump())
        if companion is None:
            with pytest.raises(ValueError, match="no checked shared revision"):
                read_revisions(tmp_path, "study")
        else:
            assert read_revisions(tmp_path, "study") == (valid,)
        assert tuple(store.db.iterdump()) == before
    finally:
        store.close()


@pytest.mark.parametrize("fault", ["workspace", "number", "digest"])
@pytest.mark.parametrize("companion", [False, True])
def test_revision_must_match_selected_index_identity(tmp_path, fault, companion):
    store = SharedStore(tmp_path, 1024**3)
    try:
        first = revision(commit_page(store, members())["digest"])
        finish_revision(store, asdict(first))
        candidate = replace(first, number=2) if companion else first
        if companion:
            finish_revision(store, asdict(candidate))
        changed = replace(candidate, **({"workspace": "other"} if fault == "workspace" else
                          {"number": 7} if fault == "number" else {"occupancy": b"\x00"}))
        redirect(store, candidate.number, record(changed),
                 changed.digest if fault != "digest" else None)
        if companion:
            assert read_revisions(tmp_path, "study") == (first,)
        else:
            with pytest.raises(ValueError, match="no checked shared revision"):
                read_revisions(tmp_path, "study")
        assert store.db.execute("SELECT number FROM shared_head").fetchone() == (
            candidate.number.to_bytes(8, "big"),)
    finally:
        store.close()


@pytest.mark.parametrize("fault", ["record", "missing_chunk", "missing_file"])
def test_only_two_retained_candidates_are_checked(tmp_path, fault):
    store = SharedStore(tmp_path, 1024**3)
    try:
        first = revision(commit_page(store, members())["digest"])
        for number in (1, 2, 3):
            finish_revision(store, asdict(replace(first, number=number)))
        store.db.execute("PRAGMA foreign_keys=OFF")
        for number in (2, 3):
            if fault == "record":
                redirect(store, number, dict(kind="shared_membership", members=members()))
            else:
                chunk = store.db.execute("SELECT chunk FROM shared_revisions WHERE number=?",
                                        (number.to_bytes(8, "big"),)).fetchone()[0]
                with store.db:
                    if fault == "missing_chunk":
                        store.db.execute("DELETE FROM chunks WHERE hash=?", (chunk,))
                    else:
                        store.db.execute("UPDATE chunks SET path='unavailable.chunk' WHERE hash=?",
                                         (chunk,))
        with pytest.raises(ValueError, match="no checked shared revision"):
            read_revisions(tmp_path, "study")
    finally:
        store.close()


@pytest.mark.parametrize("fault", ["record", "membership", "workspace", "closed_database"])
def test_recovery_closes_reader_on_success_and_failure(tmp_path, monkeypatch, fault):
    from rrv2.storage import shared
    readers = []

    class Reader(HistoryReader):
        def __init__(self, directory):
            super().__init__(directory)
            readers.append(self)
            if fault == "closed_database":
                self.close()

    store = SharedStore(tmp_path, 1024**3)
    try:
        first = revision(commit_page(store, members())["digest"])
        finish_revision(store, asdict(first))
        finish_revision(store, asdict(replace(first, number=2)))
        if fault == "record":
            redirect(store, 2, {})
        elif fault == "membership":
            with store.db:
                store.db.execute("UPDATE chunks SET bytes=bytes+1 WHERE hash="
                                 "(SELECT chunk FROM shared_membership)")
        monkeypatch.setattr(shared, "HistoryReader", Reader)
        if fault == "record":
            assert read_revisions(tmp_path, "study") == (first,)
        else:
            error, message = {
                "membership": (ValueError, "no checked shared revision"),
                "workspace": (ValueError, "workspace identity mismatch"),
                "closed_database": (sqlite3.ProgrammingError, "closed"),
            }[fault]
            with pytest.raises(error, match=message):
                read_revisions(tmp_path, "other" if fault == "workspace" else "study")
        assert len(readers) == 1
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            readers[0].db.execute("SELECT 1")
        assert store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
    finally:
        store.close()


@pytest.mark.parametrize("failure", [asyncio.CancelledError, SystemExit, sqlite3.OperationalError,
                                   TypeError, KeyError])
def test_reader_lifecycle_failures_propagate(tmp_path, monkeypatch, failure):
    store = SharedStore(tmp_path, 1024**3)
    try:
        first = revision(commit_page(store, members())["digest"])
        finish_revision(store, asdict(first))

        def fail(*args):
            raise failure("reader interrupted")

        monkeypatch.setattr(HistoryReader, "_read", fail)
        with pytest.raises(failure, match="reader interrupted"):
            read_revisions(tmp_path, "study")
        assert store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
    finally:
        store.close()


@pytest.mark.parametrize("graph", [False, True])
def test_valid_revision_formats_round_trip(tmp_path, graph):
    store = SharedStore(tmp_path, 1024**3)
    try:
        value = revision(commit_page(store, members())["digest"])
        if graph:
            node = Node("n", b"r" * 32, (0., 0., 0.), 1, "odom/r1")
            snapshot = Snapshot(b"s" * 32, 1, (node,))
            value = replace(value, nodes=(tuple(asdict(node).values()),), graph=encode(dict(
                snapshot=asdict(snapshot), result=dict(status="ok", digest=snapshot.digest,
                poses=((node.key, value.frame, node.initial),)), plan=b"p" * 32, source_prefix=())))
        finish_revision(store, asdict(value))
        payload = record(value)
        if not graph:
            payload["revision"].pop("nodes")
            payload["revision"].pop("graph")
        redirect(store, value.number, payload)
        assert read_revisions(tmp_path, "study") == (value,)
    finally:
        store.close()
