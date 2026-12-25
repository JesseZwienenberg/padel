"""Shared NiceGUI helpers: the data context, the player/season pickers, tables and charts.

Pages import this as ``kit``. Only this module, ``main.py``, ``core/theme.py`` and
``pages/`` import NiceGUI; everything else is plain Python + pandas.
"""
from __future__ import annotations

import datetime as dt
import json
import math
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from nicegui import app, run, ui

from padel import db, metrics
from padel.core import theme
from padel.core.theme import LOSS, NEUTRAL, SEQUENTIAL, SERIES, WIN

# ------------------------------------------------------------------ data context


@dataclass
class Ctx:
    raw: pd.DataFrame
    players: pd.DataFrame
    orders: dict
    annotations: pd.DataFrame
    seasons: pd.DataFrame
    boundaries: pd.DataFrame
    imports: pd.DataFrame
    c: tuple[float, float, float]      # gender constants (c1, c2, c3), see rating.gender_bonus
    me_id: int | None
    formula_from: str
    groups: dict | None = None          # {group id: {"name", "members", "roster", ...}}, see db.load_groups
    mine: frozenset = frozenset()       # my players: everyone who played with or against me, and the ones I added
    added: frozenset = frozenset()      # of those, the ones I added myself
    win_k: float = 1.65                 # slope of the win-chance curve, see rating.win_chance
    wins_above: str = "win_chance"      # what 'wins above expected' is counted against

    def name(self, player_id) -> str:
        row = self.players[self.players["player_id"] == player_id]
        return row["name"].iloc[0] if len(row) else "?"

    def table(self, player_id: int, drop_excluded: bool = True) -> pd.DataFrame:
        return metrics.player_table(self.raw, player_id, c=self.c, formula_from=self.formula_from,
                                    orders=self.orders.get(player_id), annotations=self.annotations,
                                    drop_excluded=drop_excluded, win_k=self.win_k, wins_above=self.wins_above)

    def _board_wanted(self, min_matches: int, only) -> set[int]:
        counts = self.match_counts()
        wanted = {int(p) for p in counts[counts >= min_matches].index}
        return wanted if only is None else wanted & {int(p) for p in only}

    def leaderboard(self, min_matches: int = 1, only=None) -> pd.DataFrame:
        """One row per player with every leaderboard stat, for the players with at least `min_matches`
        matches (and in `only`, when given). Every player's row is computed once and kept until
        `refresh()`: only the players asked for are computed, and asking again (another cutoff, the switch
        "Only my players", coming back to the page) only computes the ones not kept yet."""
        kept = _leaderboards.setdefault(db.database_url(), {"rows": [], "done": set()})
        wanted = self._board_wanted(min_matches, only)
        todo = wanted - kept["done"]
        if todo:
            kept["rows"].append(metrics.leaderboard(
                self.raw, self.players, c=self.c, formula_from=self.formula_from, orders=self.orders,
                annotations=self.annotations, seasons=self.seasons, win_k=self.win_k,
                wins_above=self.wins_above, only=todo, finish=False))
            kept["done"] |= todo
            if len(kept["rows"]) > 1:       # (parts with a column that is empty everywhere come out as objects)
                kept["rows"] = [pd.concat(kept["rows"], ignore_index=True).infer_objects()]
        rows = kept["rows"][0] if kept["rows"] else pd.DataFrame(columns=["player_id", *metrics.LEADERBOARD_COLUMNS])
        return metrics.finish_leaderboard(rows[rows["player_id"].isin(wanted)])

    def leaderboard_to_build(self, min_matches: int = 1, only=None) -> int:
        """How many players `leaderboard(min_matches, only)` still has to compute: 0 when all are kept."""
        kept = _leaderboards.get(db.database_url(), {"done": set()})
        return len(self._board_wanted(min_matches, only) - kept["done"])

    def tables(self) -> pd.DataFrame:
        """Everybody's match table in one long table (`metrics.match_tables`, excluded matches left out),
        kept until `refresh()`: for the views over all players (pairs, records for everyone)."""
        url = db.database_url()
        if url not in _tables:
            _tables[url] = metrics.match_tables(
                self.raw, c=self.c, formula_from=self.formula_from, orders=self.orders,
                annotations=self.annotations, drop_excluded=True, win_k=self.win_k, wins_above=self.wins_above)
        return _tables[url]

    def tables_ready(self) -> bool:
        """False when `tables()` still has to work out more matches than fit in the building of a page."""
        return db.database_url() in _tables or len(self.raw) <= QUICK_BUILD_MATCHES

    def player_rows(self, player_ids) -> pd.DataFrame:
        """The leaderboard rows of just these players (any number of matches), computed for them alone."""
        return metrics.leaderboard(
            self.raw, self.players, c=self.c, formula_from=self.formula_from, orders=self.orders,
            annotations=self.annotations, seasons=self.seasons, win_k=self.win_k, wins_above=self.wins_above,
            only={int(p) for p in player_ids})

    def match_counts(self) -> pd.Series:
        if self.raw.empty:
            return pd.Series(dtype=int)
        played = self.raw[~self.raw["walkover"]]
        ids = pd.concat([played[f"{s}_id"] for s in db.SLOTS])
        return ids.value_counts()

    def player_labels(self) -> dict[int, str]:
        """{player_id: label}: my players first (`mine`), then the others, each most matches first;
        duplicate names get the member number."""
        counts = self.match_counts()
        p = self.players.copy()
        p["n"] = p["player_id"].map(counts).fillna(0).astype(int)
        p["_other"] = ~p["player_id"].isin(self.mine) if self.me_id is not None else False
        p = p[p["n"] > 0].sort_values(["_other", "n", "name"], ascending=[True, False, True])
        dup = p["name"].duplicated(keep=False)
        return {int(r.player_id): (f"{r.name} ({r.member_no})" if d else r.name)
                for r, d in zip(p.itertuples(), dup)}


_cache: dict[str, dict] = {}
_leaderboards: dict[str, dict] = {}      # url -> {"rows": [leaderboard rows], "done": player ids computed}
_tables: dict[str, pd.DataFrame] = {}    # url -> everybody's match table (Ctx.tables)

# More than this at once is worked out in a worker thread, after the page is sent (see "Never do slow work
# while a page is being built" in CLAUDE.md). 1,000 players with 3,000 matches take about half a second on
# a PC and longer on the online server.
QUICK_BUILD_PLAYERS = 500
QUICK_BUILD_MATCHES = 1500


def _roster_members(data: dict) -> None:
    """A group made from a tournament page: its registered players who are in the database (matched on
    load, by name) count as members, next to the ones added by hand. `roster_ids` keeps the match."""
    groups = data["groups"] or {}
    if not any(g["roster"] for g in groups.values()):
        return
    latest = metrics.latest_ratings(data["raw"])
    ratings = latest.set_index("player_id")["rating"] if len(latest) else None
    counts = latest.set_index("player_id")["matches"] if len(latest) else None
    for g in groups.values():
        g["roster_ids"] = metrics.match_roster(g["roster"], data["players"], counts, ratings, data["raw"])
        g["members"] = sorted(set(g["members"]) | {p for p in g["roster_ids"] if p is not None})


def ctx() -> Ctx:
    """Everything the pages need, loaded once per database and kept until `refresh()`."""
    url = db.database_url()
    if url not in _cache:
        with db.session_scope(url) as s:
            _cache[url] = {
                "raw": db.load_matches_df(s), "players": db.load_players_df(s), "orders": db.load_orders(s),
                "annotations": db.load_annotations_df(s), "seasons": db.load_player_seasons_df(s),
                "boundaries": db.load_level_boundaries_df(s), "imports": db.load_imports_df(s),
                "c": db.get_gender_constants(s), "me_id": db.get_me_id(s),
                "formula_from": db.get_formula_from_season(s),
                "win_k": db.get_win_chance_k(s), "wins_above": db.get_wins_above_basis(s),
                "groups": db.load_groups(s),
                "added": frozenset(db.get_added_players(s)),
            }
        _cache[url]["mine"] = frozenset(metrics.my_players(_cache[url]["raw"], _cache[url]["me_id"],
                                                           _cache[url]["added"]))
        _roster_members(_cache[url])
    return Ctx(**_cache[url])


def refresh() -> None:
    """Call after every write, so the next page render reads fresh data."""
    _cache.clear()
    _leaderboards.clear()
    _tables.clear()


