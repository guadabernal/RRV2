from dataclasses import asdict, replace
import hashlib
import math
import sqlite3

import pytest

from rrv2.mapping.graph import GRAPH_BYTES, Node, Snapshot
from rrv2.mapping.shared_values import SharedRevision, graph_plan
from rrv2.mapping.values import STATE_BYTES
from rrv2.storage.codec import decode, encode
from rrv2.storage.shared import SharedStore, commit_page, read_revisions
from rrv2.storage.store import HistoryReader
from test_shared_commit import finish_revision, members, revision
from test_shared_revision_boundary import redirect


MISSING = object()
SOURCE = ("source", "c" * 32, 1, "complete", 0, 0)
POSE = ("n", "relative/study", (0., 0., 0.))
FAULTS = [
    pytest.param((), None, id="null_record"),
    pytest.param((), (), id="tuple_record"),
    *(pytest.param((key,), MISSING, id="missing_" + key)
      for key in ("snapshot", "result", "plan", "source_prefix")),
    pytest.param(("snapshot",), None, id="null_snapshot"),
    pytest.param(("snapshot", "nodes"), (None,), id="null_node"),
    pytest.param(("snapshot", "nodes"), (), id="empty_nodes"),
    pytest.param(("snapshot", "source"), b"s" * 31, id="snapshot_digest_width"),
    pytest.param(("snapshot", "iterations"), 61, id="snapshot_iteration_bound"),
    pytest.param(("result",), None, id="null_result"),
    pytest.param(("result",), (), id="tuple_result"),
    *(pytest.param(("result", key), MISSING, id="missing_result_" + key)
      for key in ("status", "digest", "poses")),
    pytest.param(("result", "status"), "failed", id="failed_result"),
    pytest.param(("result", "digest"), "s" * 32, id="result_digest_type"),
    pytest.param(("result", "digest"), b"s" * 31, id="result_digest_width"),
    pytest.param(("result", "digest"), b"s" * 32, id="result_digest_mismatch"),
    pytest.param(("result", "poses"), None, id="null_poses"),
    pytest.param(("result", "poses"), {}, id="mapping_poses"),
    pytest.param(("result", "poses"), (), id="missing_pose"),
    pytest.param(("result", "poses"), (POSE, POSE), id="extra_pose"),
    pytest.param(("result", "poses"), (None,), id="null_pose_row"),
    pytest.param(("result", "poses"), ((),), id="empty_pose_row"),
    pytest.param(("result", "poses"), (("other", *POSE[1:]),), id="unknown_pose_key"),
    pytest.param(("result", "poses"), (({}, *POSE[1:]),), id="pose_key_type"),
    pytest.param(("result", "poses"), (("n", "", POSE[2]),), id="invalid_frame"),
    pytest.param(("result", "poses"), (("n", None, POSE[2]),), id="frame_type"),
    pytest.param(("result", "poses"), (("n", POSE[1], ()),), id="pose_width"),
    pytest.param(("result", "poses"), (("n", POSE[1], (True, 0., 0.)),), id="pose_type"),
    pytest.param(("result", "poses"), (("n", POSE[1], (1e6 + 1, 0., 0.)),), id="pose_bound"),
    pytest.param(("result", "poses"), (("n", POSE[1], (0., 0., 4.)),), id="angle_bound"),
    *(pytest.param(("plan",), value, id="plan_" + name)
      for name, value in (("null", None), ("text", "p" * 32), ("empty", b""),
                          ("short", b"p" * 31), ("long", b"p" * 33))),
    pytest.param(("source_prefix",), None, id="null_prefix"),
    pytest.param(("source_prefix",), {}, id="mapping_prefix"),
    pytest.param(("source_prefix",), (SOURCE,) * 17, id="prefix_bound"),
    pytest.param(("source_prefix",), (SOURCE, SOURCE), id="duplicate_source"),
    pytest.param(("source_prefix",), (None,), id="null_source"),
    pytest.param(("source_prefix",), (SOURCE[:-1],), id="source_width"),
    *(pytest.param(("source_prefix",), (tuple(value if i == index else old
          for i, old in enumerate(SOURCE)),), id="source_" + name)
      for name, index, value in (("name", 0, ""), ("capture_type", 1, b"c" * 32),
          ("capture_width", 1, "c" * 31), ("watermark_type", 2, True),
          ("watermark_negative", 2, -1), ("state", 3, "unknown"),
          ("loss_type", 4, True), ("loss_negative", 4, -1),
          ("conflicts_type", 5, True), ("conflicts_negative", 5, -1))),
]


def graph_record(value):
    node = Node("n", b"r" * 32, (0., 0., 0.), 1, "odom/r1")
    snapshot = Snapshot(b"s" * 32, 1, (node,))
    evidence = dict(snapshot=asdict(snapshot), result=dict(status="ok", digest=snapshot.digest,
                    poses=(POSE,)), plan=b"p" * 32, source_prefix=value.sources)
    return replace(value, nodes=(tuple(asdict(node).values()),), graph=encode(evidence))


def damage(raw, path, value):
    evidence = decode(raw)
    if not path:
        return encode(value)
    target = evidence
    for key in path[:-1]:
        target = target[key]
    if value is MISSING:
        target.pop(path[-1])
    else:
        target[path[-1]] = value
    return encode(evidence)


