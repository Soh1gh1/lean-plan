"""Domain errors accepted at application boundaries."""

from __future__ import annotations


class ValidationError(ValueError):
    pass


class JournalChangedError(ValidationError):
    """A command belongs to a journal generation that has since been reset."""


class EditConflictError(ValidationError):
    """An edited field changed since the client captured its original value."""
