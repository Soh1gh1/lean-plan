"""Daily backups must preserve the pre-write state and survive interrupted copies."""

import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from leanplan.store import Store


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.day = date(2026, 11, 16)
        self.store = Store(Path(self.temp.name), lambda: self.day)
        self.entry_date = self.day.isoformat()
        self.store.save_entry({"date": self.entry_date, "weight": 80, "protein": 100})
        self.day += timedelta(days=1)
        self.destination = (
            Path(self.temp.name) / "backups" / f"leanplan-{self.day.isoformat()}.sqlite3"
        )

    def tearDown(self):
        self.temp.cleanup()

    def protein_in_backup(self):
        with closing(sqlite3.connect(self.destination)) as db:
            self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0], "ok")
            return db.execute("SELECT protein FROM entries").fetchone()[0]

    def test_concurrent_stores_keep_the_snapshot_from_before_both_writes(self):
        other = Store(Path(self.temp.name), lambda: self.day)
        first_checked = threading.Event()
        second_checked = threading.Event()
        first_saved = threading.Event()
        original_exists = Path.exists

        def delayed_exists(path):
            existed = original_exists(path)
            if path == self.destination and not existed:
                if threading.current_thread().name == "first-writer":
                    first_checked.set()
                    # Expose the check/copy race if another writer can get here.
                    second_checked.wait(0.25)
                elif threading.current_thread().name == "second-writer":
                    second_checked.set()
                    if not first_saved.wait(5):
                        raise AssertionError("The first writer did not finish")
            return existed

        def first():
            threading.current_thread().name = "first-writer"
            try:
                self.store.save_entry({"date": self.entry_date, "protein": 150})
            finally:
                first_saved.set()

        def second():
            threading.current_thread().name = "second-writer"
            if not first_checked.wait(5):
                raise AssertionError("The first backup did not start")
            other.save_entry({"date": self.entry_date, "fat": 60})

        with patch.object(Path, "exists", delayed_exists), ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(first), pool.submit(second)]
            for future in futures:
                future.result(timeout=10)
        self.assertEqual(self.protein_in_backup(), 100)
        self.assertEqual(self.store.entries()[0]["protein"], 150)
        self.assertEqual(self.store.entries()[0]["fat"], 60)

    def test_failed_copy_is_not_published_and_retry_creates_a_complete_backup(self):
        original_connect = sqlite3.connect

        class InterruptedConnection(sqlite3.Connection):
            def backup(self, *args, **kwargs):
                raise sqlite3.OperationalError("Simulated disk failure")

        def interrupted_connect(database, *args, **kwargs):
            if Path(database) == self.store.path:
                kwargs["factory"] = InterruptedConnection
            return original_connect(database, *args, **kwargs)

        with patch.object(sqlite3, "connect", interrupted_connect):
            with self.assertRaisesRegex(sqlite3.OperationalError, "Simulated disk failure"):
                self.store.backup()
        self.assertFalse(self.destination.exists())
        self.assertEqual(list(self.destination.parent.glob("*.tmp")), [])
        self.store.backup()
        self.assertEqual(self.protein_in_backup(), 100)

    def test_legacy_empty_backup_is_replaced_with_a_complete_copy(self):
        self.destination.touch()
        self.store.backup()
        self.assertEqual(self.protein_in_backup(), 100)

    def test_truncated_daily_backup_is_repaired_before_the_next_write(self):
        self.store.backup()
        self.store.backup()  # A previous verification must not hide a later truncation.
        # A nonempty partial SQLite copy may still have the correct header.
        original = self.destination.read_bytes()[:512]
        self.destination.write_bytes(original)
        self.store.save_entry({"date": self.entry_date, "protein": 125})
        self.store.save_entry({"date": self.entry_date, "protein": 150})
        self.assertEqual(self.protein_in_backup(), 100)
        damaged = list(self.destination.parent.glob("*.damaged"))
        self.assertEqual(len(damaged), 1)
        self.assertEqual(damaged[0].read_bytes(), original)

    def test_inaccessible_daily_copy_aborts_the_write_without_replacing_it(self):
        self.store.backup()
        original = self.destination.read_bytes()
        connect = sqlite3.connect

        def fail_read(database, *args, **kwargs):
            if kwargs.get("uri"):
                raise sqlite3.OperationalError("Cannot read backup")
            return connect(database, *args, **kwargs)

        with patch.object(sqlite3, "connect", fail_read):
            with self.assertRaisesRegex(sqlite3.OperationalError, "Cannot read backup"):
                self.store.save_entry({"date": self.entry_date, "protein": 125})
        self.assertEqual(self.store.entries()[0]["protein"], 100)
        self.assertEqual(self.destination.read_bytes(), original)
        self.assertEqual(list(self.destination.parent.glob("*.damaged")), [])

    def test_forced_backups_never_reuse_an_earlier_copy_at_the_same_clock_time(self):
        with patch("leanplan.persistence.backups.datetime") as clock:
            clock.now.return_value = datetime(2026, 11, 17, 12, 0)
            first = self.store.backup(force=True)
            self.store.save_entry({"date": self.entry_date, "protein": 125})
            second = self.store.backup(force=True)
        self.assertNotEqual(first, second)
        for path, protein in ((first, 100), (second, 125)):
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("SELECT protein FROM entries").fetchone()[0], protein)