@pytest.mark.parametrize("path,value", FAULTS)
def test_graph_record_refused_before_durable_receipt(tmp_path, path, value):
    store = SharedStore(tmp_path, 1024**3)
    try:
        valid = graph_record(revision(commit_page(store, members())["digest"]))
        finish_revision(store, asdict(valid))
        fields = {**asdict(valid), "number": 2, "graph": damage(valid.graph, path, value)}
        before = tuple(store.db.iterdump())
        chunks = tuple(sorted((p.name, p.read_bytes()) for p in tmp_path.rglob("*.chunk")))
        with pytest.raises(ValueError):
            SharedRevision(**fields)
        with pytest.raises(ValueError):
            finish_revision(store, fields)
        assert tuple(store.db.iterdump()) == before
        assert tuple(sorted((p.name, p.read_bytes()) for p in tmp_path.rglob("*.chunk"))) == chunks
        assert read_revisions(tmp_path, "study") == (valid,)
    finally:
        store.close()


@pytest.mark.parametrize("path,value", FAULTS)
def test_persisted_graph_shape_failure_preserves_companion(tmp_path, path, value):
    store = SharedStore(tmp_path, 1024**3)
    try:
        valid = graph_record(revision(commit_page(store, members())["digest"]))
        invalid = replace(valid, number=2)
        for candidate in (valid, invalid):
            finish_revision(store, asdict(candidate))
        fields = {**asdict(invalid), "graph": damage(invalid.graph, path, value)}
        digest = hashlib.sha256(encode(fields, STATE_BYTES, 32768)).digest()
        redirect(store, 2, dict(kind="shared_revision", revision=fields), digest)
        before = tuple(store.db.iterdump())
        assert read_revisions(tmp_path, "study") == (valid,)
        assert tuple(store.db.iterdump()) == before
    finally:
        store.close()


@pytest.mark.parametrize("companion", [None, "newer"])
def test_missing_plan_without_older_companion_closes_reader(tmp_path, monkeypatch, companion):
    from rrv2.storage import shared
    readers = []

    class Reader(HistoryReader):
        def __init__(self, directory):
            super().__init__(directory)
            readers.append(self)

    store = SharedStore(tmp_path, 1024**3)
    try:
        first = graph_record(revision(commit_page(store, members())["digest"]))
        second = replace(first, number=2)
        finish_revision(store, asdict(first))
        if companion:
            finish_revision(store, asdict(second))
        fields = {**asdict(first), "graph": damage(first.graph, ("plan",), MISSING)}
        redirect(store, 1, dict(kind="shared_revision", revision=fields),
                 hashlib.sha256(encode(fields, STATE_BYTES, 32768)).digest())
        before = tuple(store.db.iterdump())
        monkeypatch.setattr(shared, "HistoryReader", Reader)
        if companion:
            assert read_revisions(tmp_path, "study") == (second,)
        else:
            with pytest.raises(ValueError, match="no checked shared revision"):
                read_revisions(tmp_path, "study")
        assert tuple(store.db.iterdump()) == before
        assert len(readers) == 1
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            readers[0].db.execute("SELECT 1")
        assert store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
    finally:
        store.close()


@pytest.mark.parametrize("prefix", [(), (SOURCE,), (("older", "a" * 32, 0, "open", 0, 0),),
    tuple((f"source{i}", "a" * 32, 2**64 - 1, "incomplete", 2**64 - 1, 2**64 - 1)
          for i in range(16))])
def test_historical_graph_metadata_retains_existing_prefix_contract(tmp_path, prefix):
    store = SharedStore(tmp_path, 1024**3)
    try:
        valid = graph_record(revision(commit_page(store, members())["digest"]))
        evidence = decode(valid.graph)
        snapshot = Snapshot(b"s" * 32, 1, (Node("n", b"r" * 32, (0., 0., 0.), 1, "odom/r1"),))
        assert graph_plan(snapshot, source_prefix=prefix)
        evidence["source_prefix"] = prefix
        evidence["plan"] = b"h" * 32
        historical = replace(valid, graph=encode(evidence))
        assert finish_revision(store, asdict(historical))["status"] == "ok"
        assert read_revisions(tmp_path, "study") == (historical,)
    finally:
        store.close()


@pytest.mark.parametrize("raw", [b"n", b"m", b"x" * (GRAPH_BYTES + 1)])
def test_graph_encoding_is_bounded(raw):
    with pytest.raises(ValueError):
        replace(revision(b"p" * 32), graph=raw)


def test_result_cannot_repeat_one_node_in_place_of_another():
    valid = graph_record(revision(b"p" * 32))
    evidence = decode(valid.graph)
    first = Node("n", b"r" * 32, (0., 0., 0.), 1, "odom/r1")
    second = replace(first, key="other")
    snapshot = Snapshot(b"s" * 32, 1, (first, second))
    evidence["snapshot"] = asdict(snapshot)
    evidence["result"].update(digest=snapshot.digest, poses=(POSE, POSE))
    with pytest.raises(ValueError):
        replace(valid, graph=encode(evidence))


def test_relative_result_frames_and_pose_endpoints_remain_valid(tmp_path):
    store = SharedStore(tmp_path, 1024**3)
    try:
        valid = graph_record(revision(commit_page(store, members())["digest"]))
        evidence = decode(valid.graph)
        evidence["result"]["poses"] = (("n", "relative/component", (1e6, -1e6, math.pi)),)
        valid = replace(valid, graph=encode(evidence))
        assert finish_revision(store, asdict(valid))["status"] == "ok"
        assert read_revisions(tmp_path, "study") == (valid,)
    finally:
        store.close()
