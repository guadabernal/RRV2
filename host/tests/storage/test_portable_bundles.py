import asyncio
import base64
import hashlib
import json
import multiprocessing
import shutil
import sqlite3
import time
import zlib

import pytest

from rrv2.storage.accounting import Budget
from rrv2.storage.bundles import BundleReader, BundleRef
from rrv2.storage.codec import decode, encode
from rrv2.storage.interchange import ImportFailure, import_jsonl
from rrv2.storage.portable import FORMAT
from rrv2.storage.source_authority import SourceAuthority
from rrv2.storage.store import DurableStore, HistoryReader, StoreWorker
from test_historical_bundles import Pipeline, request, staged
from test_replay_enrichment import state


def capture(directory):
    owner = StoreWorker(dict(directory=directory))
    try:
        request(owner, dict(kind="event", record=dict(note="original ordinal gap")))
        for number in (1, 2, 3):
            assert request(owner, state(number, origin=number == 1))["status"] == "ok"
        job, _, _, checkpoint = staged(owner)
        receipt = request(owner, dict(kind="history_install", job=job, root="export"))
        assert receipt["status"] == "ok"
        reference = BundleRef.read(receipt["installed"])
        assert request(owner, dict(kind="status", admission_loss=0, writer_loss=0))["completeness"] == "complete"
        return reference, checkpoint["state"]
    finally:
        owner.store.close()


def export(directory, path, **kwargs):
    with HistoryReader(directory) as reader:
        reader.export_jsonl(path, **kwargs)
    return path


def rewrite(path, rows):
    body = b"".join((json.dumps(row, separators=(",", ":")) + "\n").encode() for row in rows[:-1])
    rows[-1]["count"] = len(rows) - 2
    rows[-1]["sha256"] = hashlib.sha256(body).hexdigest()
    path.write_bytes(body + (json.dumps(rows[-1], separators=(",", ":")) + "\n").encode())


def test_installed_bundle_roundtrip_reexport_reopen_and_original_ordinals(tmp_path):
    reference, checkpoint = capture(tmp_path / "source")
    path = export(tmp_path / "source", tmp_path / "original.jsonl")
    assert json.loads(path.read_text().splitlines()[0])["format"] == FORMAT
    with BundleReader(tmp_path / "source", reference) as reader:
        expected = reader.page(0)
    target = DurableStore(tmp_path / "target")
    target.commit(dict(kind="event", record=dict(note="destination row one")))
    target.commit(dict(kind="event", record=dict(note="destination row two")))
    destination = target.source
    try:
        assert import_jsonl(target, path) == reference.source_cut.source
        assert target.source == destination != reference.source_cut.source
        before = target.db.execute("SELECT source,key,count FROM source_evidence ORDER BY source,key").fetchall()
        assert import_jsonl(target, path) == reference.source_cut.source
        assert before == target.db.execute("SELECT source,key,count FROM source_evidence ORDER BY source,key").fetchall()
        mapping = target.db.execute("SELECT ordinal,local FROM portable_records ORDER BY ordinal").fetchall()
        assert mapping == [(1, 3), (2, 4), (3, 5), (4, 6)]
        with BundleReader(target.directory, reference) as reader:
            assert reader.page(0) == expected
            assert reader.checkpoint() == checkpoint
        again = export(target.directory, tmp_path / "again.jsonl")
        assert again.read_bytes() == path.read_bytes()
    finally:
        target.close()
    target = DurableStore(tmp_path / "target")
    try:
        with pytest.raises(ValueError, match="clean destination seal"):
            BundleReader(target.directory, reference)
        target.commit(dict(kind="status", admission_loss=0, writer_loss=0))
        with BundleReader(target.directory, reference) as reader:
            assert reader.page(0) == expected and reader.checkpoint() == checkpoint
    finally:
        target.close()
    shutil.copytree(tmp_path / "target", tmp_path / "copied")
    with BundleReader(tmp_path / "copied", reference) as reader:
        assert reader.page(0) == expected
    second = DurableStore(tmp_path / "second")
    try:
        import_jsonl(second, again)
        with BundleReader(second.directory, reference) as reader:
            assert reader.page(0) == expected and reader.checkpoint() == checkpoint
    finally:
        second.close()


