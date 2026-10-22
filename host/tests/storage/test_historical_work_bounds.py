from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import sqlite3

from rrv2.storage.codec import decode, encode
from rrv2.storage.coverage import HISTORY_REQUESTS
from rrv2.storage.shared import SharedStore, commit_page, commit_revision, read_revisions
from rrv2.storage.store import SHARED_REQUESTS, StoreWorker
from test_historical_bundle_inventory import collect, install, seed
from test_historical_bundles import request
from test_shared_commit import members, revision
from test_shared_publication_lifecycle import revision as empty_revision


class Work:
    def __init__(self, monkeypatch, *, source_io=False):
        self.active = False
        self.events, self.requests = [], []
        work = self
        connect = sqlite3.connect

        class Cursor(sqlite3.Cursor):
            def execute(self, sql, parameters=()):
                self.sql = " ".join(sql.lower().split())
                self.observed_rows = False
                before = self.connection.total_changes
                result = super().execute(sql, parameters)
                changed = self.connection.total_changes - before
                work.add("application mutations including triggers: " + self.sql, changed)
                if self.rowcount > 0 and self.sql.startswith(("insert", "delete")):
                    if any(name in self.sql.split()[:5] for name in
                           ("historical_pages", "shared_attempts", "shared_attempt_edges")):
                        work.add("indexed trigger lookup", self.rowcount)
                if self.sql.startswith("pragma") and any(name in self.sql for name in
                        ("wal_checkpoint", "page_size", "page_count", "cache_spill")):
                    work.add("SQLite checkpoint or allocation probe", 1)
                if source_io and (self.sql == "pragma data_version" or self.sql == "begin"):
                    work.add("source version or transaction boundary", 1)
                return result

            def rows(self, rows):
                if self.sql.startswith("select"):
                    work.add("indexed row or empty probe: " + self.sql, max(1, len(rows)))
                    self.observed_rows = True
                return rows

            def fetchone(self):
                row = super().fetchone()
                self.rows(() if row is None else (row,))
                return row

            def fetchall(self):
                return self.rows(super().fetchall())

            def __next__(self):
                try:
                    row = super().__next__()
                except StopIteration:
                    if not self.observed_rows:
                        self.rows(())
                    raise
                self.rows((row,))
                return row

        class Connection(sqlite3.Connection):
            def close(self):
                if source_io:
                    work.add("SQLite connection close", 1)
                return super().close()

            def rollback(self):
                if source_io:
                    work.add("source transaction end", 1)
                return super().rollback()

            def cursor(self, *args, **kwargs):
                return super().cursor(factory=Cursor)

            def execute(self, sql, parameters=()):
                return self.cursor().execute(sql, parameters)

            def executemany(self, sql, rows):
                cursor = self.cursor()
                for row in rows:
                    cursor.execute(sql, row)
                return cursor

            def executescript(self, sql):
                before = self.total_changes
                result = super().executescript(sql)
                work.add("schema's application scalar initialization", self.total_changes - before)
                return result

        def connection(*args, **kwargs):
            work.add("SQLite connection", 1)
            return connect(*args, **dict(kwargs, factory=Connection))

        monkeypatch.setattr(sqlite3, "connect", connection)
        if source_io:
            import fcntl
            source_fds = set()
            opened, closed, flock = os.open, os.close, fcntl.flock

            def source_open(path, *args, **kwargs):
                tracked = True
                if tracked:
                    work.add("source descriptor open attempt", 1)
                fd = opened(path, *args, **kwargs)
                if tracked:
                    source_fds.add(fd)
                return fd

            def source_close(fd):
                if fd in source_fds:
                    work.add("source descriptor close", 1)
                    source_fds.remove(fd)
                return closed(fd)

            def source_lock(fd, flags):
                if fd in source_fds:
                    work.add("file lock or unlock", 1)
                return flock(fd, flags)

            monkeypatch.setattr(os, "open", source_open)
            monkeypatch.setattr(os, "close", source_close)
            monkeypatch.setattr(fcntl, "flock", source_lock)
        for owner, name, label in (
            (Path, "stat", "file or directory probe"), (Path, "open", "bounded file read or write"),
            (Path, "unlink", "file unlink attempt"), (Path, "mkdir", "directory creation attempt"),
            (os, "replace", "file rename"), (os, "fsync", "file or directory durability"),
            (os, "access", "file access probe"),
            (os, "fstat", "open file size probe"), (os, "write", "lock file initialization"),
            (os, "statvfs", "physical headroom probe"),
        ):
            original = getattr(owner, name)
            def observed(*args, _original=original, _label=label, **kwargs):
                work.add(_label, 1)
                return _original(*args, **kwargs)
            monkeypatch.setattr(owner, name, observed)
        from rrv2.storage.bundles import InventoryLock
        lock = InventoryLock.__init__
        def acquired(value, *args, **kwargs):
            if not source_io:
                work.add("inventory lock acquisition", 1)
            return lock(value, *args, **kwargs)
        monkeypatch.setattr(InventoryLock, "__init__", acquired)
        scandir = os.scandir

        class Entry:
            def __init__(self, entry):
                self.entry = entry

            def __getattr__(self, name):
                return getattr(self.entry, name)

            def is_file(self, **kwargs):
                work.add("directory entry type probe", 1)
                return self.entry.is_file(**kwargs)

            def stat(self, **kwargs):
                work.add("directory entry size probe", 1)
                return self.entry.stat(**kwargs)

        class Entries:
            def __init__(self, path):
                work.add("open directory enumeration", 1)
                self.iterator = scandir(path)

            def __iter__(self):
                return self

            def __next__(self):
                work.add("directory entry or completion", 1)
                return Entry(next(self.iterator))

            def close(self):
                self.iterator.close()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.close()

        monkeypatch.setattr(os, "scandir", Entries)
        call = StoreWorker.__call__
        def requested(owner, raw):
            kind = decode(raw, 4 * 1024 * 1024, 32768)["kind"]
            if kind not in HISTORY_REQUESTS + SHARED_REQUESTS:
                return call(owner, raw)
            return work.run(kind, lambda: call(owner, raw))
        monkeypatch.setattr(StoreWorker, "__call__", requested)

    def add(self, reason, amount):
        if self.active and amount:
            self.events.append((reason, amount))

    def run(self, kind, action):
        self.events, self.active = [], True
        try:
            result = action()
            self.add("receipt", 1)
        finally:
            self.active = False
            self.requests.append(dict(kind=kind, total=sum(n for _, n in self.events), events=self.events))
        assert self.requests[-1]["total"] <= 32, self.requests[-1]
        return result

    def save(self, path):
        path.write_text(json.dumps(self.requests, indent=2) + "\n")


