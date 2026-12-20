"""Central configuration for the padel app.

Everything personal (the SQLite database) lives in one ``data/`` folder at the
repo root. That folder is git-ignored, so nothing private is ever committed,
and backing everything up is just copying that one folder.

Environment variables:

``PADEL_PORT``            port of the web server (default 8081)
``PADEL_DATA``            another folder for local data (default ``<repo>/data``)
``DATABASE_URL``          SQLAlchemy URL; default is SQLite in the data folder.
                          A Neon ``postgres://…`` URL works as is.
``PADEL_STORAGE_SECRET``  signs the browser cookie that remembers the chosen
                          player and seasons; set a real secret when hosting.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

# Repo root = three levels up (padel/core/config.py -> core -> padel -> root).
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = Path(os.environ.get("PADEL_DATA", REPO_ROOT / "data"))
DB_PATH = DATA_DIR / "padel.db"
# Where the Streamlit version kept its database (repo root).
LEGACY_DB_PATH = REPO_ROOT / "padel.db"

PORT = int(os.environ.get("PADEL_PORT", 8081))
STORAGE_SECRET = os.environ.get("PADEL_STORAGE_SECRET", "padel-local-only")


def default_database_url() -> str:
    """SQLite in the data folder. Adopts a pre-NiceGUI ``padel.db`` once."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not DB_PATH.exists() and LEGACY_DB_PATH.exists() and "PADEL_DATA" not in os.environ:
        shutil.move(str(LEGACY_DB_PATH), str(DB_PATH))
        print(f"Moved the existing database to {DB_PATH}")
    return f"sqlite:///{DB_PATH.as_posix()}"
