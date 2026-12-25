"""Stats: averages, medians and totals over the chosen player's matches (all seasons, or those picked)."""
from __future__ import annotations

from nicegui import ui

from padel import metrics, rating
from padel import ui as kit
from padel.core import theme

HELP = {"Performance rating": kit.PERF_HELP, "Player performance rating": kit.PLAYER_PERF_HELP,
        "Team performance rating": kit.TEAM_PERF_HELP}


def render() -> None:
    c = kit.ctx()
    with theme.page_shell("Stats", active="stats"):
        if kit.no_data(c):
            return

        @ui.refreshable
        def body() -> None:
            pid, t = kit.perspective(c)
            if t.empty:
                kit.empty_selection()
                return
            _body(c, pid, t)

        kit.perspective_bar(c, body.refresh)
        body()


def _body(c: kit.Ctx, pid: int, t) -> None:
    ui.label("Ratings are at the start of each match. Averages are means, with the median below. With more "
             "than one season imported, pick seasons at the top.").classes("ph-muted text-sm")
    # where this player stands on each number among the leaderboard's players (only over all seasons:
    # the leaderboard has no season filter, so with seasons picked the numbers would not match)
    ranks = {}
    if len(t) == len(c.table(pid)) and c.leaderboard_to_build(metrics.LEADERBOARD_MIN_MATCHES) <= kit.QUICK_BUILD_PLAYERS:
        board = metrics.filter_leaderboard(c.leaderboard(metrics.LEADERBOARD_MIN_MATCHES))
        ranks = metrics.stat_ranks(board, pid)
        if ranks:
            with ui.row().classes("items-center gap-1"):
                ui.label(f"The small rank under a number is the place among the {len(board)} players with "
                         f"{metrics.LEADERBOARD_MIN_MATCHES} or more matches. See them on the").classes(
                    "ph-muted text-sm")
                ui.link("leaderboard", "/leaderboard").classes("ph-link text-sm")
    minutes = metrics.match_minutes(c.raw, t)
    items = metrics.stats(t, c.table(pid), minutes)
    even = rating.win_chance(metrics.EVEN_GAP, c.win_k)
    captions = {
        "By rating gap": f"Win % by how strong the opponents were. About even is a gap of up to {metrics.EVEN_GAP:g}, "
                         f"a win chance of about {1 - even:.0%} to {even:.0%}. 'Perf.' is the performance per match, "
                         "which takes the strength of both teams into account: negative (green) is better than "
                         "expected.",
        "By situation": "Three comparisons, two tiles each. 'Perf.' as above.",
        "By round": "Tournament matches by the round the KNLTB page gives, and the leagues.",
        "By category": "As the name of the draw says.",
        "By match length": f"{int(minutes.notna().sum())} of {len(t)} matches have a length. Only the old MijnKNLTB "
                           "page gave one, for tournaments; profiel.knltb.nl does not."}
    for section in dict.fromkeys(i["section"] for i in items):
        if section == "Rating changes":         # after the splits: they are one of them, in a table
            _clubs(t)
        theme.heading(section, captions.get(section))
        with theme.grid():
            for i in items:
                if i["section"] == section:
                    detail = i["detail"]
                    if i["stat"] in ranks:
                        rank, n, _col = ranks[i["stat"]]
                        place = f"{metrics.ordinal(rank)} of {n}"
                        detail = f"{detail} · {place}" if detail else place
                    theme.metric(i["stat"], i["value"], detail, help=i["help"] or HELP.get(i["stat"]),
                                 value_tone=i["tone"], tone=i["detail_tone"])


def _clubs(t) -> None:
    clubs = metrics.club_stats(t)
    if clubs.empty:
        return
    theme.heading("By club", f"{int(clubs['matches'].sum())} of {len(t)} matches have a club on the KNLTB page. "
                             "A club written in two ways counts once.")
    kit.stat_table(clubs, ["club", "matches", "wins", "losses", "win_pct", "net_gain", "avg_performance"], height=420)