def test_actual_spawned_writer_mapper_export_uses_only_durable_seal(tmp_path):
    async def run():
        pipeline = Pipeline(tmp_path / "source")
        try:
            await pipeline.start()
            status, _, _, reference = await pipeline.reconstruct()
            assert status == "ok"
            with pytest.raises(ValueError, match="durable seal"):
                export(pipeline.recorder.path, tmp_path / "active.jsonl")
            assert not (tmp_path / "active.jsonl").exists()
        finally:
            await pipeline.close()
        path = export(pipeline.recorder.path, tmp_path / "sealed.jsonl")
        target = DurableStore(tmp_path / "target")
        try:
            import_jsonl(target, path)
            with BundleReader(target.directory, reference) as reader:
                assert [row["observation"]["pose"][0] for row in reader.page(0)] == pytest.approx([0, .1, .2])
        finally:
            target.close()
    asyncio.run(run())


@pytest.mark.parametrize("damage", ["header", "closure", "page", "checkpoint", "footer", "page_hash", "checkpoint_hash", "ordinal", "seal", "trailing"])
def test_invalid_portable_import_never_grants_bundle(tmp_path, damage):
    reference, _ = capture(tmp_path / "source")
    path = export(tmp_path / "source", tmp_path / "good.jsonl")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    if damage in ("header", "footer"):
        rows.pop(0 if damage == "header" else -1)
    elif damage in ("closure", "page", "checkpoint"):
        rows.pop(next(index for index, row in enumerate(rows) if
                      ("bundles" in row if damage == "closure" else row.get("kind") == damage)))
    elif damage in ("page_hash", "checkpoint_hash"):
        row = next(row for row in rows if row.get("kind") == damage.removesuffix("_hash"))
        raw = bytearray(base64.b64decode(row["chunk_base64"]))
        raw[-1] ^= 1
        row["chunk_base64"] = base64.b64encode(raw).decode("ascii")
    elif damage == "ordinal":
        next(row for row in rows if row.get("ordinal") == "2")["ordinal"] = "20"
    elif damage == "seal":
        seal = decode(bytes.fromhex(rows[-2]["seal_hex"]))
        seal["cut"]["epoch"] = "e" * 32
        rows[-2]["seal_hex"] = encode(seal).hex()
    else:
        rows.append(dict(unexpected=True))
    bad = tmp_path / "bad.jsonl"
    if damage not in ("header", "footer", "trailing"):
        rewrite(bad, rows)
    else:
        bad.write_text("".join(json.dumps(row) + "\n" for row in rows))
    target = DurableStore(tmp_path / "target")
    try:
        with pytest.raises(ImportFailure):
            import_jsonl(target, bad)
        with pytest.raises((ValueError, OSError, sqlite3.Error)):
            BundleReader(target.directory, reference)
        target.commit(dict(kind="status", admission_loss=0, writer_loss=0))
        assert target.coverage()["state"] == "open"
    finally:
        target.close()


def test_same_capture_divergence_and_local_mutation_revoke_import(tmp_path):
    reference, _ = capture(tmp_path / "source")
    path = export(tmp_path / "source", tmp_path / "good.jsonl")
    target = DurableStore(tmp_path / "target")
    try:
        import_jsonl(target, path)
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        raw = next(row for row in rows if row.get("ordinal") == "1")
        value = decode(bytes.fromhex(raw["value_hex"]))
        value["record"]["note"] = "divergent capture"
        raw["value_hex"] = encode(value).hex()
        bad = tmp_path / "divergent.jsonl"
        rewrite(bad, rows)
        with pytest.raises(ImportFailure, match="conflict"):
            import_jsonl(target, bad)
        with pytest.raises(ValueError):
            BundleReader(target.directory, reference)
    finally:
        target.close()
    target = DurableStore(tmp_path / "changed")
    try:
        import_jsonl(target, path)
        target.commit(state(4))
        target.commit(dict(kind="status", admission_loss=0, writer_loss=0))
        with pytest.raises(ValueError, match="installation changed"):
            BundleReader(target.directory, reference)
    finally:
        target.close()


