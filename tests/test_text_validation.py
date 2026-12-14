"""Text accepted by the model must be serializable before any storage mutation."""

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from leanplan.domain import ValidationError, validate_entry, validate_settings
from leanplan.domain.text import TRIM_CHARACTERS, trim_text
from leanplan.domain.validation import validate_archive_name
from leanplan.store import Store

DAY = date(2026, 11, 16)


class TextValidationTests(unittest.TestCase):
    def test_explicit_whitespace_contract_preserves_existing_python_normalization(self):
        for character in TRIM_CHARACTERS + "\ufeff\u200b":
            value = character + "Alex" + character
            with self.subTest(character=ord(character)):
                self.assertEqual(trim_text(value), value.strip())

    def test_unpaired_surrogates_are_rejected_at_every_text_boundary(self):
        for value in ("\ud800", "\udfff", "before\ud800after"):
            for validate in (
                lambda: validate_settings({"name": value}),
                lambda: validate_entry({"date": DAY.isoformat(), "note": value}, DAY),
                lambda: validate_archive_name(value),
            ):
                with self.subTest(value=repr(value)), self.assertRaises(ValidationError):
                    validate()

    def test_invalid_text_is_rejected_before_a_backup_or_write(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder), lambda: DAY)
            before = store.state()
            with patch("leanplan.persistence.backups.BackupManager.create_reserved") as backup:
                with self.assertRaises(ValidationError):
                    store.save_settings({"name": "\ud800"})
                backup.assert_not_called()
            self.assertEqual(store.state(), before)