def star_state(player_id) -> str | None:
    """The star a player gets in a list: "on" for one I added (tap to take off), "off" for anyone outside my
    players (tap to add), None for me and the players I played with (they are in it anyway)."""
    c = ctx()
    if c.me_id is None or player_id is None or int(player_id) == c.me_id:
        return None
    pid = int(player_id)
    return "on" if pid in c.added else None if pid in c.mine else "off"


def set_star_rows(t: ui.table, player_id: int) -> None:
    """After a tap on a star: that player's row(s) of a ranked table get their new star and name colour."""
    for row in t.rows:
        if row.get("_id") == player_id:
            row["_star"], row["_who"] = star_state(player_id), who(player_id)
    t.update()


def set_my_player(player_id: int, added: bool) -> None:
    """Add a player to my players, or take one I added off: only "my players" changes, so the rest of the
    data (and the leaderboard rows, which take long to work out) is kept instead of `refresh()`."""
    with db.session_scope() as s:
        db.set_player_added(s, player_id, added)
        added_now = frozenset(db.get_added_players(s))
    data = _cache.get(db.database_url())
    if data is None:
        return
    data["added"] = added_now
    data["mine"] = frozenset(metrics.my_players(data["raw"], data["me_id"], added_now))


def set_annotation(match_id: int, player_id: int, **fields) -> None:
    """Save a match's side or note (`db.upsert_annotation`). No number depends on them, so like a star this
    keeps the rest of the data (and the leaderboard rows) instead of `refresh()`; leaving a match out of
    the analysis does change numbers and is not for here."""
    if not set(fields) <= {"side", "note"}:
        raise KeyError(", ".join(fields))
    with db.session_scope() as s:
        db.upsert_annotation(s, match_id, player_id, **fields)
        s.flush()
        annotations = db.load_annotations_df(s)
    data = _cache.get(db.database_url())
    if data is not None:
        data["annotations"] = annotations


def no_data(c: Ctx) -> bool:
    """Shows the 'import first' hint and returns True when the database is empty."""
    if not c.raw.empty:
        return False
    theme.note("No matches yet. Import a match history from profiel.knltb.nl to get started.")
    ui.button("Go to Import", icon="upload_file", on_click=lambda: ui.navigate.to("/import")).props(
        "unelevated rounded")
    return True


# ------------------------------------------------------------------ perspective (whose matches, which seasons)

def _season_order(seasons) -> list[str]:
    return sorted(seasons, key=lambda s: metrics.season_start_year(s) or 0)


# ------------------------------------------------------------------ remembered page state

def load_prefs(name: str, defaults: dict) -> dict:
    """What a page remembers between visits (columns, sort order, cutoffs): `defaults` with the saved
    values on top. Kept in the settings table (key `ui_<name>`), not in the browser: there is one user,
    and online the browser storage is lost at every restart. Unknown keys and values of another type
    than the default are dropped, so an old saved state can never break a page."""
    try:
        with db.session_scope() as s:
            saved = db.get_json_setting(s, f"ui_{name}", {})
    except Exception:
        saved = {}
    out = dict(defaults)
    if isinstance(saved, dict):
        for key, value in saved.items():
            if key in defaults and (defaults[key] is None or value is None
                                    or isinstance(value, type(defaults[key]))
                                    or (isinstance(defaults[key], float) and isinstance(value, int))):
                out[key] = value
    return out


def save_prefs(name: str, values: dict) -> None:
    """Remember a page's state (see `load_prefs`). The data context is not refreshed: nothing in it changed."""
    try:
        with db.session_scope() as s:
            db.set_json_setting(s, f"ui_{name}", values)
    except Exception:       # remembering is a convenience; a failed write must not break the page
        pass


def query(name: str) -> str | None:
    """A parameter from the URL the page was opened with (`/compare?with=12`), or None."""
    try:
        return ui.context.client.request.query_params.get(name)
    except Exception:       # no request (a test building a page by hand)
        return None


def query_ids(name: str) -> list[int]:
    """Player ids from a URL parameter: `?with=12` or `?with=12,31`. Anything else is ignored."""
    return [int(x) for x in (query(name) or "").split(",") if x.strip().isdigit()]


def apply_query() -> None:
    """`?player=12` on any page chooses whose matches are shown (and remembers it, like the picker).
    The profile page has a button that does this."""
    ids = query_ids("player")
    if ids:
        app.storage.user["perspective_id"] = ids[0]
        save_prefs("perspective", {"player": ids[0], "seasons": list(app.storage.user.get("season_filter") or [])})


SAVED_PAGES = ".html,.htm,.mht,.mhtml"     # saved with Ctrl+S, or as one file (a phone's "save page", .mht)


def upload_refused() -> None:
    """Quasar's uploader drops a file it does not accept without a word: say so."""
    ui.notify("That file can't be uploaded here: choose a saved page (.html or .mht).", type="warning")


def player_url(player_id, page: str = "/") -> str:
    return f"{page}?player={int(player_id)}"


def event_url(match_id, player_id=None) -> str:
    """The event a match belongs to (`pages/events.py`), from this player's side; without one: whose matches the
    pages show."""
    return f"/events?match={int(match_id)}" + (f"&id={int(player_id)}" if player_id is not None else "")


def profile_url(player_id) -> str:
    """The player's own page. Every name links there: it leaves alone whose matches the other pages show."""
    return f"/player?id={int(player_id)}"


async def open_player_search() -> None:
    """The magnifying glass in the top bar: type part of a name, pick the player, and their profile
    opens. My players first, then the others (greyed), each most matches first (`Ctx.player_labels`)."""
    labels = ctx().player_labels()
    if not labels:
        ui.notify("No players yet: import a page first.")
        return
    with ui.dialog().props("position=top") as dialog, ui.card().classes("w-full").style(
            "max-width:520px;padding:14px"):
        grey_others(ui.select(labels, label="Find a player", with_input=True,
                              on_change=lambda e: dialog.submit(e.value) if e.value is not None else None).props(
            "outlined autofocus options-dense input-debounce=0").classes("w-full").mark("player-search"))
    pid = await dialog
    dialog.delete()
    if pid is not None:
        ui.navigate.to(profile_url(pid))


theme.player_search = open_player_search


def perspective(c: Ctx) -> tuple[int, pd.DataFrame]:
    """(player_id, table) for the player and seasons remembered in this browser."""
    labels = c.player_labels()
    store = app.storage.user
    if "perspective_id" not in store:       # a new browser (or the online server restarted): the saved choice
        saved = load_prefs("perspective", {"player": None, "seasons": []})
        if saved["player"] is not None:
            store["perspective_id"], store["season_filter"] = saved["player"], list(saved["seasons"])
    pid = store.get("perspective_id", c.me_id)
    if pid not in labels:
        pid = c.me_id if c.me_id in labels else next(iter(labels))
    table = c.table(pid)
    chosen = [s for s in store.get("season_filter") or [] if s in set(table["season"])]
    if chosen:
        table = table[table["season"].isin(chosen)].reset_index(drop=True)
    return pid, table


def perspective_bar(c: Ctx, on_change: Callable[[], None], seasons: bool = True) -> None:
    """The player picker and, when there is more than one, the season picker."""
    labels = c.player_labels()
    store = app.storage.user

    @ui.refreshable
    def bar() -> None:
        pid, _ = perspective(c)

        def remember() -> None:
            save_prefs("perspective", {"player": store.get("perspective_id"),
                                       "seasons": list(store.get("season_filter") or [])})

        def set_player(e) -> None:
            store["perspective_id"] = e.value
            remember()
            bar.refresh()
            on_change()

        def set_seasons(e) -> None:
            store["season_filter"] = list(e.value or [])
            remember()
            on_change()

        with ui.row().classes("items-center gap-3 w-full").style("flex-wrap:wrap"):
            grey_others(ui.select(labels, value=pid, label="Player", with_input=True, on_change=set_player).props(
                "outlined dense options-dense").style("flex:1 1 220px;max-width:380px").tooltip(
                "Whose matches to analyse. Other players only show the matches that are in the database."))
            opts = _season_order(c.table(pid)["season"].unique())
            if seasons and len(opts) > 1:
                keep = [s for s in store.get("season_filter") or [] if s in opts]
                ui.select(opts, value=keep, label="Seasons (empty = all)", multiple=True,
                          on_change=set_seasons).props("outlined dense use-chips options-dense").style(
                    "flex:1 1 220px;max-width:460px")

    bar()


