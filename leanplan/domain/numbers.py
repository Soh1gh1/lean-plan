"""Finite numeric input and consistent rounding."""

from __future__ import annotations

import math
import re

from .errors import ValidationError
from .text import trim_text

NUMERIC_TEXT_PATTERN = r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$"


def number(value, label, low, high, *, integer=False):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValidationError(f"{label}: enter a number.")
    try:
        text = trim_text(str(value)).replace(",", ".")
        if not re.fullmatch(NUMERIC_TEXT_PATTERN, text):
            raise ValueError
        result = float(text)
    except (ValueError, TypeError):
        raise ValidationError(f"{label}: enter a number.") from None
    if not math.isfinite(result) or not low <= result <= high:
        raise ValidationError(f"{label}: enter a value between {low} and {high}.")
    if integer and result != int(result):
        raise ValidationError(f"{label}: enter a whole number.")
    return int(result) if integer else result


def rounded(value, *, magnitude=0):
    """Round half away from zero, consistently with the live JS model."""
    if value is None:
        return None
    scaled = abs(value) * 1000
    tolerance = 4 * 2**-52 * max(1, scaled, magnitude * 1000)
    result = math.floor(scaled + 0.5 + tolerance) / 1000
    return (-result if value < 0 else result) if result else 0


def rounded_difference(left, right):
    if left is None or right is None:
        return None
    # Subtracting similar numbers leaves rounding noise on the scale of the
    # operands, even when the resulting balance or weight change is tiny.
    return rounded(left - right, magnitude=max(abs(left), abs(right)))
