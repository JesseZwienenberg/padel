"""Opponents: per player and per pair, nemesis, favourite opponent, later improvers."""
from __future__ import annotations

from nicegui import ui

from padel import metrics
from padel import ui as kit
from padel.core import theme


def render() -> None:
    c = kit.ctx()
    with theme.page_shell("Opponents", active="opponents"):
        if kit.no_data(c):
            return

        @ui.refreshable
        def body() -> None:
            pid, t = kit.perspective(c)
            if t.empty:
                kit.empty_selection()
                return
            _body(c, t)

        kit.perspective_bar(c, body.refresh)
        body()


def _body(c: kit.Ctx, t) -> None:
    latest = metrics.latest_ratings(c.raw)
    per_player = metrics.opponent_stats(t, latest)
    pairs = metrics.opponent_pair_stats(t)

    nemesis, fav = metrics.nemesis_and_favourite(per_player)
    need = f"needs {metrics.NEMESIS_MIN_MATCHES} matches against the same opponent"

    def line(r) -> str:
        return (f"rating {kit.change_text(r['net_gain'])} over {int(r['matches'])} matches "
                f"({int(r['wins'])}-{int(r['losses'])})")

    with theme.grid(260):
        if nemesis is not None:
            theme.metric("Nemesis", nemesis["opponent"], line(nemesis), tone="loss")
        else:
            theme.metric("Nemesis", "–", f"none yet: {need} and a net loss")
        if fav is not None:
            theme.metric("Favourite opponent", fav["opponent"], line(fav), tone="win")
        else:
            theme.metric("Favourite opponent", "–", f"none yet: {need} and a net gain")

    cols = ["matches", "wins", "losses", "win_pct", "net_gain", "avg_rating_diff", "games_won_pct", "last_played"]
    with ui.tabs().props("dense no-caps align=left").classes("w-full") as tabs:
        tab1, tab2, tab3 = ui.tab("Per player"), ui.tab("Per pair"), ui.tab("Beaten, then improved")
    with ui.tab_panels(tabs, value=tab1).classes("w-full"):
        with ui.tab_panel(tab1):
            state = {"min": 1}

            @ui.refreshable
            def players() -> None:
                # for scouting: what they were rated when we last met, what they are now
                kit.stat_table(per_player[per_player["matches"] >= state["min"]],
                               ["opponent"] + cols + ["rating_last_met", "rating_now", "change_since"], height=520)

            def set_min(e) -> None:
                state["min"] = e.args
                players.refresh()

            most = max(1, int(per_player["matches"].max()))
            if most > 1:
                with ui.row().classes("items-center gap-3 w-full no-wrap").style("max-width:460px"):
                    ui.label("Minimum matches").classes("text-sm ph-muted")
                    ui.slider(min=1, max=most, step=1, value=1).props("label").classes("grow").on(
                        "change", set_min)
            players()
        with ui.tab_panel(tab2):
            kit.stat_table(pairs, ["pair"] + cols, height=520)
        with ui.tab_panel(tab3):
            ui.label("Players beaten whose rating later dropped (improved), using their latest rating in any "
                     "match in the database. Importing more players' pages makes this more complete.").classes(
                "ph-muted text-sm")
            thr = {"v": 0.3}

            @ui.refreshable
            def improved() -> None:
                imp = metrics.improvers(t, latest, thr["v"])
                if imp.empty:
                    theme.note("Nobody yet at this threshold.")
                else:
                    kit.stat_table(imp, list(imp.columns), lead="improvement", height=520)

            def set_thr(e) -> None:
                thr["v"] = e.args
                improved.refresh()

            with ui.row().classes("items-center gap-3 w-full no-wrap").style("max-width:460px"):
                ui.label("Improved by at least").classes("text-sm ph-muted")
                ui.slider(min=0.1, max=2.0, step=0.1, value=0.3).props("label").classes("grow").on(
                    "change", set_thr)
            improved()