@contextmanager
def phone_filters(label: str = "Filters"):
    """Controls that are always there on a wide screen and fold away behind one button on a phone (the
    stylesheet decides, the server does not know the width). They start folded."""
    toggle = ui.button(label, icon="tune", color=None).props("outline rounded no-caps dense").classes(
        "ph-phone-only ph-filter-toggle").mark("filters-toggle")
    panel = ui.element("div").classes("ph-filters w-full")

    def flip() -> None:
        shown = "ph-open" in panel.classes
        panel.classes(remove="ph-open") if shown else panel.classes(add="ph-open")
        toggle.props(f"icon={'tune' if shown else 'expand_less'}")

    toggle.on_click(flip)
    with panel:
        yield


def with_tables(c: Ctx, draw: Callable[[pd.DataFrame], None]) -> None:
    """Draw something that needs everybody's match table (`Ctx.tables`): at once when it is there or small,
    else after a note, when a worker thread has made it (a page has to be sent within seconds)."""
    if c.tables_ready():
        draw(c.tables())
        return
    box = ui.column().classes("w-full gap-4")
    with box, ui.row().classes("items-center gap-3"):
        ui.spinner(size="md")
        ui.label("Going through everybody's matches. This takes a moment, once.").classes("ph-muted text-sm")

    async def build() -> None:
        t = await run.io_bound(c.tables)
        if box.is_deleted:          # another view was chosen in the meantime
            return
        box.clear()
        with box:
            draw(t)

    ui.timer(0.05, build, once=True)


def empty_selection() -> None:
    theme.note("No rated matches for this selection.", "warning")


# ------------------------------------------------------------------ tables

# column -> (label, format, help). Formats: date, int, f1/f2/f4 (decimals), +f1/+f3/+f4 and +d
# (always signed), pct (0.61 -> 61%), pct0 (61.2 -> 61%), bool, None (text), and for rating deltas:
#   chg4   the value is a change of the rating number: signed, green when negative (better), red
#          when positive (worse), no sign or colour when it rounds to zero
#   gain4  the value is a gain (positive = improvement, as metrics computes it): shown as the change
#          of the rating number like chg4, so the cell holds -value (and sorts on what is shown)
# Every rating delta in the UI uses one of these two: a lower rating is better, so an improvement
# reads as a negative change, the same direction as the rating itself.
PERF_HELP = ("The rating at which the actual results over these matches would have been exactly as expected; "
             "the team's over- or underperformance is shared equally by both players.")
PLAYER_PERF_HELP = ("The rating the player played at, taking the partner's rating into account: the partner "
                    "is assumed to have played exactly at their rating, so the team's whole over- or "
                    "underperformance is the player's. Shown for periods of 5 or more "
                    "matches; over fewer it runs off the rating scale.")
TEAM_PERF_HELP = "The average rating the team played at (without a gender bonus)."
COLUMNS: dict[str, tuple[str, str | None, str | None]] = {
    "date": ("Date", "date", None), "last_played": ("Last played", "date", None),
    "beaten_on": ("Beaten on", "date", None), "last_seen": ("Last seen", "date", None),
    "match_no": ("#", "int", None),
    "season": ("Season", None, None), "event": ("Event", None, None), "draw": ("Draw", None, None),
    "club": ("Club", None, None), "stage": ("Round", None, "Group, knock-out round or league, as far as the KNLTB page says."),
    # one row per event (metrics.events)
    "last": ("Date", "date", "The day of the last match there."), "classes": ("Category", None, None),
    "reached": ("Reached", None, "How far you got. Tournaments of which the KNLTB page gives no rounds say so."),
    "rating_before": ("Rating before", "f4", None),
    # what's new (metrics.players_news)
    "change": ("Change", "chg4", "Negative (green) = improvement: a lower rating is better."), "new_matches": ("New matches", "int", None),
    "round": ("Round", None, None), "event_type": ("Type", None, None), "location": ("Location", None, None),
    "partner": ("Partner", None, None), "opponents": ("Opponents", None, None),
    "opponent": ("Opponent", None, None), "pair": ("Opponent pair", None, None),
    # pair leaderboard (one row per pair, over their matches together)
    "pair_name": ("Pair", None, None),
    "pair_rating": ("Avg rating now", "f4", "The average of the two players' ratings now."),
    "opp1": ("Opponent 1", None, None), "opp2": ("Opponent 2", None, None), "result": ("Result", None, None),
    "sets": ("Score", None, None), "side": ("Side", None, None), "note": ("Note", None, None),
    "month": ("Month", "month", None), "weekday": ("Weekday", None, None),
    "partner_rating": ("Partner rating", "f4", None),
    "opp1_rating": ("Opp. 1 rating", "f4", None), "opp2_rating": ("Opp. 2 rating", "f4", None),
    "own_rating": ("Own rating", "f4", None), "rating_after": ("Rating after", "f4", None),
    "team_avg": ("Team avg", "f4", None), "opp_avg": ("Opp. avg", "f4", None),
    "rating_diff": ("Rating diff (D)", "+f3", "Opponents' average minus own team's average. Positive = favourite."),
    "partner_minus_own": ("Partner − own", "+f3", "Negative = the partner is stronger."),
    "expected": ("Exp. score", "pct", "Expected score E from the rating formula: 50% + the expected game "
                                      "margin / 24. Above 50% = pre-match favourite. It is not the chance "
                                      "to win; see 'Win chance'."),
    "win_chance": ("Win chance", "pct", "Chance to win the match, from the rating gap: the same curve as "
                                        "the expected score with a steeper slope, fitted on the results in "
                                        "the database (Data checks)."),
    "win_expect": ("Expected win", "pct", "What 'wins above expected' counts this match as: the win chance, "
                                          "or the expected score when Settings says so."),
    "games_won": ("Games won", "int", None), "games_lost": ("Games lost", "int", None),
    "game_diff": ("Game diff", "+d", None), "sets_won": ("Sets won", "int", None),
    "sets_lost": ("Sets lost", "int", None), "three_setter": ("3 sets", "bool", None),
    "tiebreaks_won": ("TB won", "int", None), "tiebreaks_lost": ("TB lost", "int", None),
    "super_tiebreak_won": ("STB won", "bool", None), "super_tiebreak_lost": ("STB lost", "bool", None),
    "lost_first_set_but_won": ("Comeback", "bool", None), "bagels_for": ("6-0 for", "int", None),
    "bagels_against": ("6-0 against", "int", None),
    "gain": ("Change", "gain4", "Official change of the rating number."),
    "predicted_gain": ("Predicted change", "gain4", "Change of the rating number by the formula."),
    "mismatch": ("Check", "bool", "Reported and predicted change differ by more than 0.0002."),
    "retired": ("Retired", "bool", "A team retired (forfeit). The rating counts the rest of the match as "
                                   "lost by that team, see 'Rated as'."),
    "rated_as": ("Rated as", None, "The completed score the rating change is based on after a retirement. "
                                   "A third set is a full set or a super tiebreak, whichever fits the "
                                   "reported change."),
    "performance": ("Performance", "gain4", "The change the rating would have had without the 'winners never "
                                            "worse, losers never better' rule: how much better than expected "
                                            "the team did."),
    "clamp_effect": ("Clamp effect", "chg4", "What that rule did to the rating number: rating saved or rating missed."),
    "break_even_margin": ("Break-even margin", "f1", "Games the winner had to win by before gaining anything."),
    "upset": ("Upset", "bool", None), "bad_loss": ("Bad loss", "bool", None),
    "match_perf_rating": ("Perf. rating", "prf2", "Rating the player 'played at' in this match: the team's "
                                                  "over- or underperformance shared equally by both players."),
    "player_perf_rating": ("Player perf. rating", "prf2", PLAYER_PERF_HELP),
    "team_perf_rating": ("Team perf. rating", "prf2", TEAM_PERF_HELP),
    "exclude": ("Excluded", "bool", None),
    "matches": ("Matches", "int", None), "wins": ("W", "int", None), "losses": ("L", "int", None),
    "win_pct": ("Win %", "pct0", None),
    "net_gain": ("Net change", "gain4", "Sum of the official rating changes."),
    "total_performance": ("Total perf.", "gain4", "Sum of the unclamped changes."),
    "avg_performance": ("Avg perf.", "gain4", "Unclamped change per match."),
    "avg_partner_rating": ("Avg partner rating", "f2", None), "avg_team_avg": ("Avg team avg", "f2", None),
    "avg_opp_avg": ("Avg opp. avg", "f2", None), "avg_expected": ("Avg exp. score", "pct", None),
    "avg_game_diff": ("Avg game diff", "+f1", None), "games_won_pct": ("Games won %", "pct0", None),
    "avg_rating_diff": ("Avg D", "+f3", None), "avg_opp_rating": ("Avg rating", "f2", None),
    "three_set": ("3-set W-L", None, None), "tiebreaks": ("TB W-L", None, None),
    "super_tiebreaks": ("STB W-L", None, None),
    "partner_bin": ("Partner vs me", None, None), "rating_then": ("Rating then", "f4", None),
    "rating_now": ("Rating now", "f4", "From the page header if this player's page was imported after their "
                                       "last match in the database, otherwise the rating after that match."),
    "improvement": ("Improved by", "f4", None),
    # leaderboard (one row per player; every number is over all of that player's matches in the database)
    "player": ("Player", None, None), "member_no": ("Member no.", None, None),
    "gender": ("Gender", None, "Entered by hand, otherwise inferred from the draws."),
    "level": ("Level", "int", "From the latest page header; known once this player's own page is imported."),
    "history": ("History", None, "full: this player's own page was imported, so every match counts. "
                                 "partial: only their matches against or with imported players are known."),
    "coverage": ("Coverage", "pct", "Matches in the database as a share of the matches the player's page "
                                    "headers count. Empty for a partial history."),
    "rating_date": ("Rating as of", "date", "The day 'Rating now' is from: when the page was saved, or the "
                                            "player's last match in the database."),
    "rating_last_met": ("Rating last met", "f4", "The opponent's rating at the start of our last match."),
    "change_since": ("Their change since", "chg4", "The opponent's rating now minus their rating when we last "
                                                    "met."),
    "vs_me": ("Me against", None, "My record against this player (wins-losses)."),
    "with_me": ("Me with", None, "My record with this player as partner (wins-losses)."),
    "gain_if_won": ("If we win 6-4 6-4", "gain4", "My rating change after a normal win."),
    "gain_if_lost": ("If we lose 4-6 4-6", "gain4", "My rating change after a normal loss."),
    "rating_start": ("Start rating", "f4", "Rating before the first match in the database."),
    "rating_best": ("Best rating", "f4", "Lowest rating after a match."),
    "rating_worst": ("Worst rating", "f4", "Highest rating after a match."),
    "win_pct_favourite": ("Win % as favourite", "pct0", "Expected score above 50% before the match."),
    "win_pct_underdog": ("Win % as underdog", "pct0", "Expected score below 50% before the match."),
    "wins_above_expected": ("Wins above expected", "+f1", "Actual wins minus the wins expected before each match: "
                                                          "the sum of the win chances (or of the expected "
                                                          "scores, when Settings says so)."),
    "upsets": ("Upsets", "int", "Wins as the underdog."), "bad_losses": ("Bad losses", "int", "Losses as the favourite."),
    "last10_win_pct": ("Last 10 win %", "pct0", None),
    "current_streak": ("Current streak", "+d", "Positive = won in a row, negative = lost in a row."),
    "longest_win_streak": ("Longest win streak", "int", None),
    "avg_gain": ("Avg change", "gain4", "Official change of the rating number per match."),
    "perf_rating": ("Perf. rating", "prf2", "Performance rating over all matches. " + PERF_HELP + " For someone "
                                            "who improved during the period it lags behind the rating now; "
                                            "see the form rating."),
    "form_rating": ("Form rating", "prf2", "Performance rating over the last 10 rated matches (at least 5): "
                                           "the rating the player has been playing at lately."),
    "perf_offset": ("Played vs rating", "chg2", "How far from their own rating the player played over all "
                                                "matches."),
    "form_offset": ("Form vs rating", "chg2", "The same over the last 10 rated matches."),
    "three_set_matches": ("3-setters", "int", None), "three_set_win_pct": ("3-set win %", "pct0", None),
    "stb_won": ("STB won", "int", "Super tiebreaks won."), "stb_lost": ("STB lost", "int", "Super tiebreaks lost."),
    "comebacks": ("Comebacks", "int", "Matches won after losing the first set."),
    "consistency": ("Consistency", "f2", "How much the level swings from match to match, in rating points: half "
                                         "the matches were closer to the player's usual level than this. Lower "
                                         "is steadier. Needs 10 rated matches."),
    "first_played": ("First played", "date", None),
    "days_played": ("Days played", "int", None), "partners_n": ("Partners", "int", "Different partners."),
    "opponents_n": ("Opponents", "int", "Different opponents faced."),
}

