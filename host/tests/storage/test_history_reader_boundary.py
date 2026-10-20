import hashlib
from pathlib import Path
import sqlite3

import pytest

from rrv2.mapping.values import STATE_BYTES
from rrv2.storage.codec import encode
from rrv2.storage.store import DurableStore, HEADER, HistoryReader, MAGIC, chunk


def stored_chunk(directory, raw):
    store = DurableStore(directory)
    try:
        store.commit(dict(kind="event", record={}))
        digest = hashlib.sha256(raw).digest()
        name = "reader-boundary.chunk"
        (directory / name).write_bytes(raw)
        with store.db:
            store.db.execute("INSERT INTO chunks VALUES (?,?,?)", (digest, name, len(raw)))
            store.db.execute("UPDATE events SET chunk=?", (digest,))
        return digest, name, len(raw)
    finally:
        store.close()


@pytest.mark.parametrize("field,value", [
    *(("bytes", size) for size in (-2, -1, 0, HEADER.size - 1,
                                  STATE_BYTES + HEADER.size + 4097, 1.5, "invalid", b"invalid")),
    ("path", b"invalid"),
])
def test_invalid_stored_metadata_fails_before_open(tmp_path, monkeypatch, field, value):
    stored_chunk(tmp_path, chunk(encode({})))
    with sqlite3.connect(tmp_path / "capture.sqlite") as db:
        db.execute(f"UPDATE chunks SET {field}=?", (value,))
    with HistoryReader(tmp_path) as reader:
        opened = []
        open_file = Path.open

        def observed_open(path, *args, **kwargs):
            opened.append(path)
            return open_file(path, *args, **kwargs)

        monkeypatch.setattr(Path, "open", observed_open)
        assert list(reader.events()) == []
        assert reader.losses == [(1, "missing_or_corrupt_chunk")]
        assert opened == []


@pytest.mark.parametrize("size", [HEADER.size, STATE_BYTES + HEADER.size + 4096])
def test_finite_size_endpoints_reach_bounded_file_read(tmp_path, monkeypatch, size):
    row = stored_chunk(tmp_path, chunk(encode({})))
    reads = []
    open_file = Path.open

    class File:
        def __enter__(self):
            self.stream = open_file(tmp_path / row[1], "rb")
            return self

        def read(self, count):
            reads.append(count)
            return self.stream.read(count)

        def __exit__(self, *_):
            self.stream.close()

    monkeypatch.setattr(Path, "open", lambda *_: File())
    with HistoryReader(tmp_path) as reader:
        with pytest.raises(ValueError, match="corrupt chunk file"):
            reader._read(row[0], row[1], size)
    assert reads == [size + 1]


@pytest.mark.parametrize("value", [{}, {"body": bytes(STATE_BYTES - 19)}],
                         ids=["empty_dictionary", "maximum_payload"])
def test_smallest_dictionary_and_maximum_payload_round_trip(tmp_path, value):
    raw = encode(value, STATE_BYTES, 32768)
    assert len(raw) in (5, STATE_BYTES)
    stored_chunk(tmp_path, chunk(raw))
    with HistoryReader(tmp_path) as reader:
        assert list(reader.events()) == [(1, value)]
        assert not reader.losses


@pytest.mark.parametrize("raw", [
    HEADER.pack(MAGIC, 1, 1, 12, hashlib.sha256(b"x").digest()) + b"invalid-zlib",
    chunk(b"x")[:-1] + b"\x00",
    chunk(encode(None)),
    chunk(encode(())),
    chunk(b"s\x00\x00\x00\x01\xff"),
], ids=["zlib_header", "zlib_checksum", "null", "tuple", "utf8"])
def test_invalid_chunk_is_one_value_error_and_recorded_loss(tmp_path, raw):
    row = stored_chunk(tmp_path, raw)
    with HistoryReader(tmp_path) as reader:
        with pytest.raises(ValueError):
            reader._read(*row)
        assert list(reader.events()) == []
        assert reader.losses == [(1, "missing_or_corrupt_chunk")]
