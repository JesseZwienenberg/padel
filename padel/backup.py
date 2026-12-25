"""A backup of everything the app stores, as one SQLite file. No UI.

The file is a complete padel database (schema and all tables), whatever database the app itself runs on.
So putting it back needs nothing special: as `data/padel.db` it is the local database, and
`scripts/migrate_to_cloud.py --source sqlite:///<file> --target <DATABASE_URL>` copies it into another one.
"""
from __future__ import annotations

import tempfile
from datetime import date
from pathlib import Path

import sqlalchemy as sa

from padel import db
from padel.core.db import upgrade

CHUNK = 500


class BackupError(Exception):
    """The file is not a faithful copy: it must not be handed out as a backup."""


def filename(today: date | None = None) -> str:
    return f"padel-backup-{today or date.today():%Y-%m-%d}.db"


def _by_empty_json(table: sa.Table, rows: list[dict]) -> dict[tuple, list[dict]]:
    """{the JSON columns that are empty: those rows, without them}. A None in a JSON column would be written as
    the text "null" instead of being left empty."""
    names = [c.name for c in table.columns if isinstance(c.type, sa.JSON)]
    out: dict[tuple, list[dict]] = {}
    for row in rows:
        empty = tuple(n for n in names if row[n] is None)
        out.setdefault(empty, []).append({k: v for k, v in row.items() if k not in empty})
    return out


def make(url: str | None = None) -> bytes:
    """The backup of the database at `url` (default: the app's own), which is only read. Every table is
    counted afterwards; a difference raises BackupError."""
    tables = list(db.Base.metadata.sorted_tables)       # parents before children
    source = db.get_engine(url or db.database_url())
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "backup.db"
        target = sa.create_engine(f"sqlite:///{path.as_posix()}")
        try:
            upgrade(target)         # the migrations make the schema, so the app accepts the file as its own
            with source.connect() as src, target.begin() as dst:
                for t in tables:
                    rows = [dict(r) for r in src.execute(sa.select(t)).mappings()]
                    for empty, part in _by_empty_json(t, rows).items():
                        insert = sa.insert(t).values({name: sa.null() for name in empty}) if empty else sa.insert(t)
                        for i in range(0, len(part), CHUNK):
                            dst.execute(insert, part[i:i + CHUNK])
                    n = dst.execute(sa.select(sa.func.count()).select_from(t)).scalar()
                    if n != len(rows):
                        raise BackupError(f"{t.name}: {len(rows)} rows in the database, {n} in the backup.")
        finally:
            target.dispose()
        return path.read_bytes()
