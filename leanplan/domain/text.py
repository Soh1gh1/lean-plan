"""Explicit text normalization rules shared with the browser contract."""

from __future__ import annotations

from .errors import ValidationError

# Preserve Python's existing whitespace behavior explicitly. JavaScript trim()
# treats U+0085/U+001C differently and additionally removes U+FEFF.
TRIM_CHARACTERS = (
    "\u0009\u000a\u000b\u000c\u000d\u001c\u001d\u001e\u001f\u0020\u0085\u00a0"
    "\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)


def trim_text(value: str) -> str:
    return value.strip(TRIM_CHARACTERS)


def normalize_text(value, limit: int, error: str, *, required=False) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise ValidationError(error)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValidationError("Text contains an incomplete Unicode character.") from None
    result = trim_text(value)
    if required and not result:
        raise ValidationError(error)
    return result
