"""Records: personal bests and low points of one player, or the records of everybody together."""
from __future__ import annotations

from nicegui import ui

from padel import metrics
from padel import ui as kit
from padel.core import theme
from padel.pages import match_detail

VIEWS = {"player": "One player", "everyone": "Everyone"}


def render() -> None:
    c = kit.ctx()
    with theme.page_shell("Records", active="records"):
        if kit.no_data(c):
            return
        state = kit.load_prefs("records_view", {"view": "player"})
        if kit.query("view") in VIEWS:
            state["view"] = kit.query("view")
        if state["view"] not in VIEWS:
            state["view"] = "player"

        @ui.refreshable
        def view() -> None:
            if state["view"] == "everyone":
                kit.with_tables(c, lambda t: _everyone(c, t))
            else:
                _one_player(c)

        def choose(e) -> None:
            state["view"] = e.value
            kit.save_prefs("records_view", state)
            view.refresh()

        ui.toggle(VIEWS, value=state["view"], on_change=choose).props("unelevated rounded no-caps").mark("records-view")
        view()


def _one_player(c: kit.Ctx) -> None:
    @ui.refreshable
    def body() -> None:
        pid, t = kit.perspective(c)
        if t.empty:
            kit.empty_selection()
            return
        recs = metrics.records(t)
        for title, good in (("Bests", True), ("Low points", False), ("Other", None)):
            group = [r for r in recs if r.get("good") is good]
            if not group:
                continue
            theme.heading(title)
            with theme.grid(320):
                for r in group:
                    record_card(r, pid)
        ui.label("Rating saved: narrow wins as favourite that cost nothing. Rating missed: good losses "
                 "that earned nothing. Both come from the 'winners never worse, losers never better' "
                 "rule.").classes("ph-muted text-sm")

    kit.perspective_bar(c, body.refresh)
    body()


def record_card(r: dict, pid: int) -> None:
    """One of `metrics.records`; a record set in one match opens that match."""
    with ui.element("div").classes("ph-card").style("padding:16px") as card:
        ui.label(r["record"]).classes("ph-metric-label")
        with ui.row().classes("items-baseline gap-2").style("flex-wrap:wrap"):
            ui.label(str(r["value"])).classes(
                "ph-metric-value ph-num" + (f" ph-{r['tone']}" if r.get("tone") else ""))
            if r.get("unit"):
                ui.label(r["unit"]).classes("ph-metric-sub")
        ui.label(str(r["detail"])).classes("text-sm ph-muted").style("margin-top:4px")
    if r.get("match_id") is not None:
        card.classes("ph-tappable").on("click", lambda: match_detail.show(r["match_id"], pid))


def _everyone(c: kit.Ctx, t) -> None:
    """The records of all players (or mine, or a group), the best five of each."""
    f = kit.load_prefs("records_everyone", {"mine_only": True, "group": None, "season": None})
    groups = c.groups or {}
    seasons = sorted(t["season"].unique(), key=lambda s: metrics.season_start_year(s) or 0, reverse=True)
    if f["group"] not in groups:
        f["group"] = None
    if f["season"] not in seasons:
        f["season"] = None
    names = dict(zip(c.players["player_id"], c.players["name"]))

    def set_value(key: str):
        def handler(e) -> None:
            f[key] = e.value
            kit.save_prefs("records_everyone", f)
            body.refresh()
        return handler

    @ui.refreshable
    def body() -> None:
        part = t
        if f["group"] in groups:
            part = part[part["player_id"].isin(groups[f["group"]]["members"])]
        if f["mine_only"] and c.me_id is not None:
            part = part[part["player_id"].isin(c.mine)]
        if f["season"]:
            part = part[part["season"] == f["season"]]
        if part.empty:
            theme.note("No matches for this selection.")
            return
        imported = set(c.seasons["player_id"]) if len(c.seasons) else set()
        ids = set(part["player_id"])
        ui.label(f"{len(ids)} players, {part['match_id'].nunique()} matches. Only {len(ids & imported)} of them have "
                 "their own page imported; of the others only the matches with or against those are "
                 "known, so their streaks and totals can be incomplete.").classes("ph-muted text-sm").mark(
            "everyone-summary")
        recs = metrics.everyones_records(part, names)
        for title in dict.fromkeys(r["section"] for r in recs):
            theme.heading(title)
            with theme.grid(320):
                for r in recs:
                    if r["section"] == title:
                        _top_card(r)

    with ui.row().classes("items-center gap-4 w-full").style("flex-wrap:wrap"):
        if len(seasons) > 1:
            ui.select({None: "All seasons", **{s: s for s in seasons}}, value=f["season"], label="Season",
                      on_change=set_value("season")).props("outlined dense options-dense").style("width:170px").mark(
                "everyone-season")
        if groups:
            ui.select({gid: g["name"] for gid, g in groups.items()}, value=f["group"], label="Group", clearable=True,
                      on_change=set_value("group")).props("outlined dense options-dense").style("width:200px").tooltip(
                "Only the players of a group made on the Scouting page.")
        if c.me_id is not None:
            ui.switch("Only my players", value=f["mine_only"], on_change=set_value("mine_only")).tooltip(
                "Everyone you played with or against, and the players you added with a star.").mark("everyone-mine")
    body()


def _top_card(r: dict) -> None:
    """One record of `metrics.everyones_records`: its best rows, the first one big."""
    with theme.card(pad=16):
        ui.label(r["record"]).classes("ph-metric-label")
        if r["unit"]:
            ui.label(r["unit"]).classes("ph-metric-sub")
        for i, row in enumerate(r["rows"]):
            with ui.element("div").classes("ph-toprow" + (" ph-first" if not i else "")) as line:
                ui.label(row["value"]).classes("ph-num ph-topvalue" + (f" ph-{row['tone']}" if row["tone"] else ""))
                with ui.element("div").style("min-width:0"):
                    with ui.element("div"):
                        for k, (pid, name) in enumerate(row["players"]):
                            if k:
                                ui.label(" / ").classes("ph-muted").style("display:inline;white-space:pre")
                            ui.link(name, kit.profile_url(pid)).classes("ph-link " + kit.who(pid)).on(
                                "click", js_handler="(e) => e.stopPropagation()")
                    ui.label(row["detail"]).classes("ph-metric-sub")
            if row["match_id"] is not None:
                line.classes("ph-tappable").on(
                    "click", lambda _, m=row["match_id"], p=row["player_id"]: match_detail.show(m, p))
