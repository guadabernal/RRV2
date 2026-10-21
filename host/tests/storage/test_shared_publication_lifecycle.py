"""Unexecuted storage-lifecycle draft; not part of an approved CPU batch."""
from dataclasses import asdict
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import uuid

import pytest

from rrv2.mapping.shared_values import SharedRevision
from rrv2.storage.bundles import BundleReader
from rrv2.storage.codec import decode, encode
from rrv2.storage.publication import SharedAttempt
from rrv2.storage.shared import SharedStore, read_revisions
from rrv2.storage.store import StoreWorker
from test_historical_bundle_inventory import install, seed
from test_historical_bundles import request


def shared_request(owner, kind, **value):
    return request(owner, dict(kind=kind, directory=str(owner.shared.directory), **value))


def fixture(directory):
    owner = StoreWorker(dict(directory=directory / "capture"))
    seed(owner)
    reference, prefix, _, _ = install(owner, "fixture")
    owner.shared = SharedStore(directory / "workspace", owner.store.quota)
    dependencies = (dict(directory=str(owner.store.directory.resolve()), storage=owner.store.storage,
                         capture=owner.store.source, bundles=(reference.value(),)),)
    return owner, reference, prefix, dependencies


def prepare(owner, dependencies, nonce=None):
    nonce = uuid.uuid4().hex if nonce is None else nonce
    receipt = shared_request(owner, "shared_prepare", attempt=nonce, dependencies=dependencies)
    assert receipt["status"] == "ok"
    return receipt["publication"]


def pin(owner, publication, prefix):
    receipt = shared_request(owner, "shared_pin", publication=publication, slot=0, prefix=prefix)
    assert receipt["status"] == "ok"


def revision(owner, number):
    # An empty map isolates durable pin ordering; actual evidence/query tests live separately.
    return SharedRevision("lifecycle", number, b"s" * 32, "relative/lifecycle",
        (0., 0., 1, 1, .1), (("source", owner.store.source, 3, "open", 0, 0),),
        ((1, "odom/original", "relative/lifecycle", (0., 0., 0.), "fixture"),),
        (), 0, b"\xff", b"\x00", b"\x00", ())


def publish(owner, number, publication=None):
    receipt = shared_request(owner, "shared_revision", revision=asdict(revision(owner, number)),
                             publication=publication, prefixes=() if publication is None else (owner.store.coverage()["prefix"],))
    assert receipt["status"] == "ok"


def pinned(owner, attempt, reference):
    token = attempt.token(reference.digest)
    return owner.store.db.execute("SELECT digest FROM historical_roots WHERE token=?", (token,)).fetchone()


def reconcile(owner):
    for _ in range(16):
        receipt = shared_request(owner, "shared_reconcile")
        assert receipt["status"] == "ok"
        if not receipt["progress"]:
            return
    raise AssertionError("finite one-dependency reconciliation did not settle")


def close(owner):
    try:
        if owner.shared is not None:
            owner.shared.close()
    finally:
        owner.store.close()


# Each boundary is exercised in an actual sole-writer child process. The source and
# shared databases remain independent; no transaction is simulated by editing rows.
SEAMS = (
    "prepared", "source_pin_transaction", "source_pin_receipt", "edge_commit",
    "install_roots", "install_commit", "retire_roots", "retire_commit",
    "source_unpin_transaction", "unpin_acknowledged",
)


def crash(directory, seam):
    os.setsid()
    directory = Path(directory)
    (directory / "parent.json").write_text(json.dumps(dict(pid=os.getpid())))
    owner, reference, prefix, dependencies = fixture(directory)
    nonce = uuid.uuid4().hex
    (directory / "input.bin").write_bytes(encode(dict(reference=reference.value(), nonce=nonce)))
    if seam == "prepared":
        owner.shared.fault = "shared_prepared"
    publication = prepare(owner, dependencies, nonce)
    if seam == "source_pin_transaction":
        owner.store.fault = "shared_source_pin"
    elif seam == "source_pin_receipt":
        owner.store.fault = "receipt"
    elif seam == "edge_commit":
        progress = decode(owner(encode(dict(kind="shared_pin", directory=str(owner.shared.directory),
            publication=publication, slot=0, prefix=prefix, ticket=owner.last_ticket + 1), 65536, 32768)))
        assert progress["status"] == "ok" and progress["progress"] is True
        assert pinned(owner, SharedAttempt.read(publication["attempt"]), reference) == (reference.digest,)
        assert owner.shared.db.execute("SELECT 1 FROM shared_attempt_edges").fetchone() is None
        owner.shared.fault = "commit"
    pin(owner, publication, prefix)
    if seam == "install_roots":
        owner.shared.fault = "shared_roots"
    elif seam == "install_commit":
        owner.shared.fault = "commit"
    publish(owner, 1, publication)
    publish(owner, 2)
    if seam == "retire_roots":
        owner.shared.fault = "shared_roots"
    elif seam == "retire_commit":
        owner.shared.fault = "commit"
    publish(owner, 3)
    if seam == "source_unpin_transaction":
        owner.store.fault = "shared_source_unpin"
    elif seam == "unpin_acknowledged":
        owner.shared.fault = "shared_unpin_acknowledged"
    reconcile(owner)
    os._exit(75)


