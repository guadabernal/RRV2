"""Shared revisions committed by the existing sole durable writer."""
from dataclasses import asdict
import hashlib
import sqlite3

from rrv2.mapping.shared_values import PAGE_BYTES, SharedRevision, validate_membership
from rrv2.mapping.values import STATE_BYTES
from .codec import encode
from .store import HistoryReader, RESERVE, usage


def commit_page(store, members):
    validate_membership(members)
    digest = hashlib.sha256(encode(members, PAGE_BYTES)).digest()
    store.db.execute("CREATE TABLE IF NOT EXISTS shared_membership "
                     "(digest BLOB PRIMARY KEY,chunk BLOB NOT NULL REFERENCES chunks(hash),"
                     "first_key BLOB NOT NULL,last_key BLOB NOT NULL,count INTEGER NOT NULL)")
    raw = encode(dict(kind="shared_membership", members=members), PAGE_BYTES + 128)
    chunk, path, size = store._write(raw)
    with store.db:
        store.db.execute("INSERT OR IGNORE INTO chunks VALUES (?,?,?)", (chunk, path, size))
        store.db.execute("INSERT OR IGNORE INTO shared_membership VALUES (?,?,?,?,?)",
                         (digest, chunk, members[0][0], members[-1][0], len(members)))
        if usage(store.directory) > store.quota:
            raise OverflowError("workspace quota")
    return dict(status="ok", ordinal=0, inserted=False, digest=digest)


def membership_pages(reader, revision):
    last, count = b"", 0
    for expected in revision.membership_pages:
        row = reader.db.execute(
            "SELECT c.hash,c.path,c.bytes FROM shared_membership m "
            "JOIN chunks c ON c.hash=m.chunk WHERE m.digest=?", (expected,)).fetchone()
        if row is None:
            raise ValueError("missing membership page")
        members = reader._read(*row)["members"]
        validate_membership(members)
        if hashlib.sha256(encode(members, PAGE_BYTES)).digest() != expected or members[0][0] <= last:
            raise ValueError("invalid membership page")
        last = members[-1][0]
        count += len(members)
        yield members
    if count != revision.membership_count:
        raise ValueError("incomplete membership")


def read_membership(directory, revision):
    with HistoryReader(directory) as reader:
        yield from membership_pages(reader, revision)


def commit_revision(store, value):
    revision = SharedRevision(**value)
    last, count = b"", 0
    for page in revision.membership_pages:
        row = store.db.execute("SELECT first_key,last_key,count FROM shared_membership "
                               "WHERE digest=?", (page,)).fetchone()
        if row is None or row[0] <= last:
            raise ValueError("missing or unordered membership")
        last, count = row[1], count + row[2]
    if count != revision.membership_count:
        raise ValueError("incomplete membership")
    store.db.executescript("""
        CREATE TABLE IF NOT EXISTS shared_revisions (
            number BLOB PRIMARY KEY, digest BLOB UNIQUE NOT NULL,
            chunk BLOB NOT NULL REFERENCES chunks(hash));
        CREATE TABLE IF NOT EXISTS shared_head (
            id INTEGER PRIMARY KEY CHECK(id=1), workspace TEXT NOT NULL, number BLOB NOT NULL);
    """)
    number = revision.number.to_bytes(8, "big")
    previous = store.db.execute("SELECT workspace,number FROM shared_head").fetchone()
    if previous and (previous[0] != revision.workspace or previous[1] >= number):
        retained = store.db.execute("SELECT digest FROM shared_revisions WHERE number=?", (number,)).fetchone()
        if retained and retained[0] == revision.digest:
            return dict(status="ok", ordinal=revision.number, inserted=False, digest=revision.digest)
        return dict(status="conflict", ordinal=0, inserted=False)
    raw = encode(dict(kind="shared_revision", revision=asdict(revision)), STATE_BYTES, 32768)
    if usage(store.directory) + len(raw) + RESERVE > store.quota:
        raise OverflowError("workspace quota")
    store.boundary("before_file")
    digest, path, size = store._write(raw)
    with store.db:
        store.db.execute("INSERT OR IGNORE INTO chunks VALUES (?,?,?)", (digest, path, size))
        store.db.execute("INSERT INTO shared_revisions VALUES (?,?,?)", (number, revision.digest, digest))
        store.boundary("manifest")
        store.db.execute("INSERT INTO shared_head VALUES (1,?,?) ON CONFLICT(id) "
                         "DO UPDATE SET workspace=excluded.workspace,number=excluded.number",
                         (revision.workspace, number))
        store.boundary("index")
        if usage(store.directory) > store.quota:
            raise OverflowError("workspace quota")
    store.boundary("commit")
    store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    store.boundary("receipt")
    return dict(status="ok", ordinal=revision.number, inserted=True, digest=revision.digest)


def read_revisions(directory, workspace):
    with HistoryReader(directory) as reader:
        try:
            head = reader.db.execute("SELECT workspace,number FROM shared_head").fetchone()
            if not head:
                return ()
            if head[0] != workspace:
                raise ValueError("workspace identity mismatch")
            rows = reader.db.execute(
                "SELECT r.digest,c.hash,c.path,c.bytes FROM shared_revisions r "
                "JOIN chunks c ON c.hash=r.chunk WHERE r.number<=? ORDER BY r.number DESC LIMIT 2",
                (head[1],))
        except sqlite3.OperationalError as error:
            if "no such table" in str(error):
                return ()
            raise
        result = []
        for expected, digest, path, size in rows:
            try:
                value = reader._read(digest, path, size)
                revision = SharedRevision(**value["revision"])
                if revision.digest != expected:
                    raise ValueError("shared revision digest mismatch")
                for _ in membership_pages(reader, revision):
                    pass
                result.append(revision)
            except (ValueError, OSError):
                continue
        if not result:
            raise ValueError("no checked shared revision")
        return tuple(result)
