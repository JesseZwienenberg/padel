"""Partners: record and averages per partner, by partner strength and by side."""
from __future__ import annotations

from nicegui import ui

from padel import metrics
from padel import ui as kit
from padel.core import theme

SHORT = ["partner", "matches", "wins", "losses", "win_pct", "net_gain", "avg_performance", "player_perf_rating",
         "team_perf_rating"]
FULL = SHORT + ["total_performance", "avg_partner_rating", "avg_team_avg", "avg_opp_avg", "avg_game_diff",
                "three_set", "tiebreaks", "super_tiebreaks"]
BINS = ["Stronger / weaker", "Three bins", "Custom"]


def render() -> None:
    c = kit.ctx()
    with theme.page_shell("Partners", active="partners"):
        if kit.no_data(c):
            return

        @ui.refreshable
        def body() -> None:
            pid, t = kit.perspective(c)
            if t.empty:
                kit.empty_selection()
                return
            _body(t)

        kit.perspective_bar(c, body.refresh)
        body()


def _body(t) -> None:
    stats = metrics.partner_stats(t)
    state = {"all": False, "bins": BINS[0], "width": 0.5, "edges": "-1, -0.5, 0, 0.5, 1"}

    @ui.refreshable
    def per_partner() -> None:
        kit.stat_table(stats, FULL if state["all"] else SHORT, height=520)

    def set_all(e) -> None:
        state["all"] = e.value
        per_partner.refresh()

    ui.switch("All columns", value=False, on_change=set_all)
    per_partner()

    theme.heading("Partner stronger or weaker than me",
                  "Split on partner rating minus own rating at the start of each match. "
                  "Negative = the partner was stronger.")

    @ui.refreshable
    def split() -> None:
        # sliders and text fields report on release / blur, so the block is not redrawn mid-edit
        def set_bins(e) -> None:
            state["bins"] = e.value
            split.refresh()

        def set_width(e) -> None:
            state["width"] = e.args
            split.refresh()

        def set_edges(e) -> None:
            state["edges"] = e.sender.value or ""
            split.refresh()

        ui.toggle(BINS, value=state["bins"], on_change=set_bins).props("unelevated rounded no-caps")
        edges = [0.0]
        if state["bins"] == "Three bins":
            with ui.row().classes("items-center gap-3 w-full no-wrap").style("max-width:460px"):
                ui.label("'About equal' within").classes("text-sm ph-muted")
                ui.slider(min=0.1, max=1.5, step=0.1, value=state["width"]).props("label").classes(
                    "grow").on("change", set_width)
            edges = [-state["width"], state["width"]]
        elif state["bins"] == "Custom":
            ui.input("Bin edges, comma separated", value=state["edges"]).props("outlined dense").style(
                "max-width:460px").classes("w-full").on("change", set_edges)
            try:
                edges = [float(x) for x in state["edges"].replace(";", ",").split(",") if x.strip()]
            except ValueError:
                theme.note("Use numbers separated by commas, e.g. -0.5, 0, 0.5", "error")
        kit.stat_table(metrics.partner_strength_split(t, edges),
                  ["partner_bin", "matches", "wins", "losses", "win_pct", "net_gain", "avg_performance",
                   "avg_expected", "avg_game_diff"])

    split()

    theme.heading("By side")
    sided = t.dropna(subset=["side"])
    if sided.empty:
        ui.label("No sides marked yet. Mark L/R per match on the Annotations page.").classes("ph-muted text-sm")
        return
    by_side = metrics.group_stats(sided, "side").sort_values("side")
    kit.table(by_side, ["side", "matches", "wins", "losses", "win_pct", "net_gain", "avg_performance",
                        "avg_game_diff"])
    ui.label(f"{len(sided)} of {len(t)} matches have a side.").classes("ph-muted text-sm")
    per = metrics.group_stats(sided, ["partner", "side"]).sort_values(["partner", "side"])
    with ui.expansion("By partner and side").classes("w-full ph-card"):
        kit.table(per, ["partner", "side", "matches", "wins", "losses", "win_pct", "net_gain"])
