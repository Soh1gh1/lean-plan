"""An old draft must not revive a day that another window explicitly deleted."""

import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from leanplan.domain import EditConflictError
from leanplan.store import Store

DAY = date(2026, 11, 16)


class EntryLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name), lambda: DAY)
        self.store.save_entry({"date": DAY.isoformat(), "weight": 80, "protein": 150})

    def tearDown(self):
        self.temp.cleanup()

    def test_deleted_day_cannot_be_revived_by_an_edit_to_a_previously_blank_field(self):
        self.store.delete_entry(DAY.isoformat())
        before = self.store.state()
        with self.assertRaises(EditConflictError):
            self.store.save_entry(
                {
                    "date": DAY.isoformat(),
                    "fat": 60,
                    "expected": {"fat": None},
                    "expected_epoch": None,
                }
            )
        self.assertEqual(self.store.state(), before)

    def test_deleted_and_recreated_day_rejects_its_previous_lifetime(self):
        self.store.delete_entry(DAY.isoformat())
        self.store.save_entry({"date": DAY.isoformat(), "weight": 80, "protein": 150})
        before = self.store.state()
        with self.assertRaises(EditConflictError):
            self.store.save_entry(
                {
                    "date": DAY.isoformat(),
                    "protein": 180,
                    "expected": {"protein": 150},
                    "expected_epoch": None,
                }
            )
        self.assertEqual(self.store.state(), before)

    def test_draft_for_an_empty_day_cannot_revive_an_intervening_deleted_record(self):
        day = "2026-11-15"
        self.store.save_entry({"date": day, "weight": 81})
        self.store.delete_entry(day)
        with self.assertRaises(EditConflictError):
            self.store.save_entry(
                {"date": day, "fat": 60, "expected": {"fat": None}, "expected_epoch": None}
            )

    def test_independent_first_writes_can_still_merge(self):
        day = "2026-11-15"
        self.store.save_entry(
            {"date": day, "weight": 81, "expected": {"weight": None}, "expected_epoch": None}
        )
        self.store.save_entry(
            {"date": day, "fat": 60, "expected": {"fat": None}, "expected_epoch": None}
        )
        row = self.store.entries()[0]
        self.assertEqual((row["weight"], row["fat"]), (81, 60))

    def test_epoch_survives_restart_and_fresh_edits_succeed(self):
        self.store.delete_entry(DAY.isoformat(), expected_epoch=None)
        epoch = self.store.state()["entry_epochs"][DAY.isoformat()]
        reopened = Store(Path(self.temp.name), lambda: DAY)
        self.assertEqual(reopened.state()["entry_epochs"][DAY.isoformat()], epoch)
        reopened.save_entry({"date": DAY.isoformat(), "fat": 60, "expected_epoch": epoch})
        self.assertEqual(reopened.entries()[0]["fat"], 60)

    def test_old_delete_confirmation_cannot_delete_a_recreated_day(self):
        self.store.delete_entry(DAY.isoformat(), expected_epoch=None)
        self.store.save_entry({"date": DAY.isoformat(), "weight": 82})
        before = self.store.state()
        with self.assertRaises(EditConflictError):
            self.store.delete_entry(DAY.isoformat(), expected_epoch=None)
        self.assertEqual(self.store.state(), before)

    def test_reset_clears_tombstones_and_rotates_journal_identity(self):
        self.store.delete_entry(DAY.isoformat())
        journal = self.store.state()["journal_id"]
        self.store.clear_history()
        state = self.store.state()
        self.assertEqual(state["entry_epochs"], {})
        self.assertNotEqual(state["journal_id"], journal)

    def test_invalid_epoch_is_rejected_without_mutation(self):
        before = self.store.state()
        for epoch in (False, 1, {}, "", "g" * 32):
            with self.subTest(epoch=epoch), self.assertRaises(ValueError):
                self.store.save_entry({"date": DAY.isoformat(), "fat": 60, "expected_epoch": epoch})
            self.assertEqual(self.store.state(), before)

    def test_failed_epoch_write_rolls_back_the_deletion(self):
        before = self.store.state()
        with self.store.connect() as connection:
            connection.execute(
                "CREATE TRIGGER reject_epoch BEFORE INSERT ON metadata WHEN NEW.key GLOB 'entry_epoch:*' BEGIN SELECT RAISE(ABORT,'failed epoch'); END"
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.delete_entry(DAY.isoformat(), expected_epoch=None)
        self.assertEqual(self.store.state(), before)
