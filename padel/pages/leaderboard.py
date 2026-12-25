"""Leaderboard: every player in the database, sortable on any stat, with cutoffs on matches and rating. Two
more views on the same page: the pairs (`pair_board`) and who beat whom (`matrix`)."""
from __future__ import annotations

from nicegui import run, ui

from padel import metrics
from padel import ui as kit
from padel.core import theme
from padel.pages import matrix, pair_board

VIEWS = {"players": "Players", "pairs": "Pairs", "matrix": "Head-to-head"}
CAPTIONS = {
    "players": "Your players, or with the switch off everyone in the database. Tap a column header to sort; the "
               "small number before a name is the rank on that column.",
    "pairs": pair_board.CAPTION, "matrix": matrix.CAPTION}


def render() -> None:
    c = kit.ctx()
    with theme.page_shell("Leaderboard", active="leaderboard"):
        if kit.no_data(c):
            return
        # /leaderboard?view=pairs opens that view; ?sort= is about the players
        wanted = "players" if kit.query("sort") else kit.query("view")
        state = kit.load_prefs("leaderboard_view", {"view": "players"})
        if wanted in VIEWS:
            state["view"] = wanted
        if state["view"] not in VIEWS:
            state["view"] = "players"

        @ui.refreshable
        def view() -> None:
            ui.label(CAPTIONS[state["view"]]).classes("ph-muted text-sm")
            {"players": _leaderboard, "pairs": pair_board.section, "matrix": matrix.section}[state["view"]](kit.ctx())

        def choose(e) -> None:
            state["view"] = e.value
            kit.save_prefs("leaderboard_view", state)
            view.refresh()

        ui.toggle(VIEWS, value=state["view"], on_change=choose).props("unelevated rounded no-caps").mark(
            "leaderboard-view")
        view()


def _why_hidden(c: kit.Ctx, board, pid: int, min_matches: int, min_rating: float | None,
                mine_only: bool = False, group: set | None = None) -> str:
    """Which cutoff keeps the selected player out of the list (`board` holds only who can be shown)."""
    if mine_only and c.me_id is not None and pid not in c.mine:
        return "they are not one of your players (switch off 'Only my players', or add them with the star on their Dashboard)"
    if group is not None and pid not in group:
        return "they are not in the chosen group"
    row = board[board["player_id"] == pid]
    if row.empty:
        n = int(c.match_counts().get(pid, 0))
        return f"{n} match{'' if n == 1 else 'es'} in the database, below the minimum of {min_matches}"
    rating = row["rating_now"].iloc[0]
    if min_rating is not None and not rating >= min_rating - 1e-9:
        return (f"their rating {rating:.2f} is below the cutoff of {min_rating:.2f}" if rating == rating
                else "their rating is not known")
    return "a cutoff hides them"


