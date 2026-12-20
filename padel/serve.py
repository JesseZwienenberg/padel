"""Entry point for the online version: the container runs ``python -m padel.serve``.

It is the same app as ``python -m padel.main``, plus the idle-tab
safeguard (``IDLE_MINUTES``, see ``padel/core/idle.py``). Locally, keep
using ``run.bat``.
"""
from __future__ import annotations

from padel.core import idle


def main() -> None:
    from padel import main as app  # registers the pages (main() opens the database)

    idle.install()
    app.main()


if __name__ in {"__main__", "__mp_main__"}:
    main()
