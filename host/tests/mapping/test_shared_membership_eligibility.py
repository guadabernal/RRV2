from dataclasses import replace
from pathlib import Path
import sqlite3

import pytest

from rrv2.mapping.fusion import Eligibility
from rrv2.storage.shared import read_membership
from rrv2.storage.store import DurableStore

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
        elif fault == "corrupt_metadata":
            db.execute("UPDATE chunks SET bytes=bytes+1 WHERE hash=?", (digest,))
        elif fault == "missing_bytes":
            (Path(selected.directory) / path).unlink()
        else:
            (Path(selected.directory) / path).write_bytes(b"corrupt")


def finish(check):
    for _ in range(1000):
        result = check.advance()
        if result is not None:
            return result
    raise AssertionError("membership eligibility did not finish")


@pytest.mark.parametrize("fault", [
    "missing_metadata", "corrupt_metadata", "missing_bytes", "corrupt_bytes"])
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