def _leaderboard(c: kit.Ctx) -> None:
    available = [col for col in metrics.LEADERBOARD_COLUMNS if col != "player"]    # the name is always shown
    total = len(c.match_counts())               # players with at least one match, whatever the cutoff
    labels = c.player_labels()
    # the controls write here and redraw the result
    # ... starting from what was chosen last time (remembered in the settings table)
    f = kit.load_prefs("leaderboard", {
        "min_matches": metrics.LEADERBOARD_MIN_MATCHES, "rating_on": False, "full_only": False,
        "min_rating": metrics.LEADERBOARD_RATING_CUTOFF, "cols": list(metrics.DEFAULT_LEADERBOARD_COLUMNS),
        "sort": "rating_now", "ascending": True, "group": None, "gender": None, "since": None,
        "mine_only": True, "starring": False})
    groups = c.groups or {}
    if f["group"] not in groups:
        f["group"] = None
    f["cols"] = [col for col in f["cols"] if col in available] or list(metrics.DEFAULT_LEADERBOARD_COLUMNS)
    if f["sort"] not in ["player", *available]:
        f["sort"], f["ascending"] = "rating_now", True

    # /leaderboard?sort=win_pct opens sorted on that column (and shows it), without changing what is remembered
    wanted = kit.query("sort")
    if wanted in available:
        f["sort"], f["ascending"] = wanted, wanted in metrics.LEADERBOARD_LOWER_FIRST
        if wanted not in f["cols"]:
            f["cols"] = [*f["cols"], wanted]

    def remember() -> None:
        kit.save_prefs("leaderboard", f)

    def sort_on(col: str) -> None:
        """A tap on a header: sort on it (best first), or turn the order round when it is the sort column."""
        if col == f["sort"]:
            f["ascending"] = not f["ascending"]
        else:
            f["sort"], f["ascending"] = col, col in metrics.LEADERBOARD_LOWER_FIRST
        remember()
        result.refresh()

    def star(player: int) -> None:
        """A tap on a star in the list: add the player to my players, or take one I added off again. The
        row changes where it is (no new list, no scrolling back to the top)."""
        kit.set_my_player(player, kit.star_state(player) == "off")
        if table["t"] is not None:
            kit.set_star_rows(table["t"], player)

    table = {"t": None}

    @ui.refreshable
    def result() -> None:
        c = kit.ctx()           # fresh: "my players" changes on this page (the stars)
        pid, _ = kit.perspective(c)
        min_rating = f["min_rating"] if f["rating_on"] else None
        group = set(groups[f["group"]]["members"]) if f["group"] in groups else None
        mine_only = f["mine_only"] and c.me_id is not None
        only = (set(c.mine) if group is None else group & set(c.mine)) if mine_only else group
        # only the players that can be shown are computed (cutoff, my players, group), each once
        to_build = c.leaderboard_to_build(f["min_matches"], only)
        if to_build > kit.QUICK_BUILD_PLAYERS:
            # a whole database takes a moment (more online): say so, build in a worker thread (the app
            # keeps answering) and draw the table when it is there. Not awaited here: the page itself
            # must be sent at once, also when a low minimum is remembered from last time.
            with ui.row().classes("items-center gap-3"):
                ui.spinner(size="md")
                ui.label(f"Working out the numbers of {to_build} players. This takes a moment, once."
                         ).classes("ph-muted text-sm").mark("leaderboard-building")

            async def build(n: int = f["min_matches"], who: set | None = only) -> None:
                await run.io_bound(c.leaderboard, n, who)
                result.refresh()

            ui.timer(0.05, build, once=True)
            return
        board = c.leaderboard(f["min_matches"], only)
        df = metrics.filter_leaderboard(board, f["min_matches"], min_rating, f["full_only"], only,
                                        f["gender"], f["since"])
        n = f["min_matches"]
        text = f"{len(df)} of {total} players · at least {n} match{'' if n == 1 else 'es'}"
        if mine_only:
            text += " · my players"
        if f["group"] in groups:
            text += f" · group '{groups[f['group']]['name']}'"
        if f["gender"]:
            text += f" · {'men' if f['gender'] == 'M' else 'women'}"
        if f["since"]:
            text += f" · played since {f['since'][8:10]}-{f['since'][5:7]}-{f['since'][:4]}"
        if min_rating is not None:
            text += f" · rating {min_rating:.2f} or higher"
        ui.label(text).classes("ph-muted text-sm").mark("leaderboard-summary")
        # how complete and how recent the rows are: a partial history is a biased sample
        partial = int((df["history"] == "partial").sum())
        stale = metrics.stale_ratings(df)
        if partial or stale.any():
            parts = []
            if partial:
                parts.append(f"{len(df) - partial} full histories, {partial} partial: for a 'partial' player "
                             "only the matches against or with imported players are known")
            if stale.any():
                parts.append(f"{int(stale.sum())} rating{'s' if stale.sum() != 1 else ''} in grey: older than "
                             f"{metrics.STALE_RATING_DAYS} days")
            ui.label(" · ".join(parts) + ".").classes("ph-muted text-sm").mark("leaderboard-coverage")
        if pid not in set(df["player_id"]):
            ui.label(f"{labels.get(pid, 'The selected player')} is not in this list: "
                     f"{_why_hidden(c, board, pid, f['min_matches'], min_rating, mine_only, group)}.").classes(
                "ph-muted text-sm").mark("leaderboard-hidden")
        if df.empty:
            theme.note("No players for these cutoffs.")
            return
        df = df.assign(_note=df["history"].where(df["history"] == "partial", None), _dim=stale,
                       _star=[kit.star_state(p) for p in df["player_id"]])
        if c.me_id is not None:
            # the stars stay out of sight until asked for; the switch only shows or hides them (no new list)
            def set_starring(e) -> None:
                f["starring"] = bool(e.value)
                remember()
                if table["t"] is not None:
                    (table["t"].classes(add="ph-starring") if f["starring"]
                     else table["t"].classes(remove="ph-starring"))
            ui.switch("Star players", value=f["starring"], on_change=set_starring).props("dense").classes(
                "text-sm").tooltip("Shows a small star after every name: tap it to add that player to your "
                                   "players, or to take off one you added.").mark("star-players")
        table["t"] = kit.ranked_table(df, ["player", *f["cols"]], sort=f["sort"], ascending=f["ascending"],
                                      on_sort=sort_on, selected_id=pid, height=600,
                                      extra={"_note": "_note", "_dim": "_dim", "_id": "player_id", "_star": "_star"},
                                      dim_columns=("rating_now",), on_star=star)
        if f["starring"]:
            table["t"].classes(add="ph-starring")

    def set_min_matches(e) -> None:
        if e.value is None:                 # the field was emptied: keep the cutoff until a number is typed
            return
        f["min_matches"] = max(0, int(e.value))
        remember()
        result.refresh()

    def set_rating_on(e) -> None:
        f["rating_on"] = bool(e.value)
        remember()
        result.refresh()

    def set_min_rating(e) -> None:
        if e.value is None:
            return
        f["min_rating"] = e.value
        remember()
        result.refresh()

    def set_mine_only(e) -> None:
        f["mine_only"] = bool(e.value)
        remember()
        result.refresh()

    def set_full_only(e) -> None:
        f["full_only"] = bool(e.value)
        remember()
        result.refresh()

    def set_gender(e) -> None:
        f["gender"] = e.value
        remember()
        result.refresh()

    def set_since(e) -> None:
        f["since"] = e.value or None
        remember()
        result.refresh()

    def set_group(e) -> None:
        f["group"] = e.value
        remember()
        result.refresh()

    def set_cols(e) -> None:
        f["cols"] = list(e.value or [])
        remember()
        result.refresh()

    # the player to highlight, the same one the other pages use; the leaderboard has no use for seasons
    kit.perspective_bar(c, result.refresh, seasons=False)

    # debounce: wait for the typing to pause, so a half-typed number does not redraw (or build) anything
    typed = "outlined dense debounce=600"
    # on a phone the controls fold away behind one button (they took 500 px before the table); on a wide
    # screen they are always there and the button is not
    with kit.phone_filters("Filters and columns"):
        with ui.row().classes("items-center gap-4 w-full").style("flex-wrap:wrap"):
            ui.number("Minimum matches", value=f["min_matches"], min=0, step=1, format="%.0f",
                      on_change=set_min_matches).props(typed).style("width:170px").tooltip(
                "Players with fewer matches in the database are hidden."
            ).mark("min-matches")
            with ui.row().classes("items-center gap-2 no-wrap"):
                switch = ui.switch("Rating cutoff", value=f["rating_on"], on_change=set_rating_on).tooltip(
                    "Off by default. When on, only players with a current rating at or above the value are "
                    "shown (a higher number is weaker). Players without a known rating are hidden."
                ).mark("rating-switch")
                ui.number("Rating at least", value=f["min_rating"], min=1, max=10, step=0.1, format="%.2f",
                          on_change=set_min_rating).props(typed).style("width:150px").bind_enabled_from(
                    switch, "value").mark("min-rating")
            if groups:
                ui.select({gid: g["name"] for gid, g in groups.items()}, value=f["group"], label="Group",
                          clearable=True, on_change=set_group).props("outlined dense options-dense").style(
                    "width:220px").tooltip("Only the players of a group made on the Scouting page.").mark("group")
            ui.select({"M": "Men", "F": "Women"}, value=f["gender"], label="Gender", clearable=True,
                      on_change=set_gender).props("outlined dense options-dense").style("width:130px").mark("gender")
            ui.input("Played since", value=f["since"] or "", on_change=set_since).props(
                "outlined dense type=date clearable stack-label").style("width:170px").tooltip(
                "Only players with a match on or after this day.").mark("since")
            if c.me_id is not None:
                ui.switch("Only my players", value=f["mine_only"], on_change=set_mine_only).tooltip(
                    "Everyone you played with or against, and the players you added with the star on their "
                    "Dashboard. Off: every player in the database.").mark("mine-only")
            ui.switch("Only full histories", value=f["full_only"], on_change=set_full_only).tooltip(
                "Only players whose own page was imported. For the others only the matches against or with "
                "imported players are known, which is a biased sample.").mark("full-only")

        # no tooltip here: on a phone it opens together with the list and covers the first options
        ui.select({col: kit.col_label(col) for col in available}, value=f["cols"], label="Columns",
                  multiple=True, on_change=set_cols).props("outlined dense use-chips options-dense").classes(
            "w-full")

    result()