HIDDEN = ["match_id", "seq", "partner_id", "opp1_id", "opp2_id", "opp_id", "won", "score_s"]

# A missing value sorts last, whichever way round. As the table's own method, because Quasar puts missing
# values first before it asks a column's `sort`.
# A text that has an order of its own ("Semi-final" before "Winner") sorts on `_s_<col>` in the row.
_SORT_METHOD = ("(rows, col, down) => !col ? rows : [...rows].sort((x, y) => { "
                "const v = r => ('_s_' + col) in r ? r['_s_' + col] : r[col]; const a = v(x), b = v(y); "
                "return (a == null) - (b == null) || ((a > b) - (a < b)) * (down ? -1 : 1); })")


def _is_delta(fmt: str | None) -> bool:
    return bool(fmt) and fmt[:-1] in ("chg", "gain")


def _js_format(fmt: str | None) -> str | None:
    if _is_delta(fmt):
        digits = int(fmt[-1])
        return (f"v => {{ if (v == null) return '–'; const r = Math.round(v * {10 ** digits}); "
                f"return (r > 0 ? '+' : '') + (r === 0 ? 0 : Number(v)).toFixed({digits}); }}")
    if fmt is None:
        return "v => v == null || v === '' ? '–' : v"
    if fmt == "date":
        return "v => v ? v.slice(8, 10) + '-' + v.slice(5, 7) + '-' + v.slice(0, 4) : '–'"
    if fmt == "month":      # '2026-11' -> 'Nov 2026'; the cell keeps the key, so sorting stays by date
        return ("v => v ? ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec']"
                "[+v.slice(5, 7) - 1] + ' ' + v.slice(0, 4) : '–'")
    if fmt == "prf2":       # a performance rating: outside the rating scale it shows the edge (metrics.perf_text)
        lo, hi = metrics.PERF_RATING_RANGE
        return (f"v => v == null ? '–' : v < {lo} ? '≤ {lo:.2f}' : v > {hi} ? '≥ {hi:.2f}' "
                ": Number(v).toFixed(2)")
    if fmt == "bool":
        return "v => v ? '✓' : ''"
    if fmt == "int":
        return "v => v == null ? '–' : Number(v).toFixed(0)"
    if fmt == "+d":
        return "v => v == null ? '–' : (v >= 0 ? '+' : '') + Number(v).toFixed(0)"
    if fmt == "pct":
        return "v => v == null ? '–' : (v * 100).toFixed(0) + '%'"
    if fmt == "pct0":
        return "v => v == null ? '–' : Number(v).toFixed(0) + '%'"
    signed, digits = fmt.startswith("+"), int(fmt[-1])
    sign = "(v >= 0 ? '+' : '') + " if signed else ""
    return f"v => v == null ? '–' : {sign}Number(v).toFixed({digits})"


def _default_label(col: str) -> str:
    """A label for a column that is not in COLUMNS: underscores to spaces and a capital first letter.
    The rest is left alone, so a player's name used as a column keeps its capitals."""
    text = col.replace("_", " ")
    return text[:1].upper() + text[1:]


def col_label(col: str) -> str:
    return COLUMNS[col][0] if col in COLUMNS else _default_label(col)


def _cell(v):
    """A JSON-safe cell: NaN/NaT -> None, dates -> ISO text (sorts correctly), numpy -> Python."""
    if v is None or v is pd.NaT:
        return None
    if isinstance(v, (pd.Timestamp, dt.datetime)):
        return v.strftime("%Y-%m-%d %H:%M") if (v.hour or v.minute) else v.strftime("%Y-%m-%d")
    if isinstance(v, dt.date):
        return v.isoformat()
    if hasattr(v, "item"):
        v = v.item()
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, (list, tuple, dict, set)):
        return str(v)
    return v


