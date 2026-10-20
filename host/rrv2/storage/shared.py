from dataclasses import asdict
import hashlib
import os
import sqlite3

from rrv2.mapping.shared_values import PAGE_BYTES, SharedRevision, validate_membership
from rrv2.mapping.values import STATE_BYTES
from .codec import encode
from .store import DurableStore, HistoryReader, RESERVE, chunk, usage


class SharedStore(DurableStore):
    def __init__(self, directory, quota):
        super().__init__(directory, quota)
        self.scratch_bytes = 0
        self.db.execute("PRAGMA cache_spill=OFF")

    def reserve_scratch(self, requested):
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        available = max(0, self.quota - usage(self.directory) - RESERVE)
        granted = min(requested, available // 2) // 4096 * 4096
        if granted < 32768:
            raise OverflowError("workspace scratch quota")
        self.scratch_bytes = granted
        self.admit()
        return dict(status="ok", ordinal=0, inserted=False, scratch_bytes=granted)

    def admit(self, extra=0):
        checkpoint = self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if checkpoint[0]:
            raise OverflowError("workspace WAL is pinned")
        other = scratch = 0
        with os.scandir(self.directory) as files:
            for file in files:
                if not file.is_file(follow_symlinks=False):
                    continue
                try:
                    size = file.stat(follow_symlinks=False).st_size
                except FileNotFoundError:
                    continue
                if file.name == ".shared-build.sqlite":
                    scratch = size
                elif file.name not in ("capture.sqlite", "capture.sqlite-wal", "capture.sqlite-shm"):
                    other += size
        remaining = self.quota - other - max(scratch, self.scratch_bytes) - extra - 32768 - 32
        page_size = self.db.execute("PRAGMA page_size").fetchone()[0]
        pages = max(0, remaining // (2 * page_size + 24 + 16))
        current = self.db.execute("PRAGMA page_count").fetchone()[0]
        if pages < current:
            raise OverflowError("workspace SQLite quota")
        self.db.execute(f"PRAGMA max_page_count={pages}")

    def _write(self, raw):
        self.admit(len(chunk(raw)))
        return super()._write(raw)


def admit(store):
    if isinstance(store, SharedStore):
        store.admit()


def commit_page(store, members):
    validate_membership(members)
    admit(store)
    digest = hashlib.sha256(encode(members, PAGE_BYTES)).digest()
    store.db.execute("CREATE TABLE IF NOT EXISTS shared_membership "
                     "(digest BLOB PRIMARY KEY,chunk BLOB NOT NULL REFERENCES chunks(hash),"
                     "first_key BLOB NOT NULL,last_key BLOB NOT NULL,count INTEGER NOT NULL)")
    raw = encode(dict(kind="shared_membership", members=members), PAGE_BYTES + 128)
    store.boundary("before_file")
    chunk, path, size = store._write(raw)
    with store.db:
        store.db.execute("INSERT INTO chunks VALUES (?,?,?) ON CONFLICT(hash) "
                         "DO UPDATE SET path=excluded.path,bytes=excluded.bytes", (chunk, path, size))
        store.db.execute("INSERT INTO shared_membership VALUES (?,?,?,?,?) ON CONFLICT(digest) "
                         "DO UPDATE SET chunk=excluded.chunk,first_key=excluded.first_key,"
                         "last_key=excluded.last_key,count=excluded.count",
                         (digest, chunk, members[0][0], members[-1][0], len(members)))
        store.boundary("index")
        if usage(store.directory) > store.quota:
            raise OverflowError("workspace quota")
    store.boundary("commit")
    store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    store.boundary("receipt")
    return dict(status="ok", ordinal=0, inserted=False, digest=digest)


def membership_page(reader, expected):
    row = reader.db.execute(
        "SELECT c.hash,c.path,c.bytes FROM shared_membership m "
        "JOIN chunks c ON c.hash=m.chunk WHERE m.digest=?", (expected,)).fetchone()
    if row is None:
        raise ValueError("missing membership page")
    members = reader._read(*row).get("members")
    validate_membership(members)
    if hashlib.sha256(encode(members, PAGE_BYTES)).digest() != expected:
        raise ValueError("invalid membership page")
    return members


def membership_pages(reader, revision):
    last, count = b"", 0
    for expected in revision.membership_pages:
        members = membership_page(reader, expected)
        if members[0][0] <= last:
            raise ValueError("invalid membership page")
        last = members[-1][0]
        count += len(members)
        yield members
    if count != revision.membership_count:
        raise ValueError("incomplete membership")


def read_membership(directory, revision):
    with HistoryReader(directory) as reader:
        yield from membership_pages(reader, revision)


def read_membership_evidence(directory, revision):
    with HistoryReader(directory) as reader:
        last, count, ordered = b"", 0, True
        for expected in revision.membership_pages:
            try:
                members = membership_page(reader, expected)
            except (ValueError, TypeError, KeyError, OSError, sqlite3.Error):
                members = None
            if members is not None:
                ordered &= members[0][0] > last
                last = members[-1][0]
                count += len(members)
            yield members
        if not ordered or count != revision.membership_count:
            yield None


def commit_revision(store, value):
    revision = SharedRevision(**value)
    admit(store)
    with HistoryReader(store.directory) as reader:
        for _ in membership_pages(reader, revision):
            pass
    store.db.executescript("""
        CREATE TABLE IF NOT EXISTS shared_revisions (
            number BLOB PRIMARY KEY, digest BLOB UNIQUE NOT NULL,
            chunk BLOB NOT NULL REFERENCES chunks(hash));
        CREATE TABLE IF NOT EXISTS shared_head (
            id INTEGER PRIMARY KEY CHECK(id=1), workspace TEXT NOT NULL, number BLOB NOT NULL);
    """)
    number = revision.number.to_bytes(8, "big")
    previous = store.db.execute("SELECT workspace,number FROM shared_head").fetchone()
    inserted = True
    if previous and (previous[0] != revision.workspace or previous[1] >= number):
        retained = store.db.execute("SELECT digest FROM shared_revisions WHERE number=?", (number,)).fetchone()
        if not retained or retained[0] != revision.digest:
            return dict(status="conflict", ordinal=0, inserted=False)
        inserted = False
    raw = encode(dict(kind="shared_revision", revision=asdict(revision)), STATE_BYTES, 32768)
    if usage(store.directory) + len(raw) + RESERVE > store.quota:
        raise OverflowError("workspace quota")
    store.boundary("before_file")
    digest, path, size = store._write(raw)
    with store.db:
        store.db.execute("INSERT INTO chunks VALUES (?,?,?) ON CONFLICT(hash) "
                         "DO UPDATE SET path=excluded.path,bytes=excluded.bytes", (digest, path, size))
        if inserted:
            store.db.execute("INSERT INTO shared_revisions VALUES (?,?,?)", (number, revision.digest, digest))
        else:
            store.db.execute("UPDATE shared_revisions SET chunk=? WHERE number=?", (digest, number))
        store.boundary("manifest")
        if inserted:
            store.db.execute("INSERT INTO shared_head VALUES (1,?,?) ON CONFLICT(id) "
                             "DO UPDATE SET workspace=excluded.workspace,number=excluded.number",
                             (revision.workspace, number))
        store.boundary("index")
        if usage(store.directory) > store.quota:
            raise OverflowError("workspace quota")
    store.boundary("commit")
    store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    store.boundary("receipt")
    return dict(status="ok", ordinal=revision.number, inserted=inserted, digest=revision.digest)


def checked_revision(value, workspace, number, expected):
    if value.get("kind") != "shared_revision":
        raise ValueError("invalid shared revision kind")
    try:
        revision = SharedRevision(**value["revision"])
    except (KeyError, TypeError, IndexError) as error:
        raise ValueError("invalid shared revision record") from error
    if (revision.workspace != workspace or revision.number.to_bytes(8, "big") != number
            or revision.digest != expected):
        raise ValueError("shared revision identity mismatch")
    return revision


def read_revisions(directory, workspace):
    with HistoryReader(directory) as reader:
        try:
            head = reader.db.execute("SELECT workspace,number FROM shared_head").fetchone()
            if not head:
                return ()
            if head[0] != workspace:
                raise ValueError("workspace identity mismatch")
            rows = reader.db.execute(
                "SELECT r.number,r.digest,c.hash,c.path,c.bytes FROM shared_revisions r "
                "LEFT JOIN chunks c ON c.hash=r.chunk WHERE r.number<=? ORDER BY r.number DESC LIMIT 2",
                (head[1],))
        except sqlite3.OperationalError as error:
            if "no such table" in str(error):
                return ()
            raise
        result = []
        for number, expected, digest, path, size in rows:
            try:
                value = reader._read(digest, path, size)
                revision = checked_revision(value, workspace, number, expected)
                for _ in membership_pages(reader, revision):
                    pass
                result.append(revision)
            except (ValueError, OSError):
                continue
        if not result:
            raise ValueError("no checked shared revision")
        return tuple(result)
