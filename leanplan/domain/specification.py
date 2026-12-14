"""Immutable calculation and input rules shared with the browser contract."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from hashlib import sha256
from types import MappingProxyType

from .numbers import NUMERIC_TEXT_PATTERN, number
from .text import TRIM_CHARACTERS

MODEL_VERSION = 3
DEFAULT_MET = 2.25
DEFAULT_SETTINGS = MappingProxyType(
    {
        "name": "",
        "age": None,
        "height": None,
        "sex": None,
        "goal_weight": None,
        "training_met": DEFAULT_MET,
        "onboarding_done": False,
    }
)


@dataclass(frozen=True)
class NumericField:
    label: str
    minimum: float
    maximum: float
    integer: bool = False
    unit: str = ""

    def parse(self, value):
        return number(value, self.label, self.minimum, self.maximum, integer=self.integer)


ENTRY_FIELDS = MappingProxyType(
    {
        "weight": NumericField("Weight", 20, 500, unit="kg"),
        "protein": NumericField("Protein", 0, 1000, unit="g"),
        "fat": NumericField("Fat", 0, 1000, unit="g"),
        "carbs": NumericField("Carbohydrates", 0, 2000, unit="g"),
        "calorie_override": NumericField("Calories", 0, 50000, unit="kcal"),
        "training_minutes": NumericField("Training minutes", 0, 1440, unit="min"),
        "training_met": NumericField("MET", 1, 25, unit="MET"),
        "steps": NumericField("Steps", 0, 200000, integer=True),
        "steps_kcal": NumericField("Walking energy", 0, 20000, unit="kcal"),
    }
)
SETTINGS_FIELDS = MappingProxyType(
    {
        "age": NumericField("Age", 18, 120, integer=True, unit="years"),
        "height": NumericField("Height", 50, 250, unit="cm"),
        "goal_weight": NumericField("Goal weight", 20, 500, unit="kg"),
        "training_met": ENTRY_FIELDS["training_met"],
    }
)
EDITABLE_ENTRY_FIELDS = (*ENTRY_FIELDS, "note")
MEASURED_ENTRY_FIELDS = tuple(key for key in ENTRY_FIELDS if key != "training_met")
MACRO_KCAL = MappingProxyType({"protein": 4, "fat": 9, "carbs": 4})
MACRO_TEF = MappingProxyType({"protein": 1, "carbs": 0.3, "fat": 0.18})
BMR_COEFFICIENTS = MappingProxyType(
    {"weight": 10, "height": 6.25, "age": -5, "male": 5, "female": -161}
)
TRAINING_COEFFICIENTS = MappingProxyType({"resting_met": 1, "oxygen": 3.5, "divisor": 200})
TEXT_LIMITS = MappingProxyType({"name": 60, "note": 2000, "archive_name": 60})


def model_contract() -> dict:
    """Return a detached JSON-safe schema; callers cannot mutate domain rules."""
    contract = {
        "version": MODEL_VERSION,
        "numeric_pattern": NUMERIC_TEXT_PATTERN,
        "trim_characters": TRIM_CHARACTERS,
        "text_requires_unicode_scalars": True,
        "text_limits": dict(TEXT_LIMITS),
        "defaults": dict(DEFAULT_SETTINGS),
        "entry_fields": {key: asdict(spec) for key, spec in ENTRY_FIELDS.items()},
        "settings_fields": {key: asdict(spec) for key, spec in SETTINGS_FIELDS.items()},
        "macro_kcal": dict(MACRO_KCAL),
        "macro_tef": dict(MACRO_TEF),
        "bmr": dict(BMR_COEFFICIENTS),
        "training": dict(TRAINING_COEFFICIENTS),
    }
    serialized = json.dumps(contract, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {**contract, "id": sha256(serialized).hexdigest()}