def _js_tone(col: str, fmt: str) -> str:
    """Cell class for a rating delta: green when the shown value is negative (better), red when positive."""
    scale = 10 ** int(fmt[-1])
    return (f"row => {{ const r = Math.round((row[{json.dumps(col)}] ?? 0) * {scale}); "
            "return r < 0 ? 'ph-win' : r > 0 ? 'ph-loss' : ''; }")


def shown_values(df: pd.DataFrame, col: str) -> pd.Series:
    """A column as the tables show it: a gain column (format gainN) as the change of the rating number."""
    fmt = COLUMNS.get(col, (None, None, None))[1] or ""
    return -df[col] if fmt.startswith("gain") else df[col]


def _rows(df: pd.DataFrame, cols: list[str], fmts: dict[str, str | None]) -> list[dict]:
    """JSON-safe rows; a gain column (format gainN) holds the change of the rating number (-gain)."""
    flip = {c for c in cols if (fmts.get(c) or "").startswith("gain")}
    rows = []
    for i, rec in enumerate(df[cols].itertuples(index=False, name=None)):
        row = {"_i": i}
        for c, v in zip(cols, rec):
            v = _cell(v)
            if c in flip and isinstance(v, (int, float)) and not isinstance(v, bool):
                v = -v + 0.0
            row[c] = v
        rows.append(row)
    return rows


def _table_spec(df: pd.DataFrame, columns: list[str] | None, formats: dict | None,
                labels: dict | None) -> tuple[list[dict], dict[str, str | None], list[str]]:
    """(Quasar column definitions, {column: format}, the columns shown) for `table` and `ranked_table`."""
    formats, labels = formats or {}, labels or {}
    cols = [c for c in (columns or list(df.columns)) if c in df.columns and c not in HIDDEN]
    spec, fmts = [], {}
    for c in cols:
        label, fmt, tip = COLUMNS.get(c, (_default_label(c), None, None))
        fmt = fmts[c] = formats.get(c, fmt)
        numeric = fmt not in (None, "date", "bool", "month")
        col = {"name": c, "field": c, "label": labels.get(c, label), "sortable": True,
               "align": "right" if numeric else "left", "help": tip,
               ":format": _js_format(fmt)}
        if _is_delta(fmt):
            col[":classes"] = _js_tone(c, fmt)
        elif c == "result":     # W green, L red: a long match list can be scanned at a glance
            col[":classes"] = "row => row.result === 'W' ? 'ph-win' : row.result === 'L' ? 'ph-loss' : ''"
        spec.append(col)
    return spec, fmts, cols


# A column with a player's name -> the column of `df` with that player's id. When the id column is in
# the frame, the name is a link to that player's profile (/player?id=). "opponents" holds two
# names and links each of them.
PLAYER_LINKS = {"partner": "partner_id", "opponent": "opp_id", "opp1": "opp1_id", "opp2": "opp2_id",
                "player": "player_id"}
_LINK_CELL = """
    <q-td :props="props">
      <a v-if="props.row['_id_%(col)s'] != null" :class="['ph-link', props.row['_who_%(col)s']]"
         :href="'/player?id=' + props.row['_id_%(col)s']" @click.stop>{{ props.value }}</a>
      <template v-else>{{ props.value }}</template>
    </q-td>"""
_OPPONENTS_CELL = """
    <q-td :props="props">
      <template v-if="props.row._id_opp1 != null && props.row._id_opp2 != null">
        <a :class="['ph-link', props.row._who_opp1]" :href="'/player?id=' + props.row._id_opp1" @click.stop>{{ props.row._n_opp1 }}</a> /
        <a :class="['ph-link', props.row._who_opp2]" :href="'/player?id=' + props.row._id_opp2" @click.stop>{{ props.row._n_opp2 }}</a>
      </template>
      <template v-else>{{ props.value }}</template>
    </q-td>"""


def who(player_id) -> str:
    """The class a player's name gets: 'ph-other' (grey, see the theme) for someone outside my players
    (`Ctx.mine`), '' for one of them. Nothing is greyed while "me" is not chosen."""
    if player_id is None or (isinstance(player_id, float) and math.isnan(player_id)):
        return ""
    c = ctx()
    return "ph-other" if c.me_id is not None and int(player_id) not in c.mine else ""


def grey_others(select: ui.select) -> ui.select:
    """Grey the options of a player picker that are not my players. Its options are player ids; NiceGUI
    numbers them in order, and `Ctx.player_labels` puts my players first, so usually one number says
    where the others start."""
    c = ctx()
    if c.me_id is None:
        return select
    keys = list(select.options)
    others = [i for i, pid in enumerate(keys) if pid not in c.mine]
    if not others:
        return select
    test = (f"props.opt.value >= {others[0]}" if others == list(range(others[0], len(keys)))
            else f"{others}.includes(props.opt.value)")
    select.add_slot("option", """
        <q-item v-bind="props.itemProps">
          <q-item-section><q-item-label :class="%s ? 'ph-other' : ''">{{ props.opt.label }}</q-item-label>
          </q-item-section>
        </q-item>""" % test)
    return select


def _player_links(df: pd.DataFrame, cols: list[str], rows: list[dict]) -> dict[str, str]:
    """Put the player ids of the name columns in `rows` (see PLAYER_LINKS) and return the cell slots
    {slot name: template} that render those names as links. Call it before the table is made: the
    table takes its rows as they are at that moment."""
    def ids(col: str) -> list:
        return [None if pd.isna(v) else int(v) for v in df[col]]

    slots = {}
    for col in cols:
        id_col = PLAYER_LINKS.get(col)
        if id_col and id_col in df.columns:
            for row, pid in zip(rows, ids(id_col)):
                row[f"_id_{col}"] = pid
                row[f"_who_{col}"] = who(pid)
            slots[f"body-cell-{col}"] = _LINK_CELL % {"col": col}
    if "opponents" in cols and {"opp1_id", "opp2_id", "opp1", "opp2"} <= set(df.columns):
        for row, a, b, na, nb in zip(rows, ids("opp1_id"), ids("opp2_id"), df["opp1"], df["opp2"]):
            row.update(_id_opp1=a, _id_opp2=b, _n_opp1=na, _n_opp2=nb, _who_opp1=who(a), _who_opp2=who(b))
        slots["body-cell-opponents"] = _OPPONENTS_CELL
    return slots


def table(df: pd.DataFrame, columns: list[str] | None = None, *, height: int | None = None,
          formats: dict[str, str | None] | None = None, labels: dict[str, str] | None = None) -> ui.table:
    """A sortable table with consistent labels and number formats. Tap a column header to sort.

    ``formats`` / ``labels`` describe columns that are not in ``COLUMNS`` (or override them).
    A player's name is a link to that player when the frame has their id (see PLAYER_LINKS).
    """
    spec, fmts, cols = _table_spec(df, columns, formats, labels)
    rows = _rows(df, cols, fmts)
    return _plain_table(spec, rows, _player_links(df, cols, rows), height)


def _plain_table(spec: list[dict], rows: list[dict], link_slots: dict[str, str], height: int | None) -> ui.table:
    t = ui.table(columns=spec, rows=rows, row_key="_i", pagination=0).props(
        "flat dense hide-bottom virtual-scroll").classes("ph-table")
    t._props[":sort-method"] = _SORT_METHOD
    for name, template in link_slots.items():
        t.add_slot(name, template)
    t.add_slot("header-cell", '<q-th :props="props">{{ props.col.label }}'
                              '<q-tooltip v-if="props.col.help">{{ props.col.help }}</q-tooltip></q-th>')
    if height and len(rows) > 8:
        t.style(f"max-height:{height}px")
    return t


# ------------------------------------------------------------------ the same table as a list on a phone
#
# Below PHONE_PX (the stylesheet's phone width) Quasar draws the table in its "grid" mode: one block per row
# from the `item` slot instead of cells next to each other, so nothing scrolls sideways. It is one table with
# one set of rows, whatever the screen: turn the phone and it is a table again. In place of the header there
# is a "Sort by" picker, and a long list starts with the first rows and a "Show all" button; both are only
# visible on a phone.
PHONE_PX = 640
LIST_CAPS = (15, 50)        # the two lengths a list can start with (classes ph-cap-15 / ph-cap-50 in the theme)
SORT_FROM = 10              # no sort picker for a list this short: it is all on the screen
_AS_LISTED = ""             # the "Sort by" option for the order the rows came in