@pytest.mark.parametrize("seam", SEAMS)
def test_shared_crash_requires_positive_terminal_proof_before_source_unpin(tmp_path, seam):
    child = multiprocessing.get_context("spawn").Process(target=crash, args=(str(tmp_path), seam))
    child.start()
    try:
        child.join(8)
        assert child.exitcode == 73, f"fault {seam} did not execute: {child.exitcode}"
        saved = decode((tmp_path / "input.bin").read_bytes())
        from rrv2.storage.bundles import BundleRef
        reference = BundleRef.read(saved["reference"])
        owner = StoreWorker(dict(directory=tmp_path / "capture"))
        owner.shared = SharedStore(tmp_path / "workspace", owner.store.quota)
        try:
            publications = owner.shared.publication_owner()
            row = owner.shared.db.execute("SELECT installation,state FROM shared_attempts WHERE request=?",
                                          (saved["nonce"],)).fetchone()
            expected = (None if seam == "unpin_acknowledged" else "live" if seam in
                        ("install_commit", "retire_roots") else "retired" if seam in
                        ("retire_commit", "source_unpin_transaction") else "abandoned")
            assert (None if row is None else row[1]) == expected
            roots = owner.store.db.execute("SELECT token,digest FROM historical_roots WHERE token LIKE 'shared/%'").fetchall()
            edges = owner.shared.db.execute("SELECT digest FROM shared_attempt_edges").fetchall()
            absent = seam in ("prepared", "source_pin_transaction", "unpin_acknowledged")
            assert bool(roots) is not absent
            assert bool(edges) is (seam not in ("prepared", "source_pin_transaction", "source_pin_receipt", "unpin_acknowledged"))
            if row is not None:
                attempt = SharedAttempt.read(decode(row[0]))
                assert publications.terminal(attempt) is (expected in ("retired", "abandoned"))
                assert bool(owner.shared.db.execute("SELECT 1 FROM shared_publication_roots WHERE attempt=?",
                                                   (attempt.attempt,)).fetchone()) is (expected == "live")
            with pytest.raises(ValueError, match="sealed"):
                BundleReader(owner.store.directory, reference)
            reconcile(owner)
            if expected == "live":
                assert pinned(owner, attempt, reference) == (reference.digest,)
                assert not publications.terminal(attempt)
                assert read_revisions(owner.shared.directory, "lifecycle")
            else:
                assert owner.store.db.execute("SELECT 1 FROM historical_roots WHERE token LIKE 'shared/%'").fetchone() is None
                assert owner.shared.db.execute("SELECT 1 FROM shared_attempts WHERE request=?", (saved["nonce"],)).fetchone() is None
            (tmp_path / "reopened.json").write_text(json.dumps(dict(seam=seam, before=expected,
                source_pins_before=len(roots), shared_edges_before=len(edges), healthy=owner.store.coverage()["healthy"])))
        finally:
            close(owner)
    finally:
        cleanup = child.is_alive()
        if cleanup:
            child.kill()
        child.join(1)
        try:
            os.killpg(child.pid, 0)
            group_present = True
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            group_present = False
        (tmp_path / "settlement.json").write_text(json.dumps(dict(required_cleanup=cleanup,
            group_present=group_present, children=[dict(pid=child.pid, exit=child.exitcode,
                                                       present=child.is_alive())])))
        assert not cleanup and not group_present


