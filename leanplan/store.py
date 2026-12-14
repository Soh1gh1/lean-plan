"""Composition root and compatibility facade for the local journal."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .application.journal import JournalService
from .persistence.backups import BackupManager
from .persistence.database import SQLiteDatabase
from .persistence.repository import SQLiteJournalRepository
from .persistence.schema import SchemaMigrator
from .persistence.unit_of_work import SQLiteUnitOfWork


class Store:
    """Assemble adapters once; journal policy belongs to JournalService."""

    def __init__(self, data_dir: Path, today_provider=date.today):
        self.today = today_provider
        self._database = SQLiteDatabase(data_dir)
        self.data_dir, self.path = self._database.data_dir, self._database.path
        backups = BackupManager(self._database)
        SchemaMigrator(self._database, backups).initialize(self.today())
        self._service = JournalService(
            SQLiteUnitOfWork(self._database, backups), lambda: self.today()
        )

    def connect(self):
        """Explicit low-level access for diagnostics and migration tests."""
        return self._database.connect()

    def settings(self, db=None):
        return (
            SQLiteJournalRepository(db).settings() if db is not None else self._service.settings()
        )

    def entries(self, db=None):
        return SQLiteJournalRepository(db).entries() if db is not None else self._service.entries()

    @staticmethod
    def baseline(db):
        value = SQLiteJournalRepository(db).metadata("baseline")
        return json.loads(value) if value is not None else None

    @staticmethod
    def archives(db):
        return SQLiteJournalRepository(db).archives()

    def state(self):
        return self._service.state()

    def save_entry(self, payload, *, expected_journal=None):
        return self._service.save_entry(payload, expected_journal=expected_journal)

    def save_settings(self, payload, *, expected_journal=None):
        return self._service.save_settings(payload, expected_journal=expected_journal)

    def onboard(self, payload, *, expected_journal=None):
        return self._service.onboard(payload, expected_journal=expected_journal)

    def archive(self, archive_id):
        return self._service.archive(archive_id)

    def archive_period(self, payload, *, expected_journal=None):
        return self._service.archive_period(payload, expected_journal=expected_journal)

    def delete_entry(
        self, day, *, expected_journal=None, expected_epoch=..., expected_revision=...
    ):
        return self._service.delete_entry(
            day,
            expected_journal=expected_journal,
            expected_epoch=expected_epoch,
            expected_revision=expected_revision,
        )

    def clear_history(self, *, expected_journal=None, expected_revision=...):
        return self._service.clear_history(
            expected_journal=expected_journal, expected_revision=expected_revision
        )

    def backup(self, force=False):
        return self._service.backup(force)

    def export(self):
        return self._service.export()
