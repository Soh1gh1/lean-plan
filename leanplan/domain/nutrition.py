"""Pure intake and food thermogenesis calculations."""

from __future__ import annotations

from .numbers import rounded
from .specification import MACRO_KCAL, MACRO_TEF


def macro_energy(entry: dict):
    if all(entry.get(key) is None for key in ("protein", "fat", "carbs")):
        return None
    return rounded(
        sum(entry[key] * factor for key, factor in MACRO_KCAL.items() if entry.get(key) is not None)
    )


def macro_tef(entry: dict):
    if all(entry.get(key) is None for key in ("protein", "fat", "carbs")):
        return None
    return rounded(
        sum(entry[key] * factor for key, factor in MACRO_TEF.items() if entry.get(key) is not None)
    )


def intake_energy(entry: dict):
    """A present manual value, including zero, takes precedence over macros."""
    override = entry.get("calorie_override")
    return rounded(override) if override is not None else macro_energy(entry)


def calorie_source(entry: dict):
    if entry.get("calorie_override") is not None:
        return "manual"
    return "macros" if macro_energy(entry) is not None else None