def test_acknowledged_client_nonce_creates_a_new_server_attempt(tmp_path):
    owner, reference, prefix, dependencies = fixture(tmp_path)
    try:
        nonce = uuid.uuid4().hex
        first = prepare(owner, dependencies, nonce)
        assert prepare(owner, dependencies, nonce) == first
        pin(owner, first, prefix)
        old = SharedAttempt.read(first["attempt"])
        assert shared_request(owner, "shared_abandon", attempt=old.value())["status"] == "ok"
        reconcile(owner)
        assert pinned(owner, old, reference) is None
        second = prepare(owner, dependencies, nonce)
        current = SharedAttempt.read(second["attempt"])
        assert old.attempt != current.attempt
        assert old.token(reference.digest) != current.token(reference.digest)
        assert shared_request(owner, "shared_pin", publication=first, slot=0, prefix=prefix)["status"] == "failed"
        pin(owner, second, prefix)
        assert pinned(owner, current, reference) == (reference.digest,)
        assert pinned(owner, old, reference) is None
    finally:
        close(owner)


def test_copied_workspace_cannot_authorize_source_release(tmp_path):
    owner, reference, prefix, dependencies = fixture(tmp_path)
    copied = None
    try:
        publication = prepare(owner, dependencies)
        pin(owner, publication, prefix)
        attempt = SharedAttempt.read(publication["attempt"])
        assert shared_request(owner, "shared_abandon", attempt=attempt.value())["status"] == "ok"
        owner.shared.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        shutil.copytree(owner.shared.directory, tmp_path / "copied")
        copied = SharedStore(tmp_path / "copied", owner.store.quota)
        other = copied.publication_owner()
        assert not other.terminal(attempt)
        with pytest.raises(ValueError, match="terminal evidence"):
            owner.bundles.release_shared(other, attempt)
        assert pinned(owner, attempt, reference) == (reference.digest,)
        reconcile(owner)
        assert pinned(owner, attempt, reference) is None
    finally:
        if copied is not None:
            copied.close()
        close(owner)


def test_restored_live_shared_snapshot_cannot_supply_terminal_proof(tmp_path):
    owner, reference, prefix, dependencies = fixture(tmp_path)
    snapshot = tmp_path / "live-snapshot.sqlite"
    try:
        publication = prepare(owner, dependencies)
        pin(owner, publication, prefix)
        attempt = SharedAttempt.read(publication["attempt"])
        publish(owner, 1, publication)
        with sqlite3.connect(snapshot) as backup:
            owner.shared.db.backup(backup)
        publish(owner, 2)
        publish(owner, 3)
        assert owner.shared.publication_owner().terminal(attempt)
        assert pinned(owner, attempt, reference) == (reference.digest,)
        owner.shared.close()
        owner.shared = None
        target = tmp_path / "workspace" / "capture.sqlite"
        original_inode = target.stat().st_ino
        # Restore in place, preserving the DB inode to isolate restored state from copy identity.
        target.write_bytes(snapshot.read_bytes())
        assert target.stat().st_ino == original_inode
        owner.shared = SharedStore(target.parent, owner.store.quota)
        assert not owner.shared.publication_owner().terminal(attempt)
        reconcile(owner)
        assert pinned(owner, attempt, reference) == (reference.digest,)
        assert owner.shared.db.execute("SELECT state FROM shared_attempts WHERE id=?", (attempt.attempt,)).fetchone() == ("live",)
    finally:
        close(owner)


def test_restored_source_edge_after_acknowledgement_stays_conservatively_pinned(tmp_path):
    owner, reference, prefix, dependencies = fixture(tmp_path)
    snapshot = tmp_path / "pinned-source.sqlite"
    try:
        publication = prepare(owner, dependencies)
        pin(owner, publication, prefix)
        attempt = SharedAttempt.read(publication["attempt"])
        with sqlite3.connect(snapshot) as backup:
            owner.store.db.backup(backup)
        assert shared_request(owner, "shared_abandon", attempt=attempt.value())["status"] == "ok"
        reconcile(owner)
        assert pinned(owner, attempt, reference) is None
        assert not owner.shared.publication_owner().terminal(attempt)
        close(owner)
        owner = None
        target = tmp_path / "capture" / "capture.sqlite"
        original_inode = target.stat().st_ino
        target.write_bytes(snapshot.read_bytes())
        assert target.stat().st_ino == original_inode
        owner = StoreWorker(dict(directory=target.parent))
        owner.shared = SharedStore(tmp_path / "workspace", owner.store.quota)
        assert not owner.shared.publication_owner().terminal(attempt)
        assert pinned(owner, attempt, reference) == (reference.digest,)
        reconcile(owner)
        assert pinned(owner, attempt, reference) == (reference.digest,)
        assert owner.shared.db.execute("SELECT 1 FROM shared_attempts WHERE id=?", (attempt.attempt,)).fetchone() is None
    finally:
        if owner is not None:
            close(owner)
