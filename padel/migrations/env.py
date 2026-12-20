"""Alembic environment.

Used in two ways:
- at app startup, through ``padel.core.db.upgrade(engine)`` (the engine is
  passed in ``config.attributes``);
- from the command line (``alembic revision --autogenerate -m "..."``), where
  the URL comes from ``DATABASE_URL`` or the local SQLite default.
"""
from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine

from padel import db

target_metadata = db.Base.metadata


def run_migrations() -> None:
    engine = context.config.attributes.get("engine") or create_engine(db.database_url())
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,   # lets SQLite do ALTER TABLE via copy-and-move
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        connection.commit()


run_migrations()