def _first_descending(name: str, fmt: str | None) -> bool:
    """Which way round a column sorts at the first pick: the highest or newest first, except for text and
    where a lower number is better (a rating, a rating change)."""
    if fmt is None or _is_delta(fmt) or fmt == "prf2":
        return False
    return not ("rating" in name or name in metrics.LEADERBOARD_LOWER_FIRST)


@contextmanager
def _phone_list(spec: list[dict], fmts: dict[str, str | None], n: int, item: str, cap: int):
    """Everything around a table that is a list on a phone; the body makes the table and puts it in the
    dict it gets as "t"."""
    order = {"col": _AS_LISTED, "descending": False}
    made: dict = {}

    def sort() -> None:
        made["t"].run_method("setPagination", {"sortBy": order["col"] or None, "descending": order["descending"],
                                               "page": 1, "rowsPerPage": 0})
        flip.set_enabled(bool(order["col"]))
        flip.props(f"icon={'arrow_downward' if order['descending'] else 'arrow_upward'}")

    def pick(e) -> None:
        order["col"] = e.value or _AS_LISTED
        order["descending"] = bool(order["col"]) and _first_descending(order["col"], fmts.get(order["col"]))
        sort()

    def turn() -> None:
        order["descending"] = not order["descending"]
        sort()

    if n > SORT_FROM:
        with ui.element("div").classes("ph-phone-only ph-sortbar"):
            ui.select({_AS_LISTED: "As listed", **{c["name"]: c["label"] for c in spec}}, value=_AS_LISTED,
                      label="Sort by", on_change=pick).props("outlined dense options-dense").classes(
                "grow").mark("phone-sort")
            flip = ui.button(icon="arrow_upward", color=None, on_click=turn).props("flat round dense").mark(
                "phone-sort-turn")
            flip.set_enabled(False)
    yield made
    t = made["t"]
    t.props(f':grid="Quasar.Screen.width <= {PHONE_PX}"').add_slot("item", item)
    if n > cap:
        t.classes(f"ph-cap-{cap}")

        def show_all() -> None:
            t.classes(remove=f"ph-cap-{cap}")
            more.delete()
        with ui.element("div").classes("ph-phone-only w-full") as more:
            ui.button(f"Show all {n}", icon="expand_more", color=None, on_click=show_all).props(
                "outline rounded no-caps dense").classes("w-full").mark("phone-show-all")


# the title of a list row: the first column, a link when it is a player
_STAT_ITEM = """
    <div class="ph-matchrow%(tap)s">
      <div class="ph-matchrow-top">
        <div class="ph-stat-title">
          <a v-if="props.row['_id_' + props.cols[0].name] != null" :class="['ph-link', props.row['_who_' + props.cols[0].name]]"
             :href="'/player?id=' + props.row['_id_' + props.cols[0].name]" @click.stop>{{ props.cols[0].value }}</a>
          <template v-else>{{ props.cols[0].value }}</template>
        </div>
        <template v-for="c in props.cols" :key="c.name"><span v-if="c.name === '%(lead)s'"
          :class="['ph-num', typeof c.classes === 'function' ? c.classes(props.row) : '']">{{ c.value }}</span></template>
      </div>
      <div v-if="props.row._line" class="ph-matchrow-names ph-muted">{{ props.row._line }}</div>
      <div class="ph-matchrow-extra"><template v-for="c in props.cols" :key="c.name"><span
        v-if="!%(skip)s.includes(c.name)">{{ c.label }} <span
        :class="typeof c.classes === 'function' ? c.classes(props.row) : ''">{{ c.value }}</span></span></template></div>
    </div>"""
_LINE_COLS = ("matches", "wins", "losses", "win_pct")


def stat_table(df: pd.DataFrame, columns: list[str], *, lead: str = "net_gain", height: int | None = None,
               on_open: Callable[[int], None] | None = None, sort_keys: dict[str, str] | None = None) -> ui.table:
    """`table` for one row per partner, opponent, month, ...: on a phone every row is a block with the first
    column as its title, `lead` (the rating change) next to it, "12 matches · 7-5 · 58%" below that and the
    other columns as 'label value'. `on_open`: called with the `key` column of a row that is tapped.
    `sort_keys`: {column: the column of `df` to sort it on, lowest first}."""
    spec, fmts, cols = _table_spec(df, columns, None, None)
    rows = _rows(df, cols, fmts)
    if set(_LINE_COLS) <= set(df.columns):
        for row, r in zip(rows, df[list(_LINE_COLS)].itertuples(index=False)):
            row["_line"] = (f"{int(r.matches)} match{'' if r.matches == 1 else 'es'} · {int(r.wins)}-{int(r.losses)}"
                            f" · {format_value(r.win_pct, 'pct0')}")
        skip = [cols[0], lead, *_LINE_COLS]
    else:
        skip = [cols[0], lead]
    links = _player_links(df, cols, rows)
    for col, by in (sort_keys or {}).items():
        for row, value in zip(rows, df[by]):
            row[f"_s_{col}"] = float(value) if is_set(value) else None
    if on_open is not None:
        for row, key in zip(rows, df["key"]):
            row["_key"] = int(key)
    item = _STAT_ITEM % {"lead": lead, "skip": json.dumps(skip).replace('"', "'"),
                         "tap": """ ph-tappable" @click="$parent.$emit('open', props.row._key)""" if on_open else ""}
    with _phone_list(spec, fmts, len(rows), item, LIST_CAPS[0]) as made:
        t = made["t"] = _plain_table(spec, rows, links, height)
    if on_open is not None:
        t.classes("ph-rows-open")
        t.on("rowClick", lambda e: on_open(int(e.args[1]["_key"])), [[], ["_key"], None])
        t.on("open", lambda e: on_open(int(e.args)))
    return t


def format_value(v, fmt: str | None) -> str:
    """One value as the tables show it, for text around a table.
    Mirrors `_js_format`; a gain is shown as the change of the rating number."""
    if v is None or (isinstance(v, float) and math.isnan(v)) or v is pd.NaT or v == "":
        return "–" if fmt != "bool" else ""
    if _is_delta(fmt):
        return change_text(v if fmt.startswith("gain") else -v, int(fmt[-1]))
    if fmt is None:
        return str(v)
    if fmt == "date":
        return f"{pd.Timestamp(v):%d-%m-%Y}"
    if fmt == "month":
        return metrics.month_label(v)
    if fmt == "bool":
        return "✓" if v else ""
    if fmt == "prf2":
        return metrics.perf_text(v)
    if fmt == "int":
        return f"{float(v):.0f}"
    if fmt == "+d":
        return f"{float(v):+.0f}"
    if fmt == "pct":
        return f"{float(v) * 100:.0f}%"
    if fmt == "pct0":
        return f"{float(v):.0f}%"
    return f"{float(v):{'+' if fmt.startswith('+') else ''}.{int(fmt[-1])}f}"


MATCH_LIST_BASE = ["date", "result", "sets", "partner", "opponents", "gain"]
_MATCH_ITEM = """
    <div class="ph-matchrow ph-tappable" @click="$parent.$emit('open', props.row._mid)">
      <div class="ph-matchrow-top">
        <div><span class="ph-muted">{{ props.row._m.date }}</span>
          <span :class="props.row._m.result === 'W' ? 'ph-win' : 'ph-loss'" style="font-weight:600">{{ props.row._m.result }}</span>
          <span class="ph-num">{{ props.row._m.sets }}</span></div>
        <span :class="['ph-num', props.row._m.tone]">{{ props.row._m.change }}</span>
      </div>
      <div class="ph-matchrow-names"><span class="ph-muted">with</span>
        <template v-for="(p, i) in props.row._m.players" :key="i">
          <span v-if="i" class="ph-muted">{{ i === 1 ? 'vs' : '/' }}</span>
          <a v-if="p.id != null" :class="['ph-link', p.who]" :href="'/player?id=' + p.id" @click.stop>{{ p.name }}</a>
          <span v-else>{{ p.name }}</span>
        </template>
      </div>
      <div v-if="props.cols.some(c => !%(base)s.includes(c.name))" class="ph-matchrow-extra"><template
        v-for="c in props.cols" :key="c.name"><span v-if="!%(base)s.includes(c.name)">{{ c.label }} {{ c.value }}</span></template></div>
    </div>""" % {"base": str([*MATCH_LIST_BASE, "opp1", "opp2"])}


