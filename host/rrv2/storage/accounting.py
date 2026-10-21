"""Sole-writer physical quota and bounded inventory work."""
from contextlib import contextmanager
import os
import sqlite3
import stat

FIXED = ("capture.sqlite", "capture.sqlite-wal", "capture.sqlite-shm", ".shared-build.sqlite")
WORK = 32


class Budget:
    def __init__(self, terminal=2):
        self.used = 0
        self.events = []
        self.terminal = terminal

    @property
    def remaining(self):
        return WORK - self.used - self.terminal

    def take(self, count, reason):
        self.require(count)
        self.used += count
        self.events.append((reason, count))

    def require(self, count):
        if count < 0 or count > self.remaining:
            raise OverflowError("historical request work full")

    def receipt(self):
        if self.used + self.terminal > WORK:
            raise OverflowError("historical request work full")
        self.used += self.terminal
        self.events.append(("coverage and receipt" if self.terminal == 2 else "receipt", self.terminal))
        self.terminal = 0


def regular(path):
    try:
        value = path.stat(follow_symlinks=False)
    except FileNotFoundError:
        return None
    return value if stat.S_ISREG(value.st_mode) else None


class Footprint:
    def _state(self, store):
        self.store, self.db = store, store.db
        self.iterator = None
        self.version = self.fixed = None
        self.fixed_sizes = (0, 0, 0, 0)
        self.last_reserved = 0
        self.physical = self.credit = 0
        self.scan_total = self.scan_credit = 0
        self.scan_version = None
        self.cursor = ""
        self.phase = None
        self.invalid_history = False
        self.migration = False
        self.migration_cursor = b""

    @classmethod
    def unopened(cls, store):
        value = cls.__new__(cls)
        value._state(store)
        return value

    def __init__(self, store, *, initial=None):
        self._state(store)
        self.spend(4, "quota schema probes, scalar initialization and readiness")
        if initial is not None:
            self.version, self.fixed = initial.version, initial.fixed
            self.physical, self.credit = initial.physical, initial.credit
            self.invalid_history = initial.invalid_history
        existed = self.db.execute("SELECT 1 FROM sqlite_master WHERE name='quota_reservations'").fetchone()
        history = self.db.execute("SELECT 1 FROM sqlite_master WHERE name='historical_files'").fetchone()
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS quota_accounting (id INTEGER PRIMARY KEY CHECK(id=1),reserved INTEGER NOT NULL,ready INTEGER NOT NULL);
            INSERT OR IGNORE INTO quota_accounting VALUES (1,0,1);
            CREATE TABLE IF NOT EXISTS quota_reservations (name TEXT PRIMARY KEY,bytes INTEGER NOT NULL);
            CREATE TRIGGER IF NOT EXISTS quota_reserve AFTER INSERT ON quota_reservations BEGIN
                UPDATE quota_accounting SET reserved=reserved+NEW.bytes WHERE id=1; END;
            CREATE TRIGGER IF NOT EXISTS quota_release AFTER DELETE ON quota_reservations BEGIN
                UPDATE quota_accounting SET reserved=reserved-OLD.bytes WHERE id=1; END;
        """)
        if history and not existed:
            self.spend(1, "invalidate legacy reservation certificate")
            with self.db:
                self.db.execute("UPDATE quota_accounting SET ready=0 WHERE id=1")
        self.migration = "files" if not self.db.execute("SELECT ready FROM quota_accounting WHERE id=1").fetchone()[0] else False
        if initial is not None and self.reserved():
            self.version = None
        elif not self.migration and initial is None:
            self.measure()

    def spend(self, count, reason):
        if self.store.budget is not None:
            self.store.budget.take(count, reason)

    def stamp(self):
        value = self.store.directory.stat()
        return value.st_dev, value.st_ino, value.st_mtime_ns, value.st_ctime_ns

    def probes(self):
        self.spend(4, "fixed files")
        values = tuple(regular(self.store.directory / name) for name in FIXED)
        identities = tuple(None if value is None else (value.st_dev, value.st_ino) for value in values)
        sizes = tuple(0 if value is None else value.st_size for value in values)
        self.fixed_sizes = sizes
        return identities, sizes

    def namespace(self):
        self.spend(1, "directory version")
        current = self.stamp()
        if self.version == current:
            return True
        if self.version is None:
            return False
        self.invalidate()
        return False

    def invalidate(self):
        self.close_scan()
        self.version = None

    def close_scan(self):
        if self.iterator is not None:
            self.iterator.close()
        self.iterator = None
        self.phase = None
        self.cursor = ""

    def known_history(self, name):
        if not name.startswith("history-") or name == "history-inventory.lock":
            return True
        if self.db is None:
            return False
        base = name.removesuffix(".tmp")
        try:
            if base.endswith(".lock"):
                if base != name:
                    return False
                digest = bytes.fromhex(base[8:-5])
                return self.db.execute("SELECT 1 FROM historical_locks WHERE digest=?", (digest,)).fetchone() is not None
            kind, encoded = base[8:-6].split("-", 1)
            digest = bytes.fromhex(encoded)
            return self.db.execute("SELECT 1 FROM historical_files WHERE hash=? AND kind=?", (digest, kind)).fetchone() is not None
        except (ValueError, TypeError, sqlite3.OperationalError):
            return False

    def pair(self, name):
        suffixes = ("",) if name.endswith(".lock") else ("", ".tmp")
        self.spend(len(suffixes), "reserved physical files")
        return tuple(0 if (value := regular(self.store.directory / (name + suffix))) is None else value.st_size
                     for suffix in suffixes)

    def reserved(self):
        if self.db is None:
            return 0
        self.spend(1, "aggregate reservation")
        return self.db.execute("SELECT reserved FROM quota_accounting WHERE id=1").fetchone()[0]

    def charge(self):
        identities, sizes = self.probes()
        if not self.namespace() or self.invalid_history or self.migration:
            raise OverflowError("historical footprint requires reconciliation")
        self.fixed = identities
        self.last_reserved = self.reserved()
        return self.physical + sum(sizes[:3]) + max(sizes[3], getattr(self.store, "scratch_bytes", 0)) + self.last_reserved - self.credit

    def measure(self):
        self.close_scan()
        before = self.stamp()
        total, invalid = 0, False
        with os.scandir(self.store.directory) as entries:
            for entry in entries:
                if entry.name in FIXED:
                    continue
                if entry.is_file(follow_symlinks=False):
                    try:
                        total += entry.stat(follow_symlinks=False).st_size
                    except FileNotFoundError:
                        continue
                    invalid |= not self.known_history(entry.name)
        credit = 0
        for name, size in self.db.execute("SELECT name,bytes FROM quota_reservations"):
            credit += min(size, sum(self.pair(name)))
        identities, sizes = self.probes()
        after = self.stamp()
        self.physical, self.credit, self.invalid_history = total, credit, invalid
        self.version = after if before == after and not self.migration else None
        self.fixed = identities
        return total + sum(sizes[:3]) + max(sizes[3], getattr(self.store, "scratch_bytes", 0)) + self.reserved() - credit

    def refresh(self):
        """Advance one uncertified pass; this request must not collect anything."""
        if self.version is not None:
            if self.namespace():
                return False
        budget = self.store.budget
        if budget is None:
            raise ValueError("reconciliation requires a request budget")
        if self.migration:
            limit = max(0, (budget.remaining - 1) // 3)
            if not limit:
                return True
            rows = (self.db.execute("SELECT hash,kind,bytes,state FROM historical_files "
                    "WHERE hash>? ORDER BY hash LIMIT ?", (self.migration_cursor, limit)).fetchall()
                    if self.migration == "files" else
                    [(digest, "lock", 1, "writing") for digest, in self.db.execute("SELECT digest FROM historical_locks "
                        "WHERE digest>? ORDER BY digest LIMIT ?", (self.migration_cursor, limit))])
            self.spend(max(1, 3 * len(rows)), "reservation candidates, intents and quota counters")
            with self.db:
                for digest, kind, size, state in rows:
                    if state in ("writing", "deleting"):
                        self.db.execute("INSERT OR IGNORE INTO quota_reservations VALUES (?,?)",
                            ("history-" + digest.hex() + ".lock" if kind == "lock" else
                             "history-" + kind + "-" + digest.hex() + ".chunk", size))
                    self.migration_cursor = digest
            if rows:
                return True
            self.migration, self.migration_cursor = ("locks" if self.migration == "files" else False), b""
            if self.migration:
                return True
            self.spend(1, "finish reservation recovery")
            with self.db:
                self.db.execute("UPDATE quota_accounting SET ready=1 WHERE id=1")
        if self.phase is not None:
            self.spend(1, "refresh version")
            if self.stamp() != self.scan_version:
                self.close_scan()
        if self.phase is None:
            self.spend(2, "open directory refresh")
            self.scan_version = self.stamp()
            self.iterator = os.scandir(self.store.directory)
            self.scan_total = self.scan_credit = 0
            self.invalid_history = False
            self.phase = "files"
        try:
            while self.phase == "files" and budget.remaining >= 5:
                self.spend(4, "directory entry, type, size and owned inventory")
                entry = next(self.iterator, None)
                if entry is None:
                    self.iterator.close()
                    self.iterator, self.phase = None, "reservations"
                    break
                if entry.name not in FIXED and entry.is_file(follow_symlinks=False):
                    try:
                        self.scan_total += entry.stat(follow_symlinks=False).st_size
                    except FileNotFoundError:
                        self.close_scan()
                        return True
                    self.invalid_history |= not self.known_history(entry.name)
            if self.phase == "reservations":
                limit = max(0, (budget.remaining - 7) // 3)
                if not limit:
                    return True
                rows = self.db.execute("SELECT name,bytes FROM quota_reservations WHERE name>? ORDER BY name LIMIT ?",
                                       (self.cursor, limit)).fetchall() if self.db is not None else ()
                for name, size in rows:
                    self.spend(1, "reservation credit")
                    self.scan_credit += min(size, sum(self.pair(name)))
                    self.cursor = name
                if limit and len(rows) < limit:
                    self.spend(2, "empty reservation range and final directory version")
                    identities, _ = self.probes()
                    if self.stamp() == self.scan_version:
                        self.physical, self.credit = self.scan_total, self.scan_credit
                        self.version, self.fixed = self.scan_version, identities
                    self.close_scan()
            return True
        except BaseException:
            self.invalidate()
            raise

    @contextmanager
    def owned(self, names, *, reservation=None, known=None):
        if not self.namespace():
            raise OverflowError("unexplained directory change")
        known = {} if known is None else known
        self.spend(2 * len(names) + 1 - len(known), "owned file before and after")
        before = tuple(known[name] if name in known else
                       0 if (value := regular(self.store.directory / name)) is None else value.st_size for name in names)
        expected = 0 if reservation is None else reservation
        try:
            yield
        finally:
            try:
                after = tuple(0 if (value := regular(self.store.directory / name)) is None else value.st_size for name in names)
                self.physical += sum(after) - sum(before)
                self.credit += min(expected, sum(after)) - min(expected, sum(before))
                self.version = self.stamp()
            except BaseException:
                self.invalidate()
                raise

    def reserve(self, name, size):
        self.db.execute("INSERT INTO quota_reservations VALUES (?,?)", (name, size))

    def release(self, name, size, physical):
        self.db.execute("DELETE FROM quota_reservations WHERE name=?", (name,))
        return min(size, physical)

    def close(self):
        self.close_scan()
