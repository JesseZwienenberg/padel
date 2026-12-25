"""The pairs view of the Leaderboard: one row per pair, over the matches they played as partners."""
from __future__ import annotations

from nicegui import ui

from padel import metrics
from padel import ui as kit
from padel.core import theme

CAPTION = ("Pairs, over the matches they played together. 'Team perf. rating' is the average rating they played at, "
           "so the pair on top played the strongest padel. Tap a column header to sort.")
DEFAULT_COLS = ["team_perf_rating", "pair_rating", "matches", "win_pct", "net_gain"]
GENDERS = {"M": "Men", "F": "Women", "X": "Mixed"}


def section(c: kit.Ctx) -> None:
    kit.with_tables(c, lambda t: _pairs(c, t))


def _pairs(c: kit.Ctx, t) -> None:
    available = [col for col in metrics.PAIR_COLUMNS if col != "pair_name"]
    f = kit.load_prefs("pairs", {
        "min_matches": metrics.PAIR_MIN_MATCHES, "group": None, "gender": None, "since": None, "mine_only": True,
        "cols": list(DEFAULT_COLS), "sort": "team_perf_rating", "ascending": True})
    groups = c.groups or {}
    if f["group"] not in groups:
        f["group"] = None
    f["cols"] = [col for col in f["cols"] if col in available] or list(DEFAULT_COLS)
    if f["sort"] not in metrics.PAIR_COLUMNS:
        f["sort"], f["ascending"] = "team_perf_rating", True
    if f["gender"] not in GENDERS:
        f["gender"] = None
    names = dict(zip(c.players["player_id"], c.players["name"]))
    genders = dict(zip(c.players["player_id"], c.players["gender"]))

    def set_value(key: str, clean=lambda v: v):
        def handler(e) -> None:
            if key == "min_matches" and e.value is None:      # the field was emptied: wait for a number
                return
            f[key] = clean(e.value)
            kit.save_prefs("pairs", f)
            result.refresh()
        return handler

    def sort_on(col: str) -> None:
        if col == f["sort"]:
            f["ascending"] = not f["ascending"]
        else:
            f["sort"], f["ascending"] = col, col in metrics.PAIR_LOWER_FIRST
        kit.save_prefs("pairs", f)
        result.refresh()

    @ui.refreshable
    def result() -> None:
        mine = f["mine_only"] and c.me_id is not None
        only = set(groups[f["group"]]["members"]) if f["group"] in groups else None
        if mine:
            only = set(c.mine) if only is None else only & set(c.mine)
        df = metrics.pair_leaderboard(t, names, f["min_matches"], only, f["gender"], genders, f["since"])
        n = f["min_matches"]
        ui.label(f"{len(df)} pair{'' if len(df) == 1 else 's'} · at least {n} match{'' if n == 1 else 'es'} together"
                 + (" · both one of my players" if mine else "")
                 + (f" · group '{groups[f['group']]['name']}'" if f["group"] in groups else "")).classes(
            "ph-muted text-sm").mark("pairs-summary")
        if df.empty:
            theme.note("No pairs for these filters. Lower the minimum number of matches together to see more.")
            return
        now = c.leaderboard(1, {*df["p1_id"], *df["p2_id"]}).set_index("player_id")["rating_now"]
        me, _ = kit.perspective(c)
        df = df.assign(pair_rating=(df["p1_id"].map(now) + df["p2_id"].map(now)) / 2,
                       _sel=(df["p1_id"] == me) | (df["p2_id"] == me))
        kit.ranked_table(df, ["pair_name", *f["cols"]], sort=f["sort"], ascending=f["ascending"], on_sort=sort_on,
                         height=600, extra={"_id": "p1_id", "_name": "p1", "_id2": "p2_id", "_name2": "p2",
                                            "_sel": "_sel"}).mark("pairs-table")

    with kit.phone_filters("Filters and columns"):
        with ui.row().classes("items-center gap-4 w-full").style("flex-wrap:wrap"):
            ui.number("Minimum matches together", value=f["min_matches"], min=1, step=1, format="%.0f",
                      on_change=set_value("min_matches", lambda v: max(1, int(v)))).props(
                "outlined dense debounce=600").style("width:210px").mark("pairs-min")
            if groups:
                ui.select({gid: g["name"] for gid, g in groups.items()}, value=f["group"], label="Group",
                          clearable=True, on_change=set_value("group")).props("outlined dense options-dense").style(
                    "width:220px").tooltip("Only pairs of which both are in a group made on the Scouting page.")
            ui.select(GENDERS, value=f["gender"], label="Pairs of", clearable=True,
                      on_change=set_value("gender")).props("outlined dense options-dense").style(
                "width:140px").mark("pairs-gender")
            ui.input("Played since", value=f["since"] or "", on_change=set_value("since", lambda v: v or None)).props(
                "outlined dense type=date clearable stack-label").style("width:170px").tooltip(
                "Only pairs with a match together on or after this day.")
            if c.me_id is not None:
                ui.switch("Only my players", value=f["mine_only"], on_change=set_value("mine_only", bool)).tooltip(
                    "Both are one of your players. Off: every pair in the database.").mark("pairs-mine")
        ui.select({col: kit.col_label(col) for col in available}, value=f["cols"], label="Columns", multiple=True,
                  on_change=set_value("cols", lambda v: list(v or []))).props(
            "outlined dense use-chips options-dense").classes("w-full")
    result()
