"""Validate commands without consulting storage, the network, or the UI."""

from __future__ import annotations

from datetime import date

from .errors import ValidationError
from .nutrition import intake_energy
from .specification import DEFAULT_MET, DEFAULT_SETTINGS, ENTRY_FIELDS, SETTINGS_FIELDS, TEXT_LIMITS
from .text import normalize_text


def validate_date(value: str, today: date | None = None) -> str:
    try:
        parsed = date.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValidationError("Enter a valid date.") from None
    if parsed.isoformat() != value or parsed < date(1900, 1, 1):
        raise ValidationError("Enter a valid date.")
    if parsed > (today or date.today()):
        raise ValidationError("Future days cannot have actual records yet.")
    return value


def validate_entry(payload: dict, today=None, *, historical=False) -> dict:
    if not isinstance(payload, dict):
        raise ValidationError("Invalid journal entry.")
    result = {"date": validate_date(payload.get("date"), today)}
    if payload.get("calories") not in (None, ""):
        raise ValidationError("Use calorie_override for manual calories.")
    for key, spec in ENTRY_FIELDS.items():
        result[key] = spec.parse(payload.get(key))
    result["note"] = normalize_text(
        payload.get("note", ""), TEXT_LIMITS["note"], "Notes can contain up to 2,000 characters."
    )
    result["calories"] = intake_energy(result)
    return result


def validate_settings(payload: dict, current=None) -> dict:
    if not isinstance(payload, dict):
        raise ValidationError("Invalid settings format.")
    result = {key: (current or {}).get(key, default) for key, default in DEFAULT_SETTINGS.items()}
    for key, spec in SETTINGS_FIELDS.items():
        if key in payload:
            result[key] = spec.parse(payload[key])
    if result["training_met"] is None:
        result["training_met"] = DEFAULT_MET
    if "name" in payload:
        result["name"] = normalize_text(
            payload["name"], TEXT_LIMITS["name"], "Your name can contain up to 60 characters."
        )
    if "sex" in payload:
        if payload["sex"] not in (None, "male", "female"):
            raise ValidationError("Invalid calculation mode.")
        result["sex"] = payload["sex"]
    if "onboarding_done" in payload:
        if not isinstance(payload["onboarding_done"], bool):
            raise ValidationError("Invalid setup status.")
        result["onboarding_done"] = payload["onboarding_done"]
    return result


def validate_archive_id(value) -> int:
    """SQLite INTEGER keys are positive, exact, signed 64-bit integers."""
    if isinstance(value, bool):
        raise ValidationError("This archive was not found.")
    if isinstance(value, int):
        result = value
    elif isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 19:
        result = int(value)
    else:
        raise ValidationError("This archive was not found.")
    if not 1 <= result <= 2**63 - 1:
        raise ValidationError("This archive was not found.")
    return result


def validate_archive_name(value) -> str:
    return normalize_text(
        value,
        TEXT_LIMITS["archive_name"],
        f"Name this period (up to {TEXT_LIMITS['archive_name']} characters).",
        required=True,
    )
