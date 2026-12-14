"""Serialize a captured journal snapshot without querying storage again."""

from __future__ import annotations

import csv
import io

CSV_COLUMNS = (
    ("date", "Date"),
    ("weight", "Weight, kg"),
    ("protein", "Protein, g"),
    ("fat", "Fat, g"),
    ("carbs", "Carbs, g"),
    ("calories", "Calories, kcal"),
    ("training_minutes", "Training, minutes"),
    ("steps", "Steps"),
    ("steps_kcal", "Walking, kcal"),
    ("bmr", "BMR"),
    ("training_kcal", "Training, kcal"),
    ("tef", "TEF"),
    ("tdee", "Expenditure, kcal"),
    ("deficit", "Deficit, kcal"),
    ("entered_late", "Late entry"),
    ("first_recorded_on", "First recorded on"),
    ("calculated_calories", "Calculated calories, kcal"),
    ("calorie_override", "Manual calories, kcal"),
    ("calories_source", "Calories source"),
    ("note", "Note"),
)


def csv_export(snapshot: dict) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter=";")
    writer.writerow([label for _, label in CSV_COLUMNS])
    for entry in snapshot["entries"]:
        row = {
            "calculated_calories": entry.get("calories"),
            "calories_source": "macros" if entry.get("calories") is not None else None,
            **entry,
        }
        values = [row.get(key, "") for key, _ in CSV_COLUMNS]
        if isinstance(values[-1], str) and values[-1].lstrip().startswith(("=", "+", "-", "@")):
            values[-1] = "'" + values[-1]
        writer.writerow(values)
    return stream.getvalue().encode("utf-8-sig")
