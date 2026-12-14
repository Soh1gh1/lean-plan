"""Serialize initialization and preserve the database before migrations."""

from __future__ import annotations

import json
from uuid import uuid4

from leanplan.domain import DEFAULT_SETTINGS

from .backups import BackupManager
from .database import SQLiteDatabase

TABLES = (
    "CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY CHECK(id=1),value TEXT NOT NULL)",
    """CREATE TABLE IF NOT EXISTS entries(
        date TEXT PRIMARY KEY,weight REAL,calories REAL,training_minutes REAL,training_met REAL,
        steps INTEGER,steps_kcal REAL,note TEXT NOT NULL DEFAULT '',created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,protein REAL,fat REAL,carbs REAL,calorie_override REAL,
        entered_late INTEGER NOT NULL DEFAULT 0,first_recorded_on TEXT)""",
    "CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL)",
    """CREATE TABLE IF NOT EXISTS archives(
        id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,start_date TEXT NOT NULL,
        end_date TEXT NOT NULL,created_at TEXT NOT NULL,summary TEXT NOT NULL,snapshot TEXT NOT NULL)""",
)
MIGRATED_COLUMNS = {
    "protein": "REAL",
    "fat": "REAL",
    "carbs": "REAL",
    "entered_late": "INTEGER NOT NULL DEFAULT 0",
    "first_recorded_on": "TEXT",
    "calorie_override": "REAL",
}


class SchemaMigrator:
    def __init__(self, database: SQLiteDatabase, backups: BackupManager):
        self.database = database
        self.backups = backups

    def initialize(self, today):
        with self.database.transaction(write=True) as connection:
            tables = {
                row["name"]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            columns = (
                {row["name"] for row in connection.execute("PRAGMA table_info(entries)")}
                if "entries" in tables
                else set()
            )
            missing = [key for key in MIGRATED_COLUMNS if key not in columns]
            # Older releases already had all entry columns, but lacked the
            # journal identity and revision used for concurrent edits.
            if tables and (
                missing
                or not {"settings", "metadata", "archives"} <= tables
                or not connection.execute("SELECT 1 FROM settings WHERE id=1").fetchone()
                or not connection.execute(
                    "SELECT COUNT(*)=3 FROM metadata WHERE key IN ('journal_start','revision','journal_id')"
                ).fetchone()[0]
            ):
                self.backups.create_reserved(connection, today, force=True)
            # executescript() would implicitly commit the migration reservation.
            for statement in TABLES:
                connection.execute(statement)
            if "entries" in tables:
                for column in missing:
                    connection.execute(
                        f"ALTER TABLE entries ADD COLUMN {column} {MIGRATED_COLUMNS[column]}"
                    )
            connection.execute(
                "INSERT OR IGNORE INTO settings VALUES(1,?)", (json.dumps(dict(DEFAULT_SETTINGS)),)
            )
            earliest = connection.execute("SELECT MIN(date) FROM entries").fetchone()[0]
            start = min(earliest, today.isoformat()) if earliest else today.isoformat()
            connection.execute("INSERT OR IGNORE INTO metadata VALUES('journal_start',?)", (start,))
            connection.execute("INSERT OR IGNORE INTO metadata VALUES('revision','0')")
            connection.execute(
                "INSERT OR IGNORE INTO metadata VALUES('journal_id',?)", (uuid4().hex,)
            )