def crashed_import(directory, path, stage):
    target = DurableStore(directory, fault=stage)
    import_jsonl(target, path)


@pytest.mark.parametrize("stage", ["portable_install", "portable_installed"])
def test_import_crash_boundaries_and_recovery(tmp_path, stage):
    reference, checkpoint = capture(tmp_path / "source")
    path = export(tmp_path / "source", tmp_path / "good.jsonl")
    process = multiprocessing.get_context("spawn").Process(
        target=crashed_import, args=(tmp_path / "target", path, stage))
    process.start()
    process.join(5)
    assert process.exitcode == 73
    if stage == "portable_installed":
        with BundleReader(tmp_path / "target", reference) as reader:
            assert reader.checkpoint() == checkpoint
    else:
        with pytest.raises(ValueError, match="incomplete"):
            BundleReader(tmp_path / "target", reference)
    target = DurableStore(tmp_path / "target")
    try:
        import_jsonl(target, path)
        with BundleReader(tmp_path / "target", reference) as reader:
            assert reader.checkpoint() == checkpoint
    finally:
        target.close()


def test_imported_source_authority_proves_destination_and_original_cut(tmp_path):
    reference, _ = capture(tmp_path / "source")
    path = export(tmp_path / "source", tmp_path / "good.jsonl")
    target = DurableStore(tmp_path / "target")
    try:
        target.commit(dict(kind="event", record=dict(note="destination prefix")))
        import_jsonl(target, path)
        dependency = dict(directory=str(target.directory), capture=target.source, storage=target.storage,
                          bundles=(reference.value(),))
    finally:
        target.close()
    operation = object()
    proof = SourceAuthority.for_reference(operation, dependency, reference, time.monotonic() + 5)
    try:
        for _ in range(128):
            budget = Budget()
            proof.advance(operation, budget)
            assert budget.used <= 32
            assert proof.db is None or not proof.db.in_transaction
            if proof.state in ("complete", "refused_draining"):
                break
        assert proof.state == "complete", proof.error
        fact, refs = proof.sources[0]
        assert fact.capture == dependency["capture"] != refs[0].source_cut.source
        assert fact.through != refs[0].source_cut.through
        proof.consume(operation, lambda: True)
    finally:
        proof.cancel()
        for _ in range(8):
            if proof.drain(Budget()) == "closed":
                break
        assert proof.state == "closed" and not proof.locks and proof.db is None


def test_exact_installed_chunk_hashes_survive_different_compressor(tmp_path, monkeypatch):
    from rrv2.storage import store
    original = store.chunk
    def alternate(raw):
        compressed = zlib.compress(raw, 0)
        return store.HEADER.pack(store.MAGIC, 1, len(raw), len(compressed), hashlib.sha256(raw).digest()) + compressed
    monkeypatch.setattr(store, "chunk", alternate)
    reference, checkpoint = capture(tmp_path / "source")
    monkeypatch.setattr(store, "chunk", original)
    with BundleReader(tmp_path / "source", reference) as reader:
        expected = {name: (tmp_path / "source" / name).read_bytes() for name in
                    ["history-descriptor-" + reference.digest.hex() + ".chunk",
                     "history-checkpoint-" + reader.value["checkpoint"].hex() + ".chunk",
                     *("history-page-" + digest.hex() + ".chunk" for digest in reader.value["pages"])]}
    assert all(original(store.unchunk(raw)) != raw for raw in expected.values())
    path = export(tmp_path / "source", tmp_path / "different.jsonl")
    target = DurableStore(tmp_path / "target")
    try:
        import_jsonl(target, path)
        assert all((target.directory / name).read_bytes() == raw for name, raw in expected.items())
        with BundleReader(target.directory, reference) as reader:
            assert reader.checkpoint() == checkpoint
        assert export(target.directory, tmp_path / "again.jsonl").read_bytes() == path.read_bytes()
    finally:
        target.close()
