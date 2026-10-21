"""Nonblocking ownership of the selected SQLite namespace."""
from contextlib import contextmanager, ExitStack
from functools import wraps
import fcntl
import os
from pathlib import Path
import stat
import sqlite3


def spend(budget, count, reason):
    if budget is not None:
        budget.take(count, reason)


def object_id(value):
    return value.st_dev, value.st_ino


def canonical_directory(directory):
    path = Path(directory).absolute()
    if '..' in path.parts or len(str(path).encode()) > 4096 or any(
            len(part.encode()) > 255 for part in path.parts):
        raise ValueError("invalid source namespace")
    return path


def check_components(directory, budget=None):
    for index in range(1, len(directory.parts)):
        spend(budget, 1, "source namespace component")
        if not stat.S_ISDIR(Path(*directory.parts[:index + 1]).lstat().st_mode):
            raise ValueError("source directory is not a canonical SQLite namespace")


def prepare_directory(directory, budget=None):
    path = canonical_directory(directory)
    for index in range(1, len(path.parts)):
        component = Path(*path.parts[:index + 1])
        spend(budget, 1, "source namespace component")
        try:
            value = component.lstat()
        except FileNotFoundError:
            spend(budget, 2, "create source namespace component and authenticate it")
            component.mkdir(exist_ok=True)
            value = component.lstat()
        if not stat.S_ISDIR(value.st_mode):
            raise ValueError("source directory is not a canonical SQLite namespace")
    return path


class SourceOwnership:
    def __init__(self, directory, *, create=False, budget=None, namespace_checked=False):
        self.directory = canonical_directory(directory)
        self.path = self.directory / "capture.sqlite"
        self.directory_fd = self.fd = None
        self.depth = 0
        self.shared = False
        self.created = False
        self.identity = None
        if not namespace_checked:
            check_components(self.directory, budget)
        spend(budget, 3, "directory open, identity and exception close")
        try:
            self.directory_fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            self.directory_identity = object_id(os.fstat(self.directory_fd))
            if not create:
                self._open_database(False, budget)
        except BaseException:
            self.close()
            raise

    def _open_database(self, create, budget):
        spend(budget, 4 if create else 3, "database open, identity and exception close")
        flags = (os.O_RDWR if create else os.O_RDONLY) | os.O_NOFOLLOW
        try:
            self.fd = os.open(self.path, flags)
        except FileNotFoundError:
            if not create:
                raise
            self.fd = os.open(self.path, flags | os.O_CREAT | os.O_EXCL, 0o600)
            self.created = True
        held = os.fstat(self.fd)
        if not stat.S_ISREG(held.st_mode) or held.st_nlink != 1:
            raise ValueError("source database must be a single-link regular file")
        self.identity = object_id(held)

    def validate(self, budget=None):
        spend(budget, 4 if self.fd is not None else 2, "held directory and database pathname identities")
        if (object_id(os.fstat(self.directory_fd)) != self.directory_identity
                or object_id(self.directory.lstat()) != self.directory_identity):
            raise ValueError("source directory installation changed")
        if self.fd is not None:
            held, selected = os.fstat(self.fd), self.path.lstat()
            if (object_id(held) != self.identity or object_id(selected) != self.identity
                    or held.st_nlink != 1 or selected.st_nlink != 1):
                raise ValueError("source database installation changed")

    def acquire_shared(self, budget=None):
        spend(budget, 1, "source shared directory lock")
        fcntl.flock(self.directory_fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        self.shared = True
        self.validate(budget)

    @contextmanager
    def exclusive(self, budget=None):
        if self.depth:
            self.depth += 1
            try:
                yield
            finally:
                self.depth -= 1
            return
        # Reserve the unlock before any effect, including a failing identity check.
        spend(budget, 2, "source exclusive directory lock and unlock")
        fcntl.flock(self.directory_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            self.validate(budget)
            if self.fd is None:
                self._open_database(True, budget)
            self.depth = 1
            try:
                yield
            finally:
                self.depth = 0
        finally:
            fcntl.flock(self.directory_fd, fcntl.LOCK_UN)

    @property
    def close_cost(self):
        return int(self.fd is not None) + int(self.directory_fd is not None) + int(self.shared)

    def close(self, budget=None):
        spend(budget, self.close_cost, "source database close, directory unlock and close")
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        if self.directory_fd is not None:
            if self.shared:
                fcntl.flock(self.directory_fd, fcntl.LOCK_UN)
                self.shared = False
            os.close(self.directory_fd)
            self.directory_fd = None


@contextmanager
def mutating(*stores):
    owners = {id(store.ownership): store for store in stores if store is not None}
    ordered = sorted(owners.values(), key=lambda store: store.ownership.directory_identity)
    with ExitStack() as stack:
        for store in ordered:
            stack.enter_context(store.ownership.exclusive(store.budget))
        yield


def writing(function):
    @wraps(function)
    def owned(first, *args, **kwargs):
        store = first if hasattr(first, "ownership") else first.store
        with mutating(store):
            return function(first, *args, **kwargs)
    return owned


def writer_constructor(function):
    @wraps(function)
    def owned(self, store, *args, **kwargs):
        with mutating(store):
            return function(self, store, *args, **kwargs)
    return owned


_MUTATIONS = {getattr(sqlite3, name) for name in (
    'SQLITE_INSERT', 'SQLITE_UPDATE', 'SQLITE_DELETE', 'SQLITE_CREATE_INDEX',
    'SQLITE_CREATE_TABLE', 'SQLITE_CREATE_TRIGGER', 'SQLITE_CREATE_VIEW',
    'SQLITE_DROP_INDEX', 'SQLITE_DROP_TABLE', 'SQLITE_DROP_TRIGGER', 'SQLITE_DROP_VIEW',
    'SQLITE_ALTER_TABLE', 'SQLITE_REINDEX', 'SQLITE_ANALYZE', 'SQLITE_ATTACH', 'SQLITE_DETACH')}


def authorize(owner, action, first, second, database, trigger):
    mutation = action in _MUTATIONS or action == sqlite3.SQLITE_PRAGMA and (
        first.lower() == 'wal_checkpoint' or second is not None and first.lower() in
        ('journal_mode', 'synchronous', 'foreign_keys', 'max_page_count', 'user_version', 'cache_spill'))
    return sqlite3.SQLITE_DENY if mutation and not owner.depth else sqlite3.SQLITE_OK
