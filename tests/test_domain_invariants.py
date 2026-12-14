"""Independent decimal control calculations and chronological projection invariants."""

import random
import unittest
from copy import deepcopy
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from leanplan.domain import build_state, calculate_day, validate_entry, validate_settings

DAY = date(2026, 11, 16)


def decimal(value):
    return Decimal(str(value))


def quantized(value):
    return None if value is None else float(value.quantize(Decimal(".001"), rounding=ROUND_HALF_UP))


class DomainInvariantTests(unittest.TestCase):
    def test_independent_decimal_reference_for_500_energy_cases(self):
        randomizer = random.Random(7331)
        for index in range(500):
            profile = validate_settings(
                {
                    "age": randomizer.choice([None, 22, 35, 70]),
                    "height": randomizer.choice([None, 173.1, 180, 189.5]),
                    "sex": randomizer.choice([None, "male", "female"]),
                }
            )
            weight = randomizer.choice([None, 80, 81.5, 79.95])
            entry = validate_entry(
                {
                    "date": DAY.isoformat(),
                    "protein": randomizer.choice([None, 0, 150.1]),
                    "fat": randomizer.choice([None, 0, 60.3]),
                    "carbs": randomizer.choice([None, 0, 200.7]),
                    "calorie_override": randomizer.choice([None, None, 0, 1020.5]),
                    "training_minutes": randomizer.choice([None, 0, 40.5]),
                    "training_met": randomizer.choice([None, 1, 2.25, 5.5]),
                    "steps_kcal": randomizer.choice([None, 0, 125.75]),
                },
                DAY,
            )
            entry["calories"] = 9999  # A legacy cache is never authoritative.
            before = deepcopy(entry)
            actual = calculate_day(entry, profile, weight)
            present = any(entry[key] is not None for key in ("protein", "fat", "carbs"))
            macros = {key: decimal(entry[key] or 0) for key in ("protein", "fat", "carbs")}
            calculated = (
                quantized(macros["protein"] * 4 + macros["fat"] * 9 + macros["carbs"] * 4)
                if present
                else None
            )
            intake = (
                quantized(decimal(entry["calorie_override"]))
                if entry["calorie_override"] is not None
                else calculated
            )
            tef = (
                quantized(
                    macros["protein"]
                    + macros["carbs"] * Decimal(".3")
                    + macros["fat"] * Decimal(".18")
                )
                if present
                else None
            )
            resting = None
            if weight is not None and all(
                profile[key] is not None for key in ("age", "height", "sex")
            ):
                resting = (
                    10 * decimal(weight)
                    + Decimal("6.25") * decimal(profile["height"])
                    - 5 * decimal(profile["age"])
                    + (5 if profile["sex"] == "male" else -161)
                )
                if resting <= 0:
                    resting = None
            training = None
            if entry["training_minutes"] == 0:
                training = Decimal(0)
            elif entry["training_minutes"] is not None and weight is not None:
                training = (
                    decimal(entry["training_minutes"])
                    * (decimal(entry["training_met"] or 2.25) - 1)
                    * Decimal("3.5")
                    * decimal(weight)
                    / 200
                )
            expenditure = resting
            if expenditure is not None:
                expenditure += sum(
                    (
                        decimal(value)
                        for value in (training, entry["steps_kcal"], tef)
                        if value is not None
                    ),
                    Decimal(0),
                )
            expected = {
                "calories": intake,
                "calculated_calories": calculated,
                "tef": tef,
                "bmr": quantized(resting),
                "training_kcal": quantized(training),
                "tdee": quantized(expenditure),
                "deficit": quantized(expenditure - decimal(intake))
                if expenditure is not None and intake is not None
                else None,
            }
            with self.subTest(case=index):
                for field, value in expected.items():
                    self.assertEqual(actual[field], value, field)
                self.assertEqual(entry, before)

    def test_sparse_journals_preserve_input_and_count_only_real_samples(self):
        randomizer = random.Random(911)
        settings = validate_settings({"age": 35, "height": 180, "sex": "male"})
        for index in range(60):
            entries = []
            for offset in range(30):
                if randomizer.random() < 0.2:
                    continue
                entries.append(
                    validate_entry(
                        {
                            "date": (DAY - timedelta(days=29 - offset)).isoformat(),
                            "weight": randomizer.choice([None, None, 80, 81]),
                            "protein": randomizer.choice([None, 0, 150]),
                            "training_minutes": randomizer.choice([None, 0, 40]),
                        },
                        DAY,
                    )
                )
            before = deepcopy(entries)
            state = build_state(entries, settings, DAY)
            measured = [row for row in entries if row["weight"] is not None]
            with self.subTest(case=index):
                self.assertEqual(entries, before)
                self.assertEqual(state["summary"]["weight_count"], len(measured))
                for row in state["entries"]:
                    minimum = (date.fromisoformat(row["date"]) - timedelta(days=6)).isoformat()
                    sample = [
                        decimal(item["weight"])
                        for item in measured
                        if minimum <= item["date"] <= row["date"]
                    ]
                    self.assertEqual(row["weight_average_samples"], len(sample))
                    self.assertEqual(
                        row["weight_average"],
                        quantized(sum(sample) / len(sample)) if sample else None,
                    )
            state["settings"]["age"] = 99
            self.assertEqual(settings["age"], 35)