def test_actual_storage_lifecycle_obeys_independent_work_observer(tmp_path, monkeypatch):
    work = Work(monkeypatch)
    owner = StoreWorker(dict(directory=tmp_path / "capture"))
    try:
        seed(owner)
        reference, prefix, _, _ = install(owner, "selection")
        directory = str(tmp_path / "workspace")
        for _ in range(64):
            receipt = request(owner, dict(kind="shared_reconcile", directory=directory))
            assert receipt["status"] == "ok"
            if not receipt["progress"]:
                break
        else:
            raise AssertionError("bounded workspace initialization did not finish")
        assert request(owner, dict(kind="shared_budget", directory=directory,
                                   scratch_bytes=1024 * 1024))["status"] == "ok"
        scratch = owner.shared.directory / ".shared-build.sqlite"

        def reconcile_footprint():
            for _ in range(64):
                receipt = request(owner, dict(kind="shared_reconcile", directory=directory))
                assert receipt["status"] == "ok"
                account = owner.shared.footprint
                if not account.migration and account.version == account.stamp():
                    return
            raise AssertionError("bounded scratch reconciliation did not finish")

        scratch.write_bytes(bytes(4096))
        page = dict(kind="shared_membership", directory=directory, members=members())
        refreshing = request(owner, page)
        assert refreshing['status'] == 'ok' and refreshing['progress'] and 'digest' not in refreshing
        assert owner.shared.db.execute("SELECT 1 FROM sqlite_master WHERE name='shared_membership'").fetchone() is None
        reconcile_footprint()
        prepared = request(owner, page)
        assert prepared["status"] == "ok" and prepared["progress"] and "digest" not in prepared
        assert owner.shared.db.execute("SELECT count(*) FROM shared_membership").fetchone() == (0,)
        for _ in range(4):
            stored = request(owner, page)
            assert stored['status'] == 'ok'
            if not stored.get('progress'):
                break
            assert 'digest' not in stored
            assert owner.shared.db.execute('SELECT count(*) FROM shared_membership').fetchone() == (0,)
        assert stored["status"] == "ok" and "digest" in stored and not stored.get("progress")
        scratch.unlink()
        import uuid
        dependencies = (dict(directory=str(owner.store.directory.resolve()), storage=owner.store.storage,
                             capture=owner.store.source, bundles=(reference.value(),)),)
        prepare = dict(kind="shared_prepare", directory=directory,
            attempt=uuid.uuid4().hex, dependencies=dependencies)
        refreshing = decode(owner(encode(dict(prepare, ticket=owner.last_ticket + 1))))
        assert refreshing["status"] == "ok" and refreshing["progress"]
        assert "publication" not in refreshing
        assert owner.shared.db.execute("SELECT count(*) FROM shared_attempts").fetchone() == (0,)
        reconcile_footprint()
        publication = request(owner, prepare)["publication"]
        assert request(owner, dict(kind="shared_pin", directory=directory, publication=publication,
                                   slot=0, prefix=prefix))["pinned"] == 0
        for number in (1, 2, 3):
            receipt = request(owner, dict(kind="shared_revision", directory=directory,
                revision=asdict(empty_revision(owner, number)), publication=publication if number == 1 else None,
                prefixes=(prefix,) if number == 1 else ()))
            assert receipt["status"] == "ok" and receipt["ordinal"] == number
        for _ in range(64):
            receipt = request(owner, dict(kind="shared_reconcile", directory=directory))
            assert receipt["status"] == "ok"
            if not receipt["progress"]:
                break
        assert owner.shared.db.execute("SELECT count(*) FROM shared_attempts").fetchone() == (0,)
        assert request(owner, dict(kind="history_release", root="selection", digest=reference.digest))["status"] == "ok"
        collect(owner)
        assert owner.store.db.execute("SELECT count(*) FROM historical_files").fetchone() == (0,)
        plans = []
        for sql, args in (
            ("SELECT digest FROM historical_bundles WHERE digest>? ORDER BY digest LIMIT 1", (b"",)),
            ("SELECT digest FROM historical_locks WHERE digest>? ORDER BY digest LIMIT 1", (b"",)),
            ("SELECT hash FROM historical_files WHERE hash>? ORDER BY hash LIMIT 1", (b"",)),
            ("SELECT slot FROM historical_pages WHERE owner=? AND slot>? ORDER BY slot LIMIT 1", ("x", 0)),
            ("SELECT id FROM historical_jobs WHERE state IN ('cancelled','retired','duplicate') LIMIT 1", ()),
            ("SELECT hash FROM historical_files WHERE refs=0 LIMIT 1", ()),
            ("SELECT token FROM historical_roots WHERE digest=? LIMIT 1", (b"x",)),
            ("SELECT token FROM historical_shared_pins WHERE installation=? LIMIT 1", (b"x",)),
            ("SELECT name FROM quota_reservations WHERE name>? ORDER BY name LIMIT 1", ("",)),
            ("SELECT p.digest,f.bytes FROM historical_pages p JOIN historical_files f "
             "ON f.hash=p.digest WHERE p.owner=? AND p.slot=? AND f.state='ready'", ("x", 0)),
        ):
            plan = tuple(row[3] for row in owner.store.db.execute("EXPLAIN QUERY PLAN " + sql, args))
            assert any("SEARCH" in row for row in plan) and all("TEMP B-TREE" not in row for row in plan)
            plans.append((sql, plan))
        for sql, args in (
            ("SELECT id FROM shared_attempts WHERE id>? ORDER BY id LIMIT 1", ("",)),
            ("SELECT installation FROM shared_attempts WHERE state IN ('retired','abandoned') LIMIT 1", ()),
            ("SELECT slot FROM shared_attempt_edges WHERE attempt=? LIMIT 1", ("x",)),
            ("SELECT number FROM shared_publication_roots WHERE number<? ORDER BY number LIMIT 1", (b"x",)),
            ("SELECT c.edges FROM shared_edge_counts c JOIN shared_inventory i "
             "ON i.id=1 AND i.ready=1 AND c.generation=i.generation WHERE c.attempt=?", ("x",)),
        ):
            plan = tuple(row[3] for row in owner.shared.db.execute("EXPLAIN QUERY PLAN " + sql, args))
            assert any("SEARCH" in row for row in plan) and all("SCAN " not in row and "TEMP B-TREE" not in row for row in plan)
            plans.append((sql, plan))
        (tmp_path / "query-plans.json").write_text(json.dumps(plans, indent=2) + "\n")
    finally:
        work.save(tmp_path / "observed-work.json")
        if owner.shared is not None:
            owner.shared.close()
        owner.store.close()


