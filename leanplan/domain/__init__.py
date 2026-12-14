"""Public domain API. Domain modules depend only on the standard library."""

from .energy import calculate_day, has_data
from .errors import EditConflictError, JournalChangedError, ValidationError
from .journal import build_state
from .numbers import number, rounded
from .nutrition import calorie_source, intake_energy, macro_energy, macro_tef
from .specification import DEFAULT_SETTINGS, model_contract
from .validation import validate_archive_id, validate_date, validate_entry, validate_settings

__all__ = [
    "DEFAULT_SETTINGS",
    "EditConflictError",
    "JournalChangedError",
    "ValidationError",
    "build_state",
    "calculate_day",
    "calorie_source",
    "has_data",
    "intake_energy",
    "macro_energy",
    "macro_tef",
    "model_contract",
    "number",
    "rounded",
    "validate_archive_id",
    "validate_date",
    "validate_entry",
    "validate_settings",
]
