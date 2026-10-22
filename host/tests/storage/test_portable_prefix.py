import json

import pytest

from rrv2.storage.bundles import BundleReader
from rrv2.storage.interchange import ImportFailure, import_jsonl
from rrv2.storage.store import DurableStore
from test_portable_bundles import capture, export, rewrite


def test_missing_unprojected_original_row_cannot_grant_historical_permission(tmp_path):
    reference, checkpoint = capture(tmp_path / "source")
    path = export(tmp_path / "source", tmp_path / "source.jsonl")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    rows = [row for row in rows if row.get("ordinal") != "1"]
    damaged = tmp_path / "omitted.jsonl"
    rewrite(damaged, rows)
    target = DurableStore(tmp_path / "target")
    try:
        failure = None
        try:
            import_jsonl(target, damaged)
        except ImportFailure as error:
            failure = error
        if failure is None:
            with BundleReader(target.directory, reference) as reader:
                assert reader.checkpoint() == checkpoint
        assert failure is not None, "omitted original row imported and granted historical permission"
        with pytest.raises((ValueError, OSError)):
            BundleReader(target.directory, reference)
    finally:
        target.close()


def test_export_refuses_missing_unprojected_original_row(tmp_path):
    from rrv2.storage.ownership import mutating
    from rrv2.storage.store import StoreWorker
    from test_historical_bundles import request, staged
    from test_replay_enrichment import state
    owner = StoreWorker(dict(directory=tmp_path / "source"))
    try:
        request(owner, dict(kind="event", record=dict(note="unprojected")))
        for number in (1, 2, 3):
            request(owner, state(number, origin=number == 1))
        job, _, _, _ = staged(owner)
        assert request(owner, dict(kind="history_install", job=job, root="export"))["status"] == "ok"
        with mutating(owner.store), owner.store.db:
            owner.store.db.execute("DELETE FROM events WHERE ordinal=1")
        assert request(owner, dict(kind="status", admission_loss=0, writer_loss=0))["completeness"] == "complete"
        with pytest.raises(ValueError, match="incomplete original portable prefix"):
            export(owner.store.directory, tmp_path / "missing.jsonl")
    finally:
        owner.store.close()


def test_existing_destination_rows_allow_nonmonotonic_local_ordinal_mapping(tmp_path):
    from test_replay_enrichment import state
    reference, checkpoint = capture(tmp_path / "source")
    path = export(tmp_path / "source", tmp_path / "source.jsonl")
    target = DurableStore(tmp_path / "target")
    try:
        target.commit(state(2))
        target.commit(dict(kind="event", record=dict(note="destination prefix")))
        import_jsonl(target, path)
        mapping = target.db.execute("SELECT ordinal,local FROM portable_records ORDER BY ordinal").fetchall()
        assert mapping == [(1, 3), (2, 4), (3, 1), (4, 5)]
        with BundleReader(target.directory, reference) as reader:
            assert len(reader.page(0)) == 3
            assert reader.checkpoint() == checkpoint
        again = export(target.directory, tmp_path / "again.jsonl")
        assert again.read_bytes() == path.read_bytes()
    finally:
        target.close()
