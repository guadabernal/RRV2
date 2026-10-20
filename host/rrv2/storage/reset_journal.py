"""Bounded explicit service-state journal, called only by the capture child."""
from contextlib import suppress
import os
import sqlite3
from pathlib import Path

from .codec import encode, decode


class ResetJournal:
    def __init__(self, directory, quota):
        self.path = Path(directory) / 'lifecycle.sqlite'
        self.budget = min(quota, 2 * 1024 * 1024)
        self.main_limit = ((self.budget - 65536) // 8192) * 4096
        if self.main_limit < 16384:
            raise ValueError('reset journal budget')
        self.check_usage()
        self.db = sqlite3.connect(self.path)
        try:
            self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            self.db.execute('PRAGMA journal_mode=DELETE')
            self.db.execute('PRAGMA synchronous=FULL')
            page_size = self.db.execute('PRAGMA page_size').fetchone()[0]
            pages = self.db.execute('PRAGMA page_count').fetchone()[0]
            if pages * page_size > self.main_limit:
                raise OverflowError('reset journal main capacity')
            self.db.execute(f'PRAGMA max_page_count={self.main_limit // page_size}')
            self.db.execute('CREATE TABLE IF NOT EXISTS resets (operation TEXT PRIMARY KEY, robot TEXT NOT NULL, unresolved INTEGER NOT NULL, body BLOB NOT NULL)')
            self.db.execute('CREATE UNIQUE INDEX IF NOT EXISTS unresolved_robot ON resets(robot) WHERE unresolved=1')
            self.db.commit()
            self.check_usage()
            self.sync_directory()
        except BaseException:
            with suppress(Exception):
                self.db.close()
            raise

    def check_usage(self):
        total = sum(path.stat().st_size for suffix in ('', '-journal', '-wal', '-shm')
                    if (path := Path(str(self.path) + suffix)).exists())
        if total > self.budget:
            raise OverflowError('reset journal disk capacity')

    def call(self, value):
        action = value['action']
        self.check_usage()
        if action == 'read':
            rows = self.db.execute('SELECT body FROM resets ORDER BY rowid').fetchall()
            if len(rows) > 144: raise ValueError('reset journal capacity')
            return [decode(row[0]) for row in rows]
        if action != 'put': raise ValueError('invalid journal action')
        record = value['record']
        operation, robot = record['operation'], str(record['source']['identity']['robot_id'])
        if len(operation) != 32 or len(bytes.fromhex(operation)) != 16:
            raise ValueError('invalid operation')
        unresolved = record['status'] in ('pending', 'ambiguous')
        if record['status'] not in ('pending', 'ambiguous', 'failed', 'complete'):
            raise ValueError('invalid reset status')
        canonical = record.get('canonical')
        if canonical is not None and (type(canonical) is not bytes or len(canonical) > 4608 or not unresolved):
            raise ValueError('invalid retained configuration')
        raw = encode(record, 8192 if unresolved else 2048)
        with self.db:
            previous = self.db.execute('SELECT body FROM resets WHERE operation=?', (operation,)).fetchone()
            if previous is not None:
                old = decode(previous[0])
                for key in ('source', 'revision', 'expected_epoch', 'body'):
                    if old[key] != record[key]: raise ValueError('changed reset identity')
                if old.get('canonical') is not None and unresolved and old['canonical'] != canonical:
                    raise ValueError('changed reset configuration')
            robots = self.db.execute('SELECT DISTINCT robot FROM resets').fetchall()
            if (robot,) not in robots and len(robots) >= 16:
                raise OverflowError('reset robot capacity')
            self.db.execute('INSERT INTO resets VALUES (?,?,?,?) ON CONFLICT(operation) DO UPDATE SET unresolved=excluded.unresolved,body=excluded.body',
                            (operation, robot, int(unresolved), raw))
            self.db.execute('DELETE FROM resets WHERE unresolved=0 AND rowid NOT IN (SELECT rowid FROM resets WHERE unresolved=0 ORDER BY rowid DESC LIMIT 128)')
            self.check_usage()
        self.sync_directory()
        return None

    def sync_directory(self):
        descriptor = os.open(self.path.parent, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def close(self):
        self.db.close()
