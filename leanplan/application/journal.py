"""Journal use cases. Each command captures its date once and commits as one unit."""

from __future__ import annotations

import json
import math
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from uuid import uuid4

from leanplan.domain import (
    EditConflictError,
    JournalChangedError,
    ValidationError,
    build_state,
    calorie_source,
    has_data,
    intake_energy,
    macro_energy,
    validate_archive_id,
    validate_date,
    validate_entry,
    validate_settings,
)
from leanplan.domain.specification import EDITABLE_ENTRY_FIELDS, ENTRY_FIELDS
from leanplan.domain.validation import validate_archive_name

from .ports import JournalRepository, UnitOfWork


class JournalService:
    def __init__(
        self,
        unit_of_work: UnitOfWork,
        today_provider=date.today,
        now_provider=datetime.now,
        identity_provider=lambda: uuid4().hex,
    ):
        self.unit_of_work = unit_of_work
        self.today = today_provider
        self.now = now_provider
        self.new_identity = identity_provider

    @staticmethod
    def _baseline(repository: JournalRepository):
        value = repository.metadata("baseline")
        return json.loads(value) if value is not None else None

    def settings(self):
        with self.unit_of_work.read() as repository:
            return repository.settings()

    def entries(self):
        with self.unit_of_work.read() as repository:
            return repository.entries()

    @contextmanager
    def _write(self, expected_journal):
        with self.unit_of_work.write() as transaction:
            if (
                expected_journal is not None
                and transaction.journal.metadata("journal_id") != expected_journal
            ):
                raise JournalChangedError(
                    "This journal was reset in another window. Review your unsaved edits before continuing."
                )
            yield transaction

    def state(self):
        today = self.today()
        with self.unit_of_work.read() as repository:
            entries, settings = repository.entries(), repository.settings()
            baseline = self._baseline(repository)
            metadata = {
                "baseline": baseline,
                "archives": repository.archives(),
                "journal_start": repository.metadata("journal_start"),
                "revision": int(repository.metadata("revision", "0")),
                "journal_id": repository.metadata("journal_id"),
                "entry_epochs": repository.entry_epochs(),
            }
        return {**build_state(entries, settings, today, baseline=baseline), **metadata}

    @staticmethod
    def _assert_active_date(repository, day):
        if day < repository.metadata("journal_start") and repository.archives():
            raise ValidationError("This date belongs to a closed period. Archives are read-only.")

    @staticmethod
    def _check_entry_epoch(repository, day, expected=...):
        if expected is Ellipsis:
            return
        if expected is not None and (
            not isinstance(expected, str)
            or len(expected) != 32
            or any(character not in "0123456789abcdef" for character in expected)
        ):
            raise ValidationError("Invalid day identity.")
        if repository.metadata(f"entry_epoch:{day}") != expected:
            raise EditConflictError(
                "This day was deleted in another window. Review your unsaved edits before continuing."
            )

    @staticmethod
    def _prepare_entry(repository, day, changes, today, *, settings=None):
        existing = repository.entry(day)
        merged = {key: existing.get(key) for key in ENTRY_FIELDS} if existing else {}
        merged.update({key: changes[key] for key in EDITABLE_ENTRY_FIELDS if key in changes})
        entry = validate_entry({"date": day, **merged}, today)
        if existing and "note" not in changes:
            # Hidden legacy notes may predate the current length and trimming rules.
            entry["note"] = existing.get("note") or ""
        # A missing MET in an old row already has a fixed calculation fallback.
        # Only new records and explicit resets inherit the current preference.
        if entry["training_met"] is None and (not existing or "training_met" in changes):
            entry["training_met"] = (settings or repository.settings())["training_met"]
        entry["entered_late"] = int(
            bool(existing and existing["entered_late"]) or day < today.isoformat()
        )
        entry["first_recorded_on"] = (
            existing.get("first_recorded_on") if existing else None
        ) or today.isoformat()
        return entry

    @staticmethod
    def _check_expected(payload, current, desired, fields):
        """Compare edited fields under the write reservation; equal replays are safe."""
        if "expected" not in payload:
            return
        expected = payload["expected"]
        if not isinstance(expected, dict) or set(expected) != set(fields):
            raise ValidationError("Original values must match the edited fields.")
        for field in fields:
            value = expected[field]
            if not isinstance(value, (str, int, float, bool, type(None))) or (
                isinstance(value, float) and not math.isfinite(value)
            ):
                raise ValidationError("Invalid original field value.")
            if current.get(field) != value and current.get(field) != desired[field]:
                raise EditConflictError(
                    f"The {field.replace('_', ' ')} value changed in another window. "
                    "Review and copy your unsaved edits before discarding them and reloading."
                )

    def save_entry(self, payload, *, expected_journal=None):
        today = self.today()
        if not isinstance(payload, dict):
            raise ValidationError("Invalid journal entry.")
        if payload.get("calories") not in (None, ""):
            raise ValidationError("Use calorie_override for manual calories.")
        day = validate_date(payload.get("date"), today)
        with self._write(expected_journal) as transaction:
            repository = transaction.journal
            self._assert_active_date(repository, day)
            self._check_entry_epoch(repository, day, payload.get("expected_epoch", ...))
            entry = self._prepare_entry(repository, day, payload, today)
            fields = [key for key in EDITABLE_ENTRY_FIELDS if key in payload]
            existing = repository.entry(day) or {}
            current = {key: existing.get(key) for key in EDITABLE_ENTRY_FIELDS}
            current["note"] = current["note"] or ""
            self._check_expected(payload, current, entry, fields)
            receipt = {"entity": f"entry:{day}", "fields": {key: entry[key] for key in fields}}
            if not any(current[key] != entry[key] for key in fields):
                return receipt
            transaction.backup(today)
            repository.save_entry(entry, self.now().isoformat(timespec="seconds"))
            repository.move_start_earlier(day)
            repository.bump_revision()
            return receipt

    def save_settings(self, payload, *, expected_journal=None):
        today = self.today()
        with self._write(expected_journal) as transaction:
            repository = transaction.journal
            current = repository.settings()
            settings = validate_settings(payload, current)
            fields = [key for key in settings if key in payload]
            self._check_expected(payload, current, settings, fields)
            receipt = {"entity": "settings", "fields": {key: settings[key] for key in fields}}
            today_entry = repository.entry(today.isoformat())
            update_met = "training_met" in fields and bool(
                today_entry and today_entry["training_met"] != settings["training_met"]
            )
            if settings == current and not update_met:
                return receipt
            transaction.backup(today)
            repository.save_settings(
                settings,
                today.isoformat(),
                self.now().isoformat(timespec="seconds"),
                update_met=update_met,
            )
            repository.bump_revision()
            return receipt

    def onboard(self, payload, *, expected_journal=None):
        today = self.today()
        if not isinstance(payload, dict):
            raise ValidationError("Invalid profile data.")
        profile = payload.get("settings", {})
        if not isinstance(profile, dict):
            raise ValidationError("Invalid profile settings.")
        with self._write(expected_journal) as transaction:
            repository = transaction.journal
            settings = validate_settings(
                {**profile, "onboarding_done": True}, repository.settings()
            )
            entry = None
            if payload.get("weight") not in (None, ""):
                self._assert_active_date(repository, today.isoformat())
                changes = {"weight": payload["weight"]}
                if "training_met" in profile:
                    changes["training_met"] = settings["training_met"]
                entry = self._prepare_entry(
                    repository, today.isoformat(), changes, today, settings=settings
                )
            transaction.backup(today)
            recorded_at = self.now().isoformat(timespec="seconds")
            repository.save_settings(
                settings, today.isoformat(), recorded_at, update_met="training_met" in profile
            )
            if entry is not None:
                repository.save_entry(entry, recorded_at)
                repository.move_start_earlier(entry["date"])
            repository.bump_revision()

    def archive(self, archive_id):
        archive_id = validate_archive_id(archive_id)
        with self.unit_of_work.read() as repository:
            snapshot = repository.archive(archive_id)
        if snapshot is None:
            raise ValidationError("This archive was not found.")
        return snapshot

    @staticmethod
    def _check_confirmation(repository, expected_revision):
        """Check the snapshot the user reviewed while holding the writer reservation."""
        if expected_revision is Ellipsis:
            return
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValidationError("Invalid journal revision.")
        if expected_revision != int(repository.metadata("revision", "0")):
            raise EditConflictError(
                "The journal changed. Close this dialog and review the updated journal first."
            )

    def archive_period(self, payload, *, expected_journal=None):
        today = self.today()
        if not isinstance(payload, dict):
            raise ValidationError("Invalid archive request.")
        name = validate_archive_name(payload.get("name", ""))
        boundary = today.isoformat()
        if (
            "end_date" in payload
            and validate_date(payload["end_date"], today) != (today - timedelta(days=1)).isoformat()
        ):
            raise EditConflictError(
                "The day changed while this confirmation was open. Reopen the archive dialog before continuing."
            )
        with self._write(expected_journal) as transaction:
            repository = transaction.journal
            self._check_confirmation(repository, payload.get("expected_revision", ...))
            rows = [row for row in repository.entries() if row["date"] < boundary]
            if not any(has_data(row) for row in rows):
                raise ValidationError("There are no completed days to archive yet.")
            baseline = self._baseline(repository)
            start, end = (
                repository.metadata("journal_start"),
                (today - timedelta(days=1)).isoformat(),
            )
            snapshot = {
                **build_state(
                    rows,
                    repository.settings(),
                    date.fromisoformat(end),
                    baseline=baseline,
                    estimate_today=False,
                ),
                "journal_start": start,
                "baseline": baseline,
                "name": name,
                "start_date": start,
                "end_date": end,
                "read_only": True,
            }
            transaction.backup(today, force=True)
            archive_id = repository.save_archive(snapshot, self.now().isoformat(timespec="seconds"))
            repository.delete_before(boundary)
            repository.set_metadata("journal_start", boundary)
            if snapshot["summary"]["latest_weight"] is not None:
                repository.set_metadata(
                    "baseline",
                    json.dumps(
                        {
                            "weight": snapshot["summary"]["latest_weight"],
                            "date": snapshot["summary"]["latest_weight_date"],
                        }
                    ),
                )
            repository.bump_revision()
            return archive_id

    def delete_entry(
        self, day, *, expected_journal=None, expected_epoch=..., expected_revision=...
    ):
        today = self.today()
        day = validate_date(day, today)
        with self._write(expected_journal) as transaction:
            repository = transaction.journal
            self._assert_active_date(repository, day)
            self._check_entry_epoch(repository, day, expected_epoch)
            self._check_confirmation(repository, expected_revision)
            if repository.entry(day) is None:
                raise ValidationError("This journal entry was not found.")
            transaction.backup(today, force=True)
            repository.delete_entry(day)
            repository.set_metadata(f"entry_epoch:{day}", self.new_identity())
            repository.bump_revision()

    def clear_history(self, *, expected_journal=None, expected_revision=...):
        today = self.today()
        with self._write(expected_journal) as transaction:
            repository = transaction.journal
            self._check_confirmation(repository, expected_revision)
            transaction.backup(today, force=True)
            repository.clear_entries()
            repository.clear_entry_epochs()
            repository.clear_archives()
            repository.delete_metadata("baseline")
            repository.set_metadata("journal_start", today.isoformat())
            repository.set_metadata("journal_id", self.new_identity())
            repository.bump_revision()

    def backup(self, force=False):
        today = self.today()
        with self.unit_of_work.write() as transaction:
            return transaction.backup(today, force=force)

    def export(self):
        with self.unit_of_work.read() as repository:
            return {
                "format": "leanplan",
                "version": 4,
                "exported_at": self.now().isoformat(timespec="seconds"),
                "settings": repository.settings(),
                "entries": [
                    {
                        **row,
                        "calories": intake_energy(row),
                        "calculated_calories": macro_energy(row),
                        "calories_source": calorie_source(row),
                    }
                    for row in repository.entries()
                ],
                "journal_start": repository.metadata("journal_start"),
                "baseline": self._baseline(repository),
                "archives": repository.all_archives(),
            }
