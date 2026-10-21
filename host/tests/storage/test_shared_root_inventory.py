"""Unexecuted BUNDLE-010 regression draft; ROOTS stays at its production value."""
import uuid

from rrv2.storage.bundles import BundleReader, ROOTS
from rrv2.storage.publication import SharedAttempt
from test_historical_bundle_inventory import assert_bytes, closure
from test_shared_publication_lifecycle import close, fixture, pin, pinned, prepare, reconcile, shared_request


def counts(owner):
    attempts = owner.shared.db.execute("SELECT count(*) FROM shared_attempts").fetchone()[0]
    edges = owner.shared.db.execute("SELECT count(*) FROM shared_attempt_edges").fetchone()[0]
    roots = owner.store.db.execute("SELECT count(*) FROM historical_roots").fetchone()[0]
    return attempts, edges, roots


def test_prepare_and_pin_share_the_declared_combined_root_inventory(tmp_path):
    owner, reference, prefix, dependencies = fixture(tmp_path)
    try:
        assert ROOTS == 1024
        with BundleReader(owner.store.directory, reference, prefix=prefix) as reader:
            retained = closure(reader)
            first = None
            for _ in range(ROOTS // 2):
                publication = prepare(owner, dependencies)
                pin(owner, publication, prefix)
                if first is None:
                    first = SharedAttempt.read(publication["attempt"])
            full = counts(owner)
            assert full == (512, 512, 513)
            refused_nonce = uuid.uuid4().hex
            refused = shared_request(owner, "shared_prepare", attempt=refused_nonce, dependencies=dependencies)
            assert refused["status"] == "full"
            assert counts(owner) == full
            assert owner.shared.db.execute("SELECT 1 FROM shared_attempts WHERE request=?", (refused_nonce,)).fetchone() is None
            assert pinned(owner, first, reference) == (reference.digest,)
            assert_bytes(owner.store.directory, retained)
            assert reader.checkpoint() and reader.page(0)
            assert shared_request(owner, "shared_abandon", attempt=first.value())["status"] == "ok"
            reconcile(owner)
            assert counts(owner) == (511, 511, 512)
            assert pinned(owner, first, reference) is None
            replacement = prepare(owner, dependencies, refused_nonce)
            assert counts(owner) == (512, 511, 512)
            pin(owner, replacement, prefix)
            assert counts(owner) == full
            again = shared_request(owner, "shared_prepare", attempt=uuid.uuid4().hex, dependencies=dependencies)
            assert again["status"] == "full" and counts(owner) == full
            assert_bytes(owner.store.directory, retained)
    finally:
        close(owner)
