"""Use-case guarantees independent of the HTTP and desktop adapters."""

import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from leanplan.domain import EditConflictError, JournalChangedError, ValidationError
from leanplan.store import Store

DAY = date(2026, 11, 16)


class ChangingClock:
    def __init__(self):
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return DAY if self.calls == 1 else DAY + timedelta(days=1)


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name), lambda: DAY)
        self.store.save_settings({"age": 35, "height": 180, "sex": "male"})
        self.store.save_entry({"date": "2026-11-15", "weight": 80, "protein": 100})
        self.store.save_entry({"date": DAY.isoformat(), "weight": 81, "protein": 150})

    def tearDown(self):
        self.temp.cleanup()

    def test_every_date_sensitive_operation_reads_the_clock_once(self):
        operations = {
            "entry": lambda store: store.save_entry({"date": DAY.isoformat(), "protein": 160}),
            "settings": lambda store: store.save_settings({"training_met": 5}),
            "onboarding": lambda store: store.onboard({"weight": 82}),
            "archive": lambda store: store.archive_period({"name": "Cut"}),
            "delete": lambda store: store.delete_entry(DAY.isoformat()),
            "clear": lambda store: store.clear_history(),
            "backup": lambda store: store.backup(force=True),
            "state": lambda store: store.state(),
        }
        for name, operation in operations.items():
            with self.subTest(operation=name), tempfile.TemporaryDirectory() as folder:
                store = Store(Path(folder), lambda: DAY)
                store.save_entry({"date": "2026-11-15", "weight": 80})
                store.save_entry({"date": DAY.isoformat(), "weight": 81})
                clock = ChangingClock()
                store.today = clock
                operation(store)
                self.assertEqual(clock.calls, 1)

    def test_revision_advances_only_after_successful_commands(self):
        revision = self.store.state()["revision"]
        with self.assertRaises(ValidationError):
            self.store.save_entry({"date": DAY.isoformat(), "protein": -1})
        self.assertEqual(self.store.state()["revision"], revision)
        self.store.save_entry({"date": DAY.isoformat(), "protein": 160})
        self.assertEqual(self.store.state()["revision"], revision + 1)
        self.store.clear_history()
        self.assertEqual(self.store.state()["revision"], revision + 2)

    def test_backup_failure_rolls_back_the_whole_command(self):
        before = self.store.state()
        with patch(
            "leanplan.persistence.backups.BackupManager.create_reserved",
            side_effect=OSError("Disk unavailable"),
        ):
            with self.assertRaisesRegex(OSError, "Disk unavailable"):
                self.store.save_entry({"date": DAY.isoformat(), "protein": 180})
        self.assertEqual(self.store.state(), before)

    def test_sql_failure_rolls_back_settings_and_revision(self):
        before = self.store.state()
        with self.store.connect() as connection:
            connection.execute(
                "CREATE TRIGGER reject_settings BEFORE UPDATE ON settings BEGIN SELECT RAISE(ABORT,'failed write'); END"
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.save_settings({"age": 40, "training_met": 5})
        self.assertEqual(self.store.state(), before)

    def test_snapshot_cannot_be_taken_after_transaction_writes(self):
        before = self.store.state()
        with self.assertRaisesRegex(RuntimeError, "precede"):
            with self.store._service.unit_of_work.write() as transaction:
                transaction.journal.set_metadata("journal_start", "2099-01-01")
                transaction.backup(DAY)
        self.assertEqual(self.store.state(), before)

    def test_reset_rejects_old_generation_commands_without_recreating_data(self):
        old_id = self.store.state()["journal_id"]
        self.store.clear_history(expected_journal=old_id)
        new_id = self.store.state()["journal_id"]
        self.assertNotEqual(old_id, new_id)
        commands = (
            lambda: self.store.save_entry(
                {"date": DAY.isoformat(), "protein": 200}, expected_journal=old_id
            ),
            lambda: self.store.save_settings({"age": 60}, expected_journal=old_id),
            lambda: self.store.onboard({"weight": 90}, expected_journal=old_id),
            lambda: self.store.archive_period({"name": "Old request"}, expected_journal=old_id),
            lambda: self.store.clear_history(expected_journal=old_id),
        )
        before = self.store.state()
        for command in commands:
            with self.assertRaises(JournalChangedError):
                command()
            self.assertEqual(self.store.state(), before)
        self.store.save_entry({"date": DAY.isoformat(), "protein": 200}, expected_journal=new_id)
        self.assertEqual(self.store.entries()[0]["protein"], 200)

    def test_concurrent_fields_merge_but_same_field_conflicts_are_atomic(self):
        self.store.save_entry(
            {"date": DAY.isoformat(), "protein": 190, "expected": {"protein": 150}}
        )
        before = self.store.state()
        with self.assertRaises(EditConflictError):
            self.store.save_entry(
                {
                    "date": DAY.isoformat(),
                    "protein": 180,
                    "fat": 60,
                    "expected": {"protein": 150, "fat": None},
                }
            )
        self.assertEqual(self.store.state(), before)
        self.store.save_entry({"date": DAY.isoformat(), "fat": 60, "expected": {"fat": None}})
        row = self.store.entries()[-1]
        self.assertEqual((row["protein"], row["fat"]), (190, 60))

    def test_replayed_write_is_idempotent_even_after_midnight(self):
        revision = self.store.state()["revision"]
        before = self.store.entries()[-1]
        self.store.today = lambda: DAY + timedelta(days=1)
        receipt = self.store.save_entry(
            {"date": DAY.isoformat(), "protein": 150, "expected": {"protein": None}}
        )
        self.assertEqual(
            receipt, {"entity": f"entry:{DAY.isoformat()}", "fields": {"protein": 150}}
        )
        self.assertEqual(self.store.entries()[-1], before)
        self.assertEqual(self.store.state()["revision"], revision)

    def test_blank_patch_does_not_invent_an_empty_historical_record(self):
        before = self.store.state()
        self.store.save_entry({"date": "2026-11-14", "protein": None, "note": ""})
        self.assertEqual(self.store.state(), before)

    def test_settings_conflicts_and_canonical_acknowledgement(self):
        self.store.save_settings({"age": 40, "expected": {"age": 35}})
        before = self.store.state()
        with self.assertRaises(EditConflictError):
            self.store.save_settings({"age": 45, "expected": {"age": 35}})
        self.assertEqual(self.store.state(), before)
        self.store.save_settings({"training_met": 5})
        receipt = self.store.save_settings({"training_met": None, "expected": {"training_met": 5}})
        self.assertEqual(receipt["fields"], {"training_met": 2.25})
        revision = self.store.state()["revision"]
        self.store.save_settings({"training_met": None, "expected": {"training_met": 5}})
        self.assertEqual(self.store.state()["revision"], revision)

    def test_expectations_must_cover_exactly_the_changed_fields(self):
        for expected in (None, {}, {"protein": 150, "fat": None}, {"protein": {}}):
            with self.subTest(expected=expected), self.assertRaises(ValidationError):
                self.store.save_entry(
                    {"date": DAY.isoformat(), "protein": 180, "expected": expected}
                )

    def test_legacy_null_note_can_be_edited_without_fabricating_food(self):
        with tempfile.TemporaryDirectory() as folder:
            with closing(sqlite3.connect(Path(folder) / "leanplan.sqlite3")) as connection:
                connection.executescript("""
                    CREATE TABLE settings(id INTEGER PRIMARY KEY,value TEXT);
                    CREATE TABLE entries(date TEXT PRIMARY KEY,weight REAL,calories REAL,training_minutes REAL,
                        training_met REAL,steps INTEGER,steps_kcal REAL,note TEXT,created_at TEXT,updated_at TEXT);
                    INSERT INTO entries VALUES('2026-11-16',81,NULL,NULL,NULL,NULL,NULL,NULL,'','');
                """)
            store = Store(Path(folder), lambda: DAY)
            store.save_entry({"date": DAY.isoformat(), "weight": 82})
            row = store.entries()[-1]
            self.assertEqual(row["note"], "")
            self.assertIsNone(row["protein"])


class SchemaTests(unittest.TestCase):
    def test_metadata_only_upgrade_backs_up_once_before_adding_journal_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store = Store(root, lambda: DAY)
            store.save_entry({"date": DAY.isoformat(), "weight": 81})
            # The previous release already had all entry columns.
            with store.connect() as db:
                db.execute("DELETE FROM metadata WHERE key IN ('journal_id','revision')")
            before = set((root / "backups").glob("*.sqlite3"))
            reopened = Store(root, lambda: DAY)
            self.assertTrue(reopened.state()["journal_id"])
            self.assertEqual(reopened.state()["revision"], 0)
            Store(root, lambda: DAY)
            backups = set((root / "backups").glob("*.sqlite3")) - before
            self.assertEqual(len(backups), 1)
            with closing(sqlite3.connect(backups.pop())) as db:
                self.assertEqual(db.execute("SELECT weight FROM entries").fetchone()[0], 81)
                self.assertEqual(
                    db.execute("SELECT key FROM metadata").fetchall(), [("journal_start",)]
                )

    def test_parallel_initializers_migrate_once_and_preserve_original_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "leanplan.sqlite3"
            with closing(sqlite3.connect(path)) as connection:
                connection.executescript("""
                    CREATE TABLE settings(id INTEGER PRIMARY KEY,value TEXT);
                    CREATE TABLE entries(date TEXT PRIMARY KEY,weight REAL,calories REAL,training_minutes REAL,
                        training_met REAL,steps INTEGER,steps_kcal REAL,note TEXT,created_at TEXT,updated_at TEXT);
                """)
                connection.execute("INSERT INTO settings VALUES(1,?)", (json.dumps({"age": 35}),))
                connection.execute(
                    "INSERT INTO entries VALUES('2026-11-15',80,999,NULL,NULL,NULL,NULL,'original','','')"
                )
                connection.commit()
            with ThreadPoolExecutor(3) as pool:
                stores = list(pool.map(lambda _: Store(Path(folder), lambda: DAY), range(3)))
            for store in stores:
                self.assertEqual(store.entries()[0]["note"], "original")
                self.assertIsNone(store.entries()[0]["calorie_override"])
                self.assertEqual(store.entries()[0]["calories"], 999)
            backups = list((Path(folder) / "backups").glob("*.sqlite3"))
            self.assertEqual(len(backups), 1)
            with closing(sqlite3.connect(backups[0])) as connection:
                columns = {row[1] for row in connection.execute("PRAGMA table_info(entries)")}
                self.assertNotIn("calorie_override", columns)
                self.assertEqual(
                    connection.execute("SELECT calories FROM entries").fetchone()[0], 999
                )
