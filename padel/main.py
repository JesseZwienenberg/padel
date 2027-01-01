"""Padel app entry point.

Run:  python -m padel.main   (then open http://localhost:8081)
"""
from __future__ import annotations

import inspect

from nicegui import ui

from padel import db
from padel import ui as kit
from padel.core import asyncio_quiet, config, theme
from padel.pages import (annotations, compare, dashboard, data_checks, events, game, import_data, leaderboard,
                         matches, opponents, partners, player, records, scouting, season, settings, stats,
                         time_stats, whatif)

# URL -> page module. Keep in step with theme.NAV.
ROUTES = {
    "/": dashboard, "/matches": matches, "/leaderboard": leaderboard, "/partners": partners,
    "/opponents": opponents, "/records": records, "/stats": stats, "/time": time_stats, "/season": season, "/events": events,
    "/compare": compare, "/scouting": scouting, "/whatif": whatif,
    "/annotations": annotations, "/import": import_data, "/checks": data_checks,
    "/settings": settings,
}
# Pages that are only reached from another page, so not in the menu.
DETAIL_ROUTES = {"/player": player, "/game": game}


def _register(path: str, module) -> None:
    @ui.page(path, title=f"Padel · {theme.page_title(path)}")
    async def page() -> None:
        theme.apply_theme()
        kit.apply_query()       # ?player=12 chooses whose matches are shown; names in tables link to it
        result = module.render()
        if inspect.isawaitable(result):     # a page that does slow work in a worker thread (leaderboard)
            await result


for _path, _module in {**ROUTES, **DETAIL_ROUTES}.items():
    _register(_path, _module)
game.install()      # the players as JSON, which the page /game fetches


def main() -> None:
    db.get_engine()     # creates or migrates the database (Alembic) before the first request
    asyncio_quiet.install()
    ui.run(port=config.PORT, title="Padel", reload=False, show=False, favicon="🎾",
           storage_secret=config.STORAGE_SECRET)


if __name__ in {"__main__", "__mp_main__"}:
    main()