def test_large_direct_revision_progress_has_no_partial_authority(tmp_path, monkeypatch):
    work = Work(monkeypatch)
    store = SharedStore(tmp_path / "workspace", 1024**3)
    try:
        pages = tuple(commit_page(store, members(number.to_bytes(3, "big")))["digest"] for number in range(40))
        candidate = replace(revision(pages[0]), membership_pages=pages, membership_count=40)
        progress = 0
        committed = None
        for _ in range(56):
            receipt = work.run("direct_revision", lambda: commit_revision(store, asdict(candidate)))
            assert receipt["status"] == "ok"
            if not receipt.get("progress"):
                break
            progress += 1
            if receipt.get('committed'):
                committed = {key: value for key, value in receipt.items() if key != 'progress'}
                assert read_revisions(store.directory, 'study') == (candidate,)
            else:
                assert receipt == dict(status="ok", ordinal=0, inserted=False, progress=True)
                assert read_revisions(store.directory, "study") == ()
        assert progress > 1
        assert committed is not None and receipt == committed
        assert receipt['status'] == 'ok' and receipt['ordinal'] == 1 and receipt['inserted']
        assert receipt['committed'] and receipt['digest'] == candidate.digest
        assert not receipt.get('progress')
        assert read_revisions(store.directory, "study") == (candidate,)
    finally:
        work.save(tmp_path / "observed-direct-work.json")
        store.close()
