"""Copy your local padel data (the SQLite database) into another database.

    python scripts/migrate_to_cloud.py --target <DATABASE_URL>

What it does:

1. Brings the target's schema up to date (the same migrations the app runs).
2. Copies every table. Rows are matched on their primary key: rows the target
   doesn't have are added, identical rows are left alone. So running it twice
   is safe: the second run adds nothing.
3. Prints the row counts before and after.

Your local data is only read. (One exception: a local database from before
migrations existed gets the same one-time upgrade the app does at startup.)

If the target already holds *different* data under the same keys (for example
the app was started on it and you changed a setting there), nothing is
written and you are told so. Then choose:
    --overwrite     your local copy wins for those rows
    --keep-target   leave those rows as they are in the target

Other options:
    --source URL    copy from another database (default: the local SQLite file)
    --dry-run       show what would happen without writing anything
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import sqlalchemy as sa  # noqa: E402

from padel import db  # noqa: E402
from padel.core import config  # noqa: E402
from padel.core.db import normalize_url, upgrade  # noqa: E402

CHUNK = 500
# Parents before children (players before matches, matches before annotations, ...).
TABLES: list[sa.Table] = list(db.Base.metadata.sorted_tables)


class MigrationError(Exception):
    """Something the user has to decide or fix; nothing was written."""


def _coerce(table: sa.Table, row: dict) -> dict:
    """A source row with every value in its column's type. SQLite stores
    whatever it is given (a number as text, 1.0 in an integer column);
    Postgres does not accept that."""
    out = {}
    for col in table.columns:
        v = row.get(col.name)
        if v is not None:
            try:
                if isinstance(col.type, sa.Boolean):
                    v = bool(v)
                elif isinstance(col.type, sa.Float):
                    v = float(v) if v != "" else None
                elif isinstance(col.type, sa.Integer):
                    v = int(v) if v != "" else None
                elif isinstance(col.type, sa.String):     # also Text
                    v = str(v)
            except (TypeError, ValueError) as exc:
                raise MigrationError(
                    f"{table.name}: a row has a value in '{col.name}' that is not "
                    f"a valid {col.type}: {v!r}") from exc
        out[col.name] = v
    return out


def _key(table: sa.Table, row: dict) -> tuple:
    return tuple(row[c.name] for c in table.primary_key.columns)


def _rows(conn, table: sa.Table) -> dict:
    """Every row of ``table`` by primary key."""
    rows = (_coerce(table, dict(r)) for r in conn.execute(sa.select(table)).mappings())
    return {_key(table, r): r for r in rows}


def _counts(conn) -> dict[str, int]:
    return {t.name: conn.execute(sa.select(sa.func.count()).select_from(t)).scalar()
            for t in TABLES}


def _table(title: str, before: dict, after: dict | None, out) -> None:
    out(title)
    width = max(len(n) for n in before)
    for name, n in before.items():
        line = f"  {name:<{width}}  {n:>7}"
        if after is not None:
            line += f"  ->  {after[name]:>7}"
        out(line)


def _engine(url: str) -> sa.Engine:
    kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    return sa.create_engine(url, pool_pre_ping=True, **kwargs)


def migrate(target_url: str, source_url: str | None = None, overwrite: bool = False,
            keep_target: bool = False, dry_run: bool = False, out=print) -> dict:
    """Copy everything from the source database into the target. Returns a
    summary dict; raises ``MigrationError`` when nothing could safely be done."""
    if overwrite and keep_target:
        raise MigrationError("Choose either --overwrite or --keep-target, not both.")
    if source_url is None:
        if not config.DB_PATH.is_file() and not config.LEGACY_DB_PATH.is_file():
            raise MigrationError(f"No local database found at {config.DB_PATH}")
        source_url = config.default_database_url()
    source_url, target_url = normalize_url(source_url), normalize_url(target_url)
    if source_url == target_url:
        raise MigrationError("The source and the target are the same database.")
    if source_url.startswith("sqlite:///") and not Path(source_url[len("sqlite:///"):]).is_file():
        raise MigrationError(f"No database found at {source_url[len('sqlite:///'):]}")

    source, target = _engine(source_url), _engine(target_url)
    try:
        upgrade(source)
        upgrade(target)
        return _run(source, target, overwrite, keep_target, dry_run, out)
    finally:
        source.dispose()
        target.dispose()


def _run(source, target, overwrite, keep_target, dry_run, out) -> dict:
    with source.connect() as src:
        data = {t.name: _rows(src, t) for t in TABLES}
        source_counts = _counts(src)

    out(f"Source: {source.url.render_as_string(hide_password=True)}")
    out(f"Target: {target.url.render_as_string(hide_password=True)}")
    out("")
    _table("Source rows:", source_counts, None, out)
    out("")

    with target.begin() as dst:
        before = _counts(dst)
        existing = {t.name: _rows(dst, t) for t in TABLES}

        new, conflicts = {}, {}
        for t in TABLES:
            new[t.name] = [r for k, r in data[t.name].items() if k not in existing[t.name]]
            conflicts[t.name] = [r for k, r in data[t.name].items()
                                 if k in existing[t.name] and existing[t.name][k] != r]
        clashing = {name: len(rows) for name, rows in conflicts.items() if rows}
        if clashing and not (overwrite or keep_target):
            raise MigrationError(
                "The target already has different data under the same keys "
                f"({', '.join(f'{n}: {c}' for n, c in clashing.items())}). Nothing was "
                "changed.\nUse an empty database, or run again with --overwrite (your "
                "local copy wins) or --keep-target (those rows stay as they are).")

        try:
            for t in TABLES:
                pks = [c.name for c in t.primary_key.columns]
                inserts = new[t.name]
                for i in range(0, len(inserts), CHUNK):
                    dst.execute(sa.insert(t), inserts[i:i + CHUNK])
                for r in (conflicts[t.name] if overwrite else []):
                    where = sa.and_(*(t.c[k] == r[k] for k in pks))
                    dst.execute(sa.update(t).where(where),
                                {k: v for k, v in r.items() if k not in pks})
        except sa.exc.IntegrityError as exc:
            raise MigrationError(
                f"The target already holds some of the same data under other ids "
                f"(for example a match or player imported there directly). Nothing was "
                f"changed. Use an empty database.\n({str(exc.orig).strip()})") from exc

        if dst.dialect.name == "postgresql":
            # New ids must continue after the copied ones.
            for t in TABLES:
                pks = list(t.primary_key.columns)
                if len(pks) == 1 and pks[0].name == "id" and isinstance(pks[0].type, sa.Integer):
                    dst.execute(sa.text(
                        f"SELECT setval(pg_get_serial_sequence('{t.name}', 'id'), "
                        f"COALESCE((SELECT MAX(id) FROM {t.name}), 1), "
                        f"(SELECT MAX(id) FROM {t.name}) IS NOT NULL)"))

        after = _counts(dst)
        summary = {
            "source": source_counts, "before": before, "after": after,
            "added": {n: len(rows) for n, rows in new.items()},
            "updated": {n: (len(rows) if overwrite else 0) for n, rows in conflicts.items()},
            "kept": {n: (len(rows) if keep_target else 0) for n, rows in conflicts.items()},
            "dry_run": dry_run,
        }

        _table("Target rows (before -> after):", before, after, out)
        out("")
        added, updated = sum(summary["added"].values()), sum(summary["updated"].values())
        kept = sum(summary["kept"].values())
        out(f"Added {added} rows"
            + (f", replaced {updated} rows" if updated else "")
            + (f", left {kept} differing rows untouched" if kept else "") + ".")
        if dry_run:
            out("Dry run: nothing was saved.")
            dst.rollback()
        elif not (added or updated):
            out("The target was already up to date.")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Copy the local padel database into another database.")
    parser.add_argument("--target", required=True, help="DATABASE_URL of the database to fill")
    parser.add_argument("--source", help="copy from this URL instead of the local SQLite file")
    parser.add_argument("--overwrite", action="store_true",
                        help="where keys clash, the local copy wins")
    parser.add_argument("--keep-target", action="store_true",
                        help="where keys clash, leave the target's rows alone")
    parser.add_argument("--dry-run", action="store_true", help="change nothing, just report")
    args = parser.parse_args(argv)
    try:
        migrate(args.target, args.source, args.overwrite, args.keep_target, args.dry_run)
    except MigrationError as exc:
        print(f"\nStopped: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
