"""Publish complete snapshots while the caller owns a SQLite write reservation."""

from __future__ import annotations

import sqlite3
import tempfile
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

from .database import SQLiteDatabase


class BackupManager:
    def __init__(self, database: SQLiteDatabase):
        self.database = database
        self._verified_daily = None

    def _daily_is_complete(self, path: Path) -> bool:
        # Check a preexisting snapshot once, then only if the file changes.
        info = path.stat()
        if not info.st_size:
            return False
        identity = (path, info.st_size, info.st_mtime_ns, info.st_ino)
        if self._verified_daily == identity:
            return True
        uri = path.absolute().as_uri() + "?mode=ro&immutable=1"
        try:
            with closing(sqlite3.connect(uri, uri=True)) as db:
                if db.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                    return False
                if not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='entries'"
                ).fetchone():
                    return False
        except sqlite3.DatabaseError as error:
            # A locked or inaccessible file is not evidence of corruption.
            primary_code = getattr(error, "sqlite_errorcode", 0) & 0xFF
            if primary_code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
                return False
            raise
        self._verified_daily = identity
        return True

    def create(self, today: date, *, force=False) -> Path:
        with self.database.transaction(write=True) as reservation:
            return self.create_reserved(reservation, today, force=force)

    def create_reserved(self, reservation, today: date, *, force=False) -> Path:
        if not reservation.in_transaction:
            raise RuntimeError("A backup requires an active write reservation.")
        folder = self.database.data_dir / "backups"
        folder.mkdir(exist_ok=True)
        suffix = datetime.now().strftime("%Y-%m-%d-%H%M%S-%f") if force else today.isoformat()
        destination = folder / f"leanplan-{suffix}.sqlite3"
        damaged = None
        if force:
            # A repeated wall-clock timestamp must still capture this operation.
            sequence = 1
            while destination.exists():
                destination = folder / f"leanplan-{suffix}-{sequence}.sqlite3"
                sequence += 1
        elif destination.exists():
            if self._daily_is_complete(destination):
                return destination
            if destination.stat().st_size:
                damaged = destination.with_suffix(f".{uuid4().hex}.damaged")
        with tempfile.NamedTemporaryFile(
            dir=folder, prefix=".leanplan-", suffix=".tmp", delete=False
        ) as pending:
            temporary = Path(pending.name)
        try:
            # The source needs its own read connection: backing up the connection
            # holding the write reservation would wait for its own transaction.
            with self.database.connect() as source, closing(sqlite3.connect(temporary)) as target:
                source.backup(target)
                if target.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                    raise sqlite3.DatabaseError(
                        "The safety backup did not pass its integrity check."
                    )
            if damaged:
                destination.rename(damaged)
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
        return destination
