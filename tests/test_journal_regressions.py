"""Regression cases for derived values, historical edits and calendar changes."""

import tempfile
import unittest
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from leanplan.domain import (
    ValidationError,
    build_state,
    calculate_day,
    validate_entry,
    validate_settings,
)
from leanplan.store import Store

DAY = date(2026, 11, 16)
YESTERDAY = (DAY - timedelta(days=1)).isoformat()


class DifferenceTests(unittest.TestCase):
    def test_deficit_and_surplus_round_half_away_after_cancellation(self):
        settings = validate_settings({"sex": "male", "age": 35, "height": 180})
        for weight, minutes, met in ((80.1, 40, 2.25), (79.9, 30, 4)):
            with self.subTest(weight=weight):
                kg = Decimal(str(weight))
                training = minutes * (Decimal(str(met)) - 1) * Decimal("3.5") * kg / 200
                balance = 10 * kg + 955 + training - 1860
                expected = balance.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
                result = calculate_day(
                    {"training_minutes": minutes, "training_met": met, "calorie_override": 1860},
                    settings,
                    weight,
                )
                self.assertEqual(result["deficit"], float(expected))

    def test_small_weight_and_weekly_differences_round_symmetrically(self):
        for start, latest, expected in (
            (78.001, 78.0015, 0.001),
            (78.0015, 78.001, -0.001),
            (78.001, 78.001499999, 0),
        ):
            with self.subTest(start=start, latest=latest):
                rows = [
                    validate_entry({"date": "2026-11-09", "weight": start}, DAY),
                    validate_entry({"date": DAY.isoformat(), "weight": latest}, DAY),
                ]
                summary = build_state(rows, validate_settings({}), DAY)["summary"]
                self.assertEqual(summary["weight_change"], expected)
                self.assertEqual(summary["trend_change"], expected)


class HistoricalEditTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name), lambda: DAY)
        self.store.save_entry({"date": YESTERDAY, "weight": 80, "training_minutes": 40})

    def test_editing_old_macros_keeps_missing_legacy_met_and_training_energy(self):
        with self.store.connect() as db:
            db.execute("UPDATE entries SET training_met=NULL")
        self.store.save_settings({"training_met": 5})
        self.assertEqual(self.store.state()["entries"][0]["training_kcal"], 70)
        self.store.save_entry({"date": YESTERDAY, "protein": 100})
        row = self.store.state()["entries"][0]
        self.assertIsNone(row["training_met"])
        self.assertEqual(row["training_kcal"], 70)
        self.store.save_entry({"date": DAY.isoformat(), "training_minutes": 40})
        self.assertEqual(self.store.state()["today_stats"]["training_kcal"], 224)

    def test_unrelated_edits_preserve_hidden_legacy_notes(self):
        for original in ("  line one\nline two  ", "x" * 2001):
            with self.subTest(length=len(original)):
                with self.store.connect() as db:
                    db.execute("UPDATE entries SET note=?", (original,))
                self.store.save_entry({"date": YESTERDAY, "steps": len(original)})
                self.assertEqual(self.store.entries()[0]["note"], original)
        with self.assertRaises(ValidationError):
            self.store.save_entry({"date": YESTERDAY, "note": "x" * 2001})

    def test_setup_cannot_write_into_a_closed_period_after_clock_rollback(self):
        self.store.archive_period({"name": "First period"})
        self.store.today = lambda: DAY - timedelta(days=1)
        before = self.store.export()
        with self.assertRaises(ValidationError):
            self.store.onboard({"weight": 85, "settings": {"age": 30}})
        self.assertEqual(self.store.entries(), before["entries"])
        self.assertEqual(self.store.settings(), before["settings"])

    def test_setup_can_move_the_first_journal_start_back_after_clock_rollback(self):
        self.store.clear_history()
        self.store.today = lambda: DAY - timedelta(days=1)
        self.store.onboard({"weight": 85})
        self.assertEqual(self.store.state()["journal_start"], YESTERDAY)
