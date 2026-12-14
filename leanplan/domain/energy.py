"""Pure energy estimates for a single date."""

from __future__ import annotations

from .numbers import rounded, rounded_difference
from .nutrition import calorie_source, intake_energy, macro_energy, macro_tef
from .specification import (
    BMR_COEFFICIENTS,
    DEFAULT_MET,
    MEASURED_ENTRY_FIELDS,
    TRAINING_COEFFICIENTS,
)


def calculate_day(
    entry: dict, settings: dict, weight: float | None, *, assume_empty_intake=False
) -> dict:
    """BMR + net training energy + explicitly entered walking energy + TEF.

    F (STEPS KCAL) and G (DAILY DEFICIT) were blank in the workbook.
    Step count is retained as a measurement, never silently converted to kcal.
    """
    bmr = None
    if (
        weight is not None
        and settings["age"] is not None
        and settings["age"] >= 18
        and settings["height"] is not None
        and settings["sex"] in ("male", "female")
    ):
        coefficients = BMR_COEFFICIENTS
        bmr = (
            coefficients["weight"] * weight
            + coefficients["height"] * settings["height"]
            + coefficients["age"] * settings["age"]
            + coefficients[settings["sex"]]
        )
        if bmr <= 0:
            bmr = None
    calories = intake_energy(entry)
    tef = macro_tef(entry)
    minutes = entry.get("training_minutes")
    met = entry.get("training_met") if entry.get("training_met") is not None else DEFAULT_MET
    training_rules = TRAINING_COEFFICIENTS
    training = (
        minutes
        * (met - training_rules["resting_met"])
        * training_rules["oxygen"]
        * weight
        / training_rules["divisor"]
        if minutes is not None and weight is not None
        else (0 if minutes == 0 else None)
    )
    walking = entry.get("steps_kcal")
    tdee = (
        bmr + sum(value for value in (training, walking, tef) if value is not None)
        if bmr is not None
        else None
    )
    # Today's live balance starts at the full-day expenditure before food is logged.
    # Keep missing food measurements unknown; historical days require recorded intake.
    balance_intake = 0 if assume_empty_intake and calories is None else calories
    return {
        **entry,
        "calories": calories,
        "effective_weight": weight,
        "bmr": rounded(bmr),
        "calculated_calories": macro_energy(entry),
        "calories_source": calorie_source(entry),
        "bmr_formula": "mifflin_st_jeor",
        "training_kcal": rounded(training),
        "tef": rounded(tef),
        "tdee": rounded(tdee),
        "deficit": rounded_difference(tdee, balance_intake),
        "training_met_used": met,
        "has_data": has_data(entry),
    }


def has_data(entry: dict) -> bool:
    return any(entry.get(key) is not None for key in MEASURED_ENTRY_FIELDS) or bool(
        entry.get("note")
    )
