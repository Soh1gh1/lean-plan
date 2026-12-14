"""Commit or roll back a complete use case, including its backup reservation."""

from __future__ import annotations

from contextlib import contextmanager

from .backups import BackupManager
from .database import SQLiteDatabase
from .repository import SQLiteJournalRepository


class SQLiteTransaction:
    def __init__(self, connection, backups: BackupManager):
        self.journal = SQLiteJournalRepository(connection)
        self._connection = connection
        self._backups = backups

    def backup(self, today, *, force=False):
        if self.journal.dirty:
            raise RuntimeError("The safety snapshot must precede every transaction write.")
        return self._backups.create_reserved(self._connection, today, force=force)


class SQLiteUnitOfWork:
    def __init__(self, database: SQLiteDatabase, backups: BackupManager):
        self.database = database
        self.backups = backups

    @contextmanager
    def read(self):
        with self.database.transaction() as connection:
            yield SQLiteJournalRepository(connection)

    @contextmanager
    def write(self):
        with self.database.transaction(write=True) as connection:
            yield SQLiteTransaction(connection, self.backups)