def match_table(df: pd.DataFrame, columns: list[str], *, height: int | None = None,
                on_annotate: Callable[[int, dict], None] | None = None) -> ui.table:
    """A table of matches that reads well on a phone too: there every match is a block of two or three
    lines: date, result, score and the rating change on top, partner and opponents below (names are
    links), and the other chosen columns as small 'label value' pairs (see `_phone_list`).

    A tap on a match opens its detail (`pages/match_detail.py`), from the side of the player the row is
    about. A side or note saved there is put in the row; `on_annotate(match_id, fields)` is for a caller
    that keeps the frame."""
    if not set(MATCH_LIST_BASE) <= set(df.columns):
        return table(df, columns, height=height)
    spec, fmts, cols = _table_spec(df, columns, None, None)
    rows = _rows(df, cols, fmts)
    links = _player_links(df, cols, rows)
    names = [(n, i) for n, i in (("partner", "partner_id"), ("opp1", "opp1_id"), ("opp2", "opp2_id"))]
    split = {"opp1", "opp2"} <= set(df.columns)
    for row, r in zip(rows, df.to_dict("records")):
        tone = change_tone(r["gain"])
        row["_m"] = {
            "date": format_value(r["date"], "date"), "result": r["result"], "sets": r["sets"],
            "change": change_text(r["gain"]), "tone": f"ph-{tone}" if tone else "",
            "players": [{"name": r[n], "id": int(r[i]) if is_set(r.get(i)) else None, "who": who(r.get(i))}
                        for n, i in names] if split else [
                {"name": r["partner"], "id": None, "who": ""}, {"name": r["opponents"], "id": None, "who": ""}]}
        row["_mid"] = int(r["match_id"]) if is_set(r.get("match_id")) else None
    with _phone_list(spec, fmts, len(rows), _MATCH_ITEM, LIST_CAPS[1]) as made:
        t = made["t"] = _plain_table(spec, rows, links, height)

    def annotated(match_id: int, fields: dict) -> None:
        for row in t.rows:
            if row["_mid"] == match_id:
                row.update({k: v for k, v in fields.items() if k in row})
        t.update()
        if on_annotate is not None:
            on_annotate(match_id, fields)

    def open_detail(match_id) -> None:
        from padel.pages import match_detail       # here: the pages import this module
        r = df[df["match_id"] == match_id].iloc[0]
        owner = metrics.match_owner(ctx().raw, match_id, [r["partner_id"], r["opp1_id"], r["opp2_id"]])
        if owner is not None:
            match_detail.show(match_id, owner, on_annotate=annotated)

    if {"match_id", "partner_id", "opp1_id", "opp2_id"} <= set(df.columns):
        t.classes("ph-rows-open")
        t.on("rowClick", lambda e: open_detail(e.args[1]["_mid"]), [[], ["_mid"], None])     # a table row
        t.on("open", lambda e: open_detail(e.args))                                         # a list row
    return t


# A ranked table: the server sorts (so every row's rank is known, ties included) instead of Quasar.
RANK_PIN_AFTER = 10      # a selected row further down than this is also shown above the rest


def sort_ranked(df: pd.DataFrame, column: str, ascending: bool, fmt: str | None = None
                ) -> tuple[pd.DataFrame, pd.Series]:
    """`df` sorted on `column` as the table shows it, and each row's rank on it (1 = first row; equal
    values share a rank, 1-2-2-4; a missing value has none and sorts last). The sort is stable, so
    equal values keep the order `df` had. A gain column is shown as the change of the rating number
    (-gain), so it is sorted that way too."""
    key = df[column]
    if (fmt or "").startswith("gain"):
        key = -pd.to_numeric(key)
    elif key.dtype == object:
        key = key.astype(str).str.lower().where(key.notna())
    order = key.sort_values(ascending=ascending, na_position="last", kind="mergesort").index
    rank = key.rank(method="min", ascending=ascending)
    return df.loc[order].reset_index(drop=True), rank.loc[order].reset_index(drop=True)


def ranked_rows(df: pd.DataFrame, cols: list[str], fmts: dict[str, str | None], *, sort: str, ascending: bool,
                selected_id: int | None = None, id_column: str = "player_id",
                pin_after: int = RANK_PIN_AFTER, extra: dict[str, str] | None = None) -> list[dict]:
    """The rows of a ranked table, sorted on `sort`: each has its `_rank`, `_sel` is true for the row whose
    `id_column` is `selected_id`, and when that row is more than `pin_after` rows down a copy of it
    (`_pin`, `_i` -1) comes first. `extra` maps row keys to columns of `df` that are not shown as
    columns: `_id` (the row's id, for links), `_note` (small text after the name), `_dim`
    (true = the cells in the table's `dim_columns` are greyed), `_sel` (which rows to highlight) and, for a
    pair, `_name` / `_name2` with `_id` / `_id2`: two names in the first column, each its own link."""
    df, rank = sort_ranked(df, sort, ascending, fmts.get(sort))
    rows = _rows(df, cols, fmts)
    pos = None
    for i, row in enumerate(rows):
        r = rank.iloc[i]
        row["_rank"] = None if pd.isna(r) else int(r)
        for key, col in (extra or {}).items():
            row[key] = _cell(df[col].iloc[i])
        if "_id" in row:
            row["_who"] = who(row["_id"])
        if "_id2" in row:
            row["_who2"] = who(row["_id2"])
        if "_sel" not in row:           # (a caller can say itself which rows to highlight)
            row["_sel"] = selected_id is not None and int(df[id_column].iloc[i]) == selected_id
            if row["_sel"]:
                pos = i
    if pos is not None and pos >= pin_after:
        rows.insert(0, {**rows[pos], "_i": -1, "_pin": True})
    return rows


def ranked_table(df: pd.DataFrame, columns: list[str], *, sort: str, ascending: bool,
                 on_sort: Callable[[str], None], selected_id: int | None = None, id_column: str = "player_id",
                 pin_after: int = RANK_PIN_AFTER, height: int | None = None,
                 extra: dict[str, str] | None = None, dim_columns: tuple[str, ...] = (),
                 on_star: Callable[[int], None] | None = None) -> ui.table:
    """A table sorted on `sort` with each row's rank in small muted type before the first column's text.

    Tapping a header calls `on_sort(column)` and the caller draws the table again. The row whose
    `id_column` equals `selected_id` is highlighted; when it is more than `pin_after` rows down, it is
    also shown (with its real rank) right under the header, so it never needs scrolling to.
    With `on_star`, a row whose `_star` is "on" or "off" (see `star_state`) shows a star after the name;
    tapping it calls `on_star(id)`, which changes the row in place (`set_star_rows`) without drawing it again.
    """
    spec, fmts, cols = _table_spec(df, columns, None, None)
    if sort not in cols:
        sort = cols[0]
    rows = ranked_rows(df, cols, fmts, sort=sort, ascending=ascending, selected_id=selected_id,
                       id_column=id_column, pin_after=pin_after, extra=extra)
    for col in spec:
        if col["name"] in dim_columns:
            col[":classes"] = "row => row._dim ? 'ph-dim' : ''"
        col["sortable"] = False                       # the header click goes to the server instead
        col["sorted"] = ("asc" if ascending else "desc") if col["name"] == sort else None
    t = ui.table(columns=spec, rows=rows, row_key="_i", pagination=0).props(
        'flat dense hide-bottom :table-row-class-fn="r => r._pin ? \'ph-pin\' : (r._sel ? \'ph-sel\' : \'\')"'
    ).classes("ph-table ph-ranked")
    t.add_slot("header-cell", """
        <q-th :props="props" class="ph-sortable" @click="$parent.$emit('sort', props.col.name)">
          {{ props.col.label }}
          <q-icon v-if="props.col.sorted" :name="props.col.sorted === 'asc' ? 'arrow_upward' : 'arrow_downward'"
                  size="14px" class="q-ml-xs"/>
          <q-tooltip v-if="props.col.help">{{ props.col.help }}</q-tooltip>
        </q-th>""")
    t.add_slot(f"body-cell-{cols[0]}", """
        <q-td :props="props">
          <span class="ph-rank">{{ props.row._rank ?? '' }}</span><template v-if="props.row._id2 != null"><a
            :class="['ph-link', props.row._who]" :href="'/player?id=' + props.row._id">{{ props.row._name }}</a> / <a
            :class="['ph-link', props.row._who2]" :href="'/player?id=' + props.row._id2">{{ props.row._name2 }}</a></template><a v-else-if="props.row._id != null"
            :class="['ph-link', props.row._who]" :href="'/player?id=' + props.row._id">{{ props.value }}</a><template v-else>{{ props.value }}</template>
          <span v-if="props.row._note" class="ph-rownote">{{ props.row._note }}</span>
          <q-icon v-if="props.row._pin" name="push_pin" size="14px" class="q-ml-xs ph-pin-icon"/>
          <q-btn v-if="props.row._star === 'on' || props.row._star === 'off'" flat round dense size="sm"
            :icon="props.row._star === 'on' ? 'star' : 'star_outline'"
            :class="props.row._star === 'on' ? 'ph-star ph-star-on' : 'ph-star'"
            @click.stop="$parent.$emit('star', props.row._id)"/>
        </q-td>""")
    t.on("sort", lambda e: on_sort(e.args))
    if on_star is not None:
        t.on("star", lambda e: on_star(int(e.args)))
    if height and len(rows) > 8:
        t.style(f"max-height:{height}px")
    return t


