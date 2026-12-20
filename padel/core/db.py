"""Database plumbing that is not padel-specific: URL handling and migrations.

The models live in ``padel/db.py``. The schema is owned by Alembic
(``padel/migrations``): ``upgrade(engine)`` brings any database, SQLite or
Postgres, to the latest revision and is called once per engine at startup.
"""
from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.engine import Engine

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
# The schema that `create_all` produced before Alembic was introduced.
BASELINE_REVISION = "0001"


def normalize_url(url: str) -> str:
    """Accept the ``postgres://`` / ``postgresql://`` URLs that hosts hand out."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg2://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


def alembic_config(engine: Engine | None = None) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    if engine is not None:
        cfg.attributes["engine"] = engine
    return cfg


def upgrade(engine: Engine) -> None:
    """Migrate to the latest revision.

    A database made by the old ``create_all`` (tables but no ``alembic_version``)
    already has the baseline schema, so it is stamped instead of re-created.
    """
    cfg = alembic_config(engine)
    tables = set(inspect(engine).get_table_names())
    if "alembic_version" not in tables and "matches" in tables:
        command.stamp(cfg, BASELINE_REVISION)
    command.upgrade(cfg, "head")
