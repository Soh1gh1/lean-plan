"""SQL statements and serialization; transaction policy belongs to the unit of work."""

from __future__ import annotations

import json

from leanplan.domain import validate_settings


class SQLiteJournalRepository:
    def __init__(self, connection):
        self.connection = connection
        self.dirty = False

    def _write(self, sql, parameters=()):
        cursor = self.connection.execute(sql, parameters)
        self.dirty = True
        return cursor

    def settings(self):
        saved = self.connection.execute("SELECT value FROM settings WHERE id=1").fetchone()
        return validate_settings({}, json.loads(saved[0]))

    def entries(self):
        return [dict(row) for row in self.connection.execute("SELECT * FROM entries ORDER BY date")]

    def entry(self, day):
        row = self.connection.execute("SELECT * FROM entries WHERE date=?", (day,)).fetchone()
        return dict(row) if row is not None else None

    def metadata(self, key, default=None):
        row = self.connection.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
        return row[0] if row is not None else default

    def entry_epochs(self):
        return {
            row["key"].removeprefix("entry_epoch:"): row["value"]
            for row in self.connection.execute(
                "SELECT key,value FROM metadata WHERE key GLOB 'entry_epoch:*'"
            )
        }

    def clear_entry_epochs(self):
        self._write("DELETE FROM metadata WHERE key GLOB 'entry_epoch:*'")

    def set_metadata(self, key, value):
        self._write("INSERT OR REPLACE INTO metadata(key,value) VALUES(?,?)", (key, value))

    def delete_metadata(self, key):
        self._write("DELETE FROM metadata WHERE key=?", (key,))

    def move_start_earlier(self, day):
        self._write("UPDATE metadata SET value=MIN(value,?) WHERE key='journal_start'", (day,))

    def bump_revision(self):
        self._write("UPDATE metadata SET value=CAST(value AS INTEGER)+1 WHERE key='revision'")

    def archives(self):
        rows = self.connection.execute(
            "SELECT id,name,start_date,end_date,created_at,summary FROM archives ORDER BY id DESC"
        )
        return [{**dict(row), "summary": json.loads(row["summary"])} for row in rows]

    def archive(self, archive_id):
        row = self.connection.execute(
            "SELECT snapshot FROM archives WHERE id=?", (archive_id,)
        ).fetchone()
        return json.loads(row[0]) if row is not None else None

    def all_archives(self):
        return [
            json.loads(row[0])
            for row in self.connection.execute("SELECT snapshot FROM archives ORDER BY id")
        ]

    def save_archive(self, snapshot, recorded_at):
        cursor = self._write(
            "INSERT INTO archives(name,start_date,end_date,created_at,summary,snapshot) VALUES(?,?,?,?,?,?)",
            (
                snapshot["name"],
                snapshot["start_date"],
                snapshot["end_date"],
                recorded_at,
                json.dumps(snapshot["summary"]),
                json.dumps(snapshot),
            ),
        )
        frozen = {**snapshot, "id": cursor.lastrowid}
        self._write(
            "UPDATE archives SET snapshot=? WHERE id=?", (json.dumps(frozen), cursor.lastrowid)
        )
        return cursor.lastrowid

    def save_entry(self, entry, recorded_at):
        columns = (
            "date",
            "weight",
            "calories",
            "training_minutes",
            "training_met",
            "steps",
            "steps_kcal",
            "note",
            "protein",
            "fat",
            "carbs",
            "entered_late",
            "first_recorded_on",
            "calorie_override",
        )
        values = [entry[key] for key in columns] + [recorded_at, recorded_at]
        self._write(
            """
            INSERT INTO entries(date,weight,calories,training_minutes,training_met,steps,steps_kcal,note,
                                protein,fat,carbs,entered_late,first_recorded_on,calorie_override,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(date) DO UPDATE SET
            weight=excluded.weight,calories=excluded.calories,training_minutes=excluded.training_minutes,
            training_met=excluded.training_met,steps=excluded.steps,steps_kcal=excluded.steps_kcal,
            note=excluded.note,protein=excluded.protein,fat=excluded.fat,carbs=excluded.carbs,
            calorie_override=excluded.calorie_override,entered_late=excluded.entered_late,
            first_recorded_on=excluded.first_recorded_on,updated_at=excluded.updated_at
        """,
            values,
        )

    def save_settings(self, settings, today, recorded_at, *, update_met):
        self._write(
            "UPDATE settings SET value=? WHERE id=1", (json.dumps(settings, ensure_ascii=False),)
        )
        if update_met:
            self._write(
                "UPDATE entries SET training_met=?,updated_at=? WHERE date=?",
                (settings["training_met"], recorded_at, today),
            )

    def delete_entry(self, day):
        return self._write("DELETE FROM entries WHERE date=?", (day,)).rowcount > 0

    def delete_before(self, day):
        self._write("DELETE FROM entries WHERE date<?", (day,))

    def clear_entries(self):
        self._write("DELETE FROM entries")

    def clear_archives(self):
        self._write("DELETE FROM archives")