change_text = metrics.change_text      # a gain shown as the change of the rating number
change_tone = metrics.change_tone      # 'win' / 'loss' / None for theme.metric(tone=...)


def is_set(v) -> bool:
    """False for None and NaN (pandas turns missing values into NaN)."""
    return v is not None and not (isinstance(v, float) and math.isnan(v)) and v is not pd.NaT


# ------------------------------------------------------------------ charts

_AXIS = dict(gridcolor="rgba(255,255,255,.08)", zerolinecolor="rgba(255,255,255,.25)",
             linecolor="rgba(255,255,255,.15)")


def style(fig: go.Figure, height: int = 380, legend: bool = True) -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=8, r=8, t=28, b=8), hovermode="closest", showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, title=None),
        dragmode=False, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, system-ui, sans-serif", color=theme.INK, size=12),
        hoverlabel=dict(bgcolor="#171226", bordercolor="rgba(255,255,255,.2)", font=dict(color=theme.INK)),
    )
    fig.update_xaxes(**_AXIS)
    fig.update_yaxes(**_AXIS)
    return fig


def plot(fig: go.Figure) -> ui.plotly:
    spec = json.loads(fig.to_json())
    spec["config"] = {"displayModeBar": False, "scrollZoom": False, "responsive": True}
    with theme.card(pad=10, cls="w-full"):
        return ui.plotly(spec).classes("w-full").style(f"height:{fig.layout.height or 380}px")


def _hover(t: pd.DataFrame) -> list[str]:
    return [f"<b>{r.date:%d-%m-%Y}</b> · {r.result} {r.sets}<br>with {r.partner}<br>vs {r.opponents}"
            f"<br>change {change_text(r.gain)} → {r.rating_after:.4f}" for r in t.itertuples()]


def rating_chart(t: pd.DataFrame, boundaries: pd.DataFrame | None = None, by_match: bool = False) -> go.Figure:
    """Rating after each match: a line plus one dot per match (win / loss). `boundaries`
    (`metrics.level_bounds`): a dotted line at each level boundary, entered or estimated, that lies
    in or near the range of the chart."""
    t = t.dropna(subset=["rating_after"])
    # by_match: one step per match instead of the calendar, so a tournament day is not a vertical pile
    t = t.assign(_x=np.arange(1, len(t) + 1) if by_match else t["date"])
    fig = go.Figure()
    if boundaries is not None and len(boundaries) and len(t):
        lo, hi = t["rating_after"].min() - 0.35, t["rating_after"].max() + 0.35
        for b in boundaries.itertuples():
            if lo <= b.value <= hi:
                fig.add_hline(y=b.value, line=dict(color="rgba(200,240,74,.45)", width=1, dash="dot"),
                              annotation_text=f"level {b.level} / {b.level + 1}" + ("" if b.entered else " (estimate)"),
                              annotation_position="top left",
                              annotation_font=dict(size=10.5, color="rgba(200,240,74,.8)"))
    fig.add_trace(go.Scatter(x=t["_x"], y=t["rating_after"], mode="lines", line=dict(color=NEUTRAL, width=2),
                             hoverinfo="skip", showlegend=False))
    for won, name, color, symbol in ((True, "Win", WIN, "circle"), (False, "Loss", LOSS, "diamond")):
        d = t[t["won"] == won]
        fig.add_trace(go.Scatter(
            x=d["_x"], y=d["rating_after"], mode="markers", name=name,
            marker=dict(color=color, size=9, symbol=symbol, line=dict(color=theme.BG, width=1.5)),
            hovertext=_hover(d), hoverinfo="text"))
    fig.update_yaxes(autorange="reversed", title="Rating", tickformat=".2f")
    if by_match:
        fig.update_xaxes(title="Match number")
    return style(fig)


def compare_chart(tables: dict[str, pd.DataFrame]) -> go.Figure:
    fig = go.Figure()
    for i, (name, t) in enumerate(tables.items()):
        t = t.dropna(subset=["rating_after"])
        fig.add_trace(go.Scatter(
            x=t["date"], y=t["rating_after"], mode="lines+markers", name=name,
            line=dict(color=SERIES[i % len(SERIES)], width=2), marker=dict(size=5),
            hovertext=_hover(t), hoverinfo="text"))
    fig.update_yaxes(autorange="reversed", title="Rating", tickformat=".2f")
    return style(fig, height=420)


def signed_bar_chart(x, y, y_title: str, fmt: str = "+.3f") -> go.Figure:
    """Bars above / below zero; the sign is also printed on each bar."""
    colors = [WIN if v >= 0 else LOSS for v in y]
    fig = go.Figure(go.Bar(x=list(x), y=list(y), marker=dict(color=colors, cornerradius=4),
                           text=[format(v, fmt) if v else "" for v in y], textposition="outside", cliponaxis=False,
                           hovertemplate="%{x}<br>%{y:" + fmt + "}<extra></extra>"))
    fig.update_yaxes(title=y_title, zeroline=True, zerolinewidth=1)
    fig.update_xaxes(type="category")
    return style(fig, height=320, legend=False)


def change_bar_chart(x, gains, y_title: str = "Rating change") -> go.Figure:
    """Rating change per bar from gains (positive = improvement), shown like every rating delta: as the
    change of the rating number, green when negative. The axis runs downwards like the rating chart's,
    so an improvement still points up."""
    changes = [round(-float(g), 4) + 0.0 for g in gains]
    fig = signed_bar_chart(x, changes, y_title)
    fig.update_traces(marker_color=[WIN if v < 0 else LOSS if v > 0 else NEUTRAL for v in changes])
    fig.update_yaxes(autorange="reversed")
    return fig


def calendar_heatmap(daily: pd.DataFrame) -> go.Figure:
    """Weeks across, weekdays down, brighter = more matches that day."""
    d = daily.copy()
    d["week"] = d["date"] - pd.to_timedelta(d["date"].dt.day_of_week, unit="D")
    weeks = pd.date_range(d["week"].min(), d["week"].max(), freq="7D")
    days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    z = [[None] * len(weeks) for _ in days]
    text = [[""] * len(weeks) for _ in days]
    pos = {w: i for i, w in enumerate(weeks)}
    for r in d.itertuples():
        i, j = r.date.weekday(), pos[r.week]
        z[i][j] = r.matches
        text[i][j] = (f"{r.date:%a %d-%m-%Y}<br>{r.matches} match{'es' if r.matches != 1 else ''}, "
                      f"{int(r.wins)} won<br>rating change {change_text(r.net_gain)}")
    zmax = max(3, int(d["matches"].max()))
    scale = [[i / (len(SEQUENTIAL) - 1), col] for i, col in enumerate(SEQUENTIAL)]
    fig = go.Figure(go.Heatmap(
        z=z, x=weeks, y=days, text=text, hoverinfo="text", colorscale=scale, zmin=1, zmax=zmax,
        xgap=2, ygap=2, hoverongaps=False,
        colorbar=dict(title="Matches", thickness=10, len=0.8, dtick=1)))
    fig.update_yaxes(autorange="reversed")
    return style(fig, height=260, legend=False)
