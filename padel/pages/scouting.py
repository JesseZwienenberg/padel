"""Scouting: a group of players (a tournament category, a club) lined up against me."""
from __future__ import annotations

import re

import pandas as pd
from nicegui import run, ui

from padel import browser, db, importer, metrics, parser
from padel import ui as kit
from padel.core import theme
from padel.pages.import_data import COLLECT_PREFS

PLAYER_COLS = ["player", "rating_now", "rating_date", "history", "matches", "win_pct", "last10_win_pct",
               "form_rating", "form_offset", "vs_me", "with_me"]
PAIR_COLS = ["pair", "together", "opp_avg", "gap", "win_chance", "form_chance", "expected", "gain_if_won",
             "gain_if_lost"]
REPORT_PLAYER_COLS = ["player", "rating_now", "form_rating", "form_offset", "last10_win_pct", "win_pct", "matches",
                      "last_played", "vs_me", "with_me"]
REPORT_MATCH_COLS = ["date", "result", "sets", "partner", "opponents", "gain"]
REPORT_LATEST = 5       # matches per list in a team report
ROSTER_COLS = ["team", "seed", "player", "page_url", "state", "imported_at", "last_match", "rating_listed",
               "rating_now", "matches", "club"]
ROSTER_LABELS = {"team": "Team", "seed": "Seed", "player": "Player", "club": "Club", "rating_listed": "Rating on list",
                 "rating_now": "Rating in database", "matches": "Matches", "state": "Their page",
                 "imported_at": "Imported on", "last_match": "Last match on page",
                 "page_url": "KNLTB"}
ROSTER_FORMATS = {"team": "int", "seed": "int", "rating_listed": "f4", "rating_now": "f4", "matches": "int",
                  "imported_at": "date", "last_match": "date", "page_url": None}
TOURNAMENT_HELP = ("On MijnKNLTB open the tournament, go to **Onderdelen** and click your category: the page with "
                   "the list **Inschrijvingen**. Start the bookmark from the Import page (psave) there and tap **Send "
                   "to padel app**: it brings the list, and for every registered player the matches on their "
                   "MijnKNLTB profile (who they played with and against, and when), so the app can find them in your "
                   "data or on profiel.knltb.nl through the people they played. Or save the page (Ctrl+S, or save "
                   "the page from the browser menu on a phone) and upload it here. The list is there before the "
                   "schedule is; when more teams register, do it again: the group is updated.\n\n"
                   "Once the draw is made, the bookmark brings the groups (Groep A, B, …) along. To update only those "
                   "(the schedule, the results), start it on the page of a group; or save that page and upload it.")


def render() -> None:
    c = kit.ctx()
    with theme.page_shell("Scouting", active="scouting", subtitle=(
            "A group is a list of players: a tournament category (from its saved page), your club, people "
            "you know. This page lines the group up against you.")):
        if kit.no_data(c):
            return
        _scouting()


def _scouting() -> None:
    state = kit.load_prefs("scouting", {"group": None, "partner": None})
    from_site = kit.query("from") == "mijnknltb"     # opened by the bookmark's "Send to padel app" on MijnKNLTB
    refs: dict = {}

    def remember() -> None:
        kit.save_prefs("scouting", {"group": state["group"], "partner": state["partner"]})

    def select_group(gid) -> None:
        state["group"] = gid
        remember()
        body.refresh()

    def new_group(name_input) -> None:
        name = (name_input.value or "").strip()
        if not name:
            ui.notify("Type a name for the group first.", type="warning")
            return
        with db.session_scope() as s:
            gid = db.create_group(s, name)
        kit.refresh()
        select_group(gid)

    async def tournament_page(e) -> None:
        data = await e.file.read()
        page = await run.io_bound(parser.parse_category_page, data)
        draws = await run.io_bound(parser.parse_draws, data)
        e.sender.reset()
        if draws and not parser.is_category_page(data):         # the page of a group, or only the groups
            with db.session_scope() as s:
                gid = importer.import_draws(s, draws)
            if gid is None:
                ui.notify("These players are in no category here yet: import the category page (the list "
                          "Inschrijvingen) first, then the group again.", type="warning", multi_line=True, timeout=10000)
                return
            kit.refresh()
            ui.notify(f"{', '.join(d.name for d in draws)} of {draws[0].category}: "
                      f"{sum(len(d.teams) for d in draws)} teams.", type="positive")
            select_group(gid)
            return
        if not page.ok:
            ui.notify(" ".join(page.errors) or "No registered players on this page.", type="warning",
                      multi_line=True, timeout=10000)
            return
        with db.session_scope() as s:
            gid = importer.import_category(s, page)
            importer.import_draws(s, draws, gid)
        kit.refresh()
        read = [h for h in page.played.values() if h.matches]
        n = sum(len(h.matches) for h in read)
        note = parser.export_note(data) if page.played else None
        trouble = note.split(". ", 1)[1] if note and ". " in note else ""     # who could not be read, stopped
        ui.notify(f"{importer.category_group_name(page)}: {len(page.players)} players in {len(page.entries)} teams."
                  + (f" From MijnKNLTB: {n} padel match{'es' if n != 1 else ''} of {len(read)} of them, to find "
                     "them by." if page.played else "")
                  + (f" {len(draws)} group{'s' if len(draws) != 1 else ''} of the draw." if draws else "")
                  + (f" {trouble}" if trouble else ""),
                  type="positive", multi_line=True, timeout=10000 if page.played else 5000)
        select_group(gid)

    def set_members(gid: int, ids) -> None:
        with db.session_scope() as s:
            db.set_group_members(s, gid, ids)
        kit.refresh()
        body.refresh()

    @ui.refreshable
    def body() -> None:
        c = kit.ctx()       # groups change on this page, so read them fresh
        groups = c.groups or {}
        labels = c.player_labels()
        if state["group"] not in groups:
            state["group"] = next(iter(groups), None)

        with ui.row().classes("items-center gap-3 w-full").style("flex-wrap:wrap"):
            if groups:
                ui.select({gid: g["name"] for gid, g in groups.items()}, value=state["group"], label="Group",
                          on_change=lambda e: select_group(e.value)).props("outlined dense options-dense").style(
                    "flex:1 1 220px;max-width:380px").mark("group-select")
            name = ui.input("New group").props("outlined dense").style("flex:1 1 180px;max-width:300px").mark(
                "group-name")
            ui.button("Add group", icon="add", on_click=lambda: new_group(name)).props(
                "unelevated rounded no-caps").mark("group-add")
        with ui.expansion("New group from a tournament page", icon="upload_file",
                          value=not groups or from_site).classes("w-full ph-card"):
            ui.markdown(TOURNAMENT_HELP).classes("ph-muted text-sm")
            refs["upload"] = ui.upload(label="Saved category page (.html, .mht)", auto_upload=True,
                                       on_upload=tournament_page, on_rejected=kit.upload_refused,
                                       max_file_size=20_000_000).props(
                f'accept="{kit.SAVED_PAGES}" flat color=secondary').mark(
                "tournament-upload")
        if not groups:
            theme.note("No groups yet. Upload a tournament page, or give a group a name and add its players.")
            return

        gid = state["group"]
        group = groups[gid]
        members = [m for m in group["members"] if m in labels]

        # ---- who is in it
        kit.grey_others(ui.select(labels, value=members, label=f"Players in '{group['name']}'", multiple=True,
                                  with_input=True, on_change=lambda e: set_members(gid, e.value or [])).props(
            "outlined dense use-chips options-dense").classes("w-full").mark("group-members"))
        with ui.expansion("Add players by pasting names", icon="content_paste").classes("w-full ph-card"):
            ui.label("Paste the player list of a tournament: one name per line, or separated by ' / ' or "
                     "commas. Players that are in the database are added; the others are listed, so you know "
                     "whose page to save and import.").classes("ph-muted text-sm")
            box = ui.textarea("Names").props("outlined autogrow").classes("w-full").mark("group-paste")

            def add_pasted() -> None:
                found, unknown = metrics.match_names(box.value or "", labels)
                state["unknown"] = unknown
                set_members(gid, sorted(set(members) | set(found)))
                ui.notify(f"{len(found)} player{'s' if len(found) != 1 else ''} matched, {len(unknown)} not in "
                          "the database.", type="positive" if found else "warning")

            ui.button("Add these players", on_click=add_pasted).props("unelevated rounded no-caps").mark(
                "group-paste-add")
        if state.get("unknown"):
            theme.note("Not in the database yet: " + ", ".join(state["unknown"]) + ". Import a page on which they "
                       "appear (their own, or an opponent's) and paste the list again.", "warning")

        with ui.row().classes("w-full justify-end"):
            def ask_delete() -> None:
                with ui.dialog() as dialog, ui.card():
                    ui.label(f"Delete the group '{group['name']}'?").classes("text-base")
                    ui.label("Only the list is deleted. The players and their matches stay.").classes(
                        "ph-muted text-sm")
                    with ui.row().classes("w-full justify-end gap-2"):
                        ui.button("Cancel", on_click=dialog.close).props("flat no-caps")

                        def do_delete() -> None:
                            with db.session_scope() as s:
                                db.delete_group(s, gid)
                            kit.refresh()
                            dialog.close()
                            select_group(None)

                        ui.button("Delete group", on_click=do_delete).props("unelevated no-caps color=negative")
                dialog.open()

            ui.button("Delete this group", icon="delete_outline", color=None, on_click=ask_delete).props(
                "flat dense no-caps").style(f"color:{theme.MUTED}")

        if not members and not group["roster"]:
            theme.note("This group has no players yet. Pick them above or paste a list of names.")
            return
        _collect_help(gid)
        rows = _player_rows(c, members)
        top = ui.column().classes("w-full gap-4")        # my group in the draw: above the long lists
        roster = _roster(c, group, rows) if group["roster"] else None
        if roster is not None and group["draws"]:
            with top:
                _draws(c, group, rows, roster)
        if not members:
            return
        _players(rows, members)
        _pairs(c, members, state, remember, rows, roster, _draw_names(group))

    body()
    if from_site and "upload" in refs:     # the category page sent by the bookmark goes to the uploader
        ui.run_javascript(browser.receiver(refs["upload"].id, browser.TOURNAMENT_SITE))


def _player_rows(c: kit.Ctx, members: list[int]) -> pd.DataFrame:
    """The leaderboard rows of the members, with my own records against and with each of them."""
    rows = c.player_rows(members)
    if c.me_id is not None:
        return rows.merge(metrics.head_to_head_records(c.table(c.me_id), rows["player_id"]), on="player_id",
                          how="left")
    return rows.assign(vs_me=None, with_me=None)


COLLECT_HELP = ("The bookmark from the Import page can read the match histories of this whole group in one go. "
                "Tap the button, start the bookmark (psave) on the KNLTB page that opens, tap **More players** "
                "there and then **Start**: this group is chosen already. Players without a known link to their "
                "profile are read as soon as they turn up as partner or opponent of someone who is read. When the "
                "tournament page came in with the bookmark, it first looks at the people they played (only down to "
                "the day they met); when nobody else is left, it also looks at the partners and opponents it met, "
                "to find them. You can stop it at any time and keep what was read.")


def _collect_help(gid: int) -> None:
    """How to bring in the match histories of the whole group with the browser script; the button makes
    this group the choice on the page that script opens (`import_data._collect`) and opens the KNLTB site."""
    def choose() -> None:
        kit.save_prefs("collect", {**kit.load_prefs("collect", COLLECT_PREFS), "what": f"group:{gid}"})
        ui.navigate.to(metrics.OWN_DASHBOARD_URL, new_tab=True)

    with ui.expansion("Import the matches of this whole group", icon="bookmark").classes("w-full ph-card").mark(
            "collect-group"):
        ui.markdown(COLLECT_HELP).classes("text-sm")
        ui.button("Open profiel.knltb.nl for this group", icon="open_in_new", on_click=choose).props(
            "unelevated rounded no-caps").mark("collect-group-open")


def _roster(c: kit.Ctx, group: dict, rows: pd.DataFrame) -> pd.DataFrame:
    """The registered teams of a tournament category: who is in the database, whose own page is
    imported and how recent it is, with a link to open each player's page by hand."""
    fresh = metrics.import_freshness(c.seasons, c.imports, c.raw, c.orders, c.players, c.me_id)
    roster = metrics.roster_table(group["roster"], group["roster_ids"], group["roster_at"], rows, fresh,
                                  c.match_counts(), dict(zip(c.players["player_id"], c.players["profile_id"])))
    when = f"list of {pd.Timestamp(group['roster_at']):%-d %b %Y}" if group["roster_at"] else None
    start = f"starts {pd.Timestamp(group['starts_on']):%-d %b %Y}" if group["starts_on"] else None
    theme.heading("Registered teams", " · ".join(x for x in (metrics.roster_summary(roster), start, when) if x))
    ui.label("The link opens a player's rating page to save and import, or their page in the tournament when "
             "their profile is not known yet (the profile is one click from there). 'No own page': only known "
             "through other players' pages. 'Out of date': newer matches of theirs came in through someone "
             "else's page since.").classes("ph-muted text-sm")
    cols = [col for col in ROSTER_COLS if col != "seed" or roster["seed"].notna().any()]
    shown = roster.assign(state=[f"{st} · {int(n)} newer" if st == "out of date" else st
                                 for st, n in zip(roster["state"], roster["newer_elsewhere"])])
    if roster["status"].nunique() > 1:      # main draw and reserve list: say which
        cols.insert(1, "status")
    t = kit.table(shown, cols, height=620, labels={**ROSTER_LABELS, "status": "List"}, formats=ROSTER_FORMATS)
    # plain links: you open and save the page yourself, the app never contacts the site
    t.add_slot("body-cell-page_url", """
        <q-td :props="props"><a v-if="props.row.page_url" class="ph-link" :href="props.row.page_url"
          target="_blank" rel="noopener noreferrer">{{ props.row.page_url.includes('profiel.knltb.nl')
          ? 'match history' : 'tournament page' }} ↗</a></q-td>""")
    t.mark("roster")
    return roster


def _players(rows: pd.DataFrame, members: list[int]) -> None:
    theme.heading("The players", "Strongest rating first. 'Me against' and 'Me with' are my own records with "
                                 "each of them. A partial history only covers their matches against or with "
                                 "imported players; an old rating date means their page needs a fresh import.")
    kit.table(rows, PLAYER_COLS, height=560)
    unrated = sorted(set(members) - set(rows["player_id"]))
    if unrated:
        ui.label(f"{len(unrated)} player(s) of the group have no rated match in the database and are not "
                 "listed.").classes("ph-muted text-sm")


def _outlook(c: kit.Ctx, us: list[dict], them: list[dict], form: dict, genders: dict) -> dict:
    """`metrics.pair_outlook` for two teams of {"player_id" (or None), "rating"}, with the win chance on form
    (`form`: {player id: form rating}) and the rating gap within the opponents."""
    sexes = tuple([genders.get(p["player_id"]) if genders.get(p["player_id"]) in ("M", "F") else None for p in t]
                  for t in (us, them))
    o = metrics.pair_outlook([p["rating"] for p in us], [p["rating"] for p in them], sexes, c.c, c.win_k)
    o["form_chance"] = metrics.form_win_chance(*[[(p["rating"], form.get(p["player_id"])) for p in t]
                                                 for t in (us, them)], sexes, c.c, c.win_k)
    return {**o, "gap": abs(them[0]["rating"] - them[1]["rating"])}


TWO_LINES = """<template v-for="(n, i) in props.value.split(' / ')"><br v-if="i">{{ n }}</template>"""


def _report_links(t: ui.table, open_report, name: str = "{{ props.value }}") -> None:
    """Make the "pair" column open the team report of its row: `open_report(row number)`. A row with `vs_us`
    empty is my own team and stays plain text. name: how the pair is written (`TWO_LINES`)."""
    t.props(remove="virtual-scroll")     # with it, $parent in a cell is not the table: the tap gets lost
    t.add_slot("body-cell-pair", """
        <q-td :props="props"><a v-if="props.row.vs_us !== null" class="ph-link" href="#" role="button"
          @click.prevent="$parent.$emit('report', props.row._i)">%(name)s</a>
          <b v-else>%(name)s</b></q-td>""" % {"name": name})

    async def report(e) -> None:
        await open_report(int(e.args))

    t.on("report", report)


def _draw_names(group: dict) -> dict[int, str]:
    """{registered team: "C"}: the group of the draw each team is in."""
    of = {p["key"]: re.sub(r"^(groep|poule)\s+", "", d["name"], flags=re.I)
          for d in group["draws"] for t in d["teams"] for p in t}
    keys = ((r["team"], parser.player_key(r["url"])) for r in group["roster"])
    return {team: of[key] for team, key in keys if key in of}


def _draws(c: kit.Ctx, group: dict, rows: pd.DataFrame, roster: pd.DataFrame) -> None:
    """The groups (Groep A, B, ...) of the category: everybody's chance to win theirs, and the matches. Opens
    on mine."""
    players = {parser.player_key(r["url"]): {"name": x.player, "rating": float(x.rating_use) if pd.notna(x.rating_use)
                                             else None, "player_id": int(x.player_id) if pd.notna(x.player_id) else None}
               for r, x in zip(group["roster"], roster.itertuples())}
    form = dict(zip(rows["player_id"], rows["form_rating"]))
    genders = c.players.set_index("player_id")["gender"].to_dict()

    def chance(a: list[dict], b: list[dict]) -> tuple[float, float | None]:
        o = _outlook(c, a, b, form, genders)
        return o["win_chance"], o["form_chance"]

    draws = {d["key"]: d for d in group["draws"]}
    is_me = lambda p: c.me_id is not None and p["player_id"] == c.me_id      # noqa: E731
    mine = next((k for k, d in draws.items()
                 if any(is_me(players.get(p["key"], {"player_id": None})) for t in d["teams"] for p in t)), None)
    names = {k: d["name"] + (" (mine)" if k == mine else "") for k, d in draws.items()}
    theme.heading("My group" if mine else "The groups",
                  "The chance to win the group and to end in the first two, from the win chance of every match still "
                  "to play and the results so far. 'On form' uses the form ratings. Teams that would end equal "
                  "share the chance.")

    @ui.refreshable
    def show(key: str) -> None:
        d = draws[key]
        view = metrics.pool_view(d, players, chance)
        teams = view["teams"]
        pair = lambda t: " / ".join(p["name"] for p in t["players"])      # noqa: E731
        us = next((i for i, t in enumerate(teams) if any(is_me(p) for p in t["players"])), None)
        ours = {(m["b"] if m["a"] == us else m["a"]): m for m in view["matches"] if us in (m["a"], m["b"])}
        out = []
        for i, t in enumerate(teams):
            row = {"pair": pair(t), "record": f"{t['won']}-{t['lost']}", "first": t["first"], "top2": t["top2"],
                   "first_form": t["first_form"]}
            ratings = [p["rating"] for p in t["players"]]
            row["opp_avg"] = sum(ratings) / len(ratings) if None not in ratings else None
            if us is not None:
                m = ours.get(i)
                turn = (lambda p: None if p is None else p if m["a"] == us else 1 - p) if m else (lambda p: None)
                row |= {"vs_us": None if m is None else "played" if m["winner"] is not None else "to play",
                        "win_chance": turn(m and m["chance"]), "form_chance": turn(m and m["form"])}
            out.append(row)
        cols = ["pair", "record", "first", "top2", "first_form"] + (["win_chance", "form_chance"] if us is not None
                                                                    else []) + ["opp_avg"]
        pct = lambda v: kit.format_value(v, "pct")      # noqa: E731
        if us is not None and not view["complete"]:
            t, coming = teams[us], [m for m in view["matches"] if us in (m["a"], m["b"]) and m["winner"] is None]
            on_form = f"{pct(t['first_form'])} on form" if t["first_form"] is not None else None
            with theme.grid():
                theme.metric("We win the group", pct(t["first"]), on_form)
                theme.metric("We end in the first two", pct(t["top2"]), f"now {t['won']}-{t['lost']}")
                if coming:
                    m = coming[0]
                    p = m["chance"]
                    when = pd.Timestamp(m["at"]) if m["at"] else None
                    theme.metric("Next match", (f"Round {m['round']}" if m["round"] else "not planned yet") if when is None else
                                 f"{when:%d-%m %H:%M}" if "T" in m["at"] else f"{when:%d-%m}",
                                 ("no date yet, " if when is None and m["round"] else "")
                                 + "against " + pair(teams[m["b"] if m["a"] == us else m["a"]]))
                    theme.metric("Win chance in it", pct(None if p is None else p if m["a"] == us else 1 - p))
        if view["complete"]:
            theme.note("All matches of this group are played: the order is the final one.", "ok")
            cols = ["pair", "record", "opp_avg"]
        t = kit.table(pd.DataFrame(out), cols, labels={
            "pair": "Team", "record": "W-L", "first": "Wins group", "top2": "First two", "first_form": "Wins, on form",
            "win_chance": "We beat them", "form_chance": "On form", "opp_avg": "Average rating"},
            formats={"record": None, "first": "pct", "top2": "pct", "first_form": "pct", "form_chance": "pct",
                     "opp_avg": "f4"})
        t.mark("pool")
        if us is not None:
            for r, row in zip(t.rows, out):
                r["vs_us"] = row["vs_us"]
            mates = teams[us]["players"]
            mate = next((p for p in mates if not is_me(p)), None)

            async def report(i: int) -> None:
                them = teams[i]["players"]
                if (mate is None or mate["player_id"] is None or len(them) != 2
                        or any(p["rating"] is None for p in (*mates, *them))):
                    ui.notify("No report: a rating of one of the four players is missing.", type="warning")
                    return
                await _team_report(c, c.me_id, mate["player_id"],
                                   {"pair": out[i]["pair"], "players": them, **_outlook(c, mates, them, form, genders)}, rows)

            _report_links(t, report, TWO_LINES)
        else:
            t.add_slot("body-cell-pair", f'<q-td :props="props">{TWO_LINES}</q-td>')
        if any(row["first"] is None for row in out):
            missing = sorted({p["name"] for x in teams for p in x["players"] if p["rating"] is None})
            theme.note(f"No chances: no rating known of {', '.join(missing)}. If they registered later, import the "
                       "category page again.", "warning")

        games = []
        for m in view["matches"]:
            a, b = (m["b"], m["a"]) if m["b"] == us else (m["a"], m["b"])      # my team first
            flip = a != m["a"]
            p = m["chance"]
            sets = " ".join(f"{y}-{x}" if flip else f"{x}-{y}" for x, y in m["sets"])
            at = m["at"] or ""
            games.append({"day": pd.Timestamp(at[:10]) if at else pd.NaT, "time": at[11:] or None, "round": m["round"],
                          "team1": pair(teams[a]), "team2": pair(teams[b]),
                          "win_chance": None if p is None else 1 - p if flip else p,
                          "score": None if m["winner"] is None else
                          f"{'won' if m['winner'] == a else 'lost'} {sets}".strip()})
        ui.label("Matches, the chance and the result seen from the first team").classes("ph-muted text-sm")
        # nothing planned yet: the round says more than two empty columns
        when = ["day", "time"] if any(m["at"] for m in view["matches"]) or not any(m["round"] for m in view["matches"]) \
            else ["round"]
        t = kit.table(pd.DataFrame(games), [*when, "team1", "team2", "win_chance", "score"],
                  labels={"day": "Date", "time": "Time", "round": "Round", "team1": "Team", "team2": "Against", "score": "Result"},
                  formats={"day": "date", "time": None, "round": None, "team1": None, "team2": None, "score": None}).mark("pool-matches")
        for col in ("team1", "team2"):
            t.add_slot(f"body-cell-{col}", f'<q-td :props="props">{TWO_LINES}</q-td>')
        ui.label(f"Read on {pd.Timestamp(d['read_at']):%d-%m-%Y}. For newer results start the bookmark on the "
                 "page of the group on MijnKNLTB.").classes("ph-muted text-sm")

    start = mine or next(iter(draws))
    if len(draws) > 1:
        ui.select(names, value=start, label="Group of the draw", on_change=lambda e: show.refresh(e.value)).props(
            "outlined dense options-dense").style("max-width:300px").classes("w-full").mark("draw-select")
    show(start)


def _pairs(c: kit.Ctx, members: list[int], state: dict, remember, rows: pd.DataFrame,
           roster: pd.DataFrame | None = None, draw_of: dict[int, str] | None = None) -> None:
    """Me and a partner against the pairs of the group: the registered teams when the group comes from
    a tournament page, else the pairs who have played together in the database."""
    if c.me_id is None:
        return
    draw_of = draw_of or {}
    me = c.me_id
    mine = c.table(me)
    labels = c.player_labels()
    latest = metrics.latest_ratings(c.raw).set_index("player_id")["rating"]
    genders = c.players.set_index("player_id")["gender"].to_dict()
    partners = {pid: label for pid, label in labels.items() if pid != me}
    form = dict(zip(rows["player_id"], rows["form_rating"]))      # of me and my partner: added in table()
    form[me] = metrics.performance_offsets(mine)["form_rating"]
    teams = metrics.roster_teams(roster) if roster is not None else None
    my_team = next((t for t in teams or [] if any(p["player_id"] == me for p in t["players"])), None)
    picked = {"partner": state["partner"]}
    if my_team:         # registered with this partner: start from them, whoever was chosen last time
        mate = next((p["player_id"] for p in my_team["players"] if p["player_id"] not in (me, None)), None)
        picked["partner"] = mate if mate in partners else picked["partner"]
    if picked["partner"] not in partners:
        picked["partner"] = int(mine["partner_id"].mode().iloc[0]) if len(mine) else next(iter(partners), None)

    if teams is not None:
        theme.heading("Teams against me",
                      "Every registered team against me and the partner chosen here. A player's rating is the "
                      "one on the list, unless the database has a newer one. Tap a pair for the team report. "
                      "'On form' is the win chance when everyone plays as in their last 10 matches; the last two "
                      "columns are what a normal win or loss would do to my rating.")
    else:
        theme.heading("Pairs against me",
                      "The pairs in this group who have played together in the database, against me and the "
                      "partner chosen here. Tap a pair for the team report. 'On form' is the win chance when "
                      "everyone plays as in their last 10 matches; the last two columns are what a normal win or "
                      "loss would do to my rating.")

    def outlook(partner: int, a: dict, b: dict) -> dict:
        """a, b: {"player_id" (or None), "rating"} of the two opponents."""
        o = _outlook(c, [{"player_id": p, "rating": latest[p]} for p in (me, partner)], [a, b], form, genders)
        both = a["player_id"] is not None and b["player_id"] is not None
        return {**o, "whatif": f"/whatif?a={me},{partner}&b={a['player_id']},{b['player_id']}" if both else None}

    @ui.refreshable
    def table() -> None:
        partner = picked["partner"]
        if partner is None or me not in latest.index or partner not in latest.index:
            theme.note("Nothing to show yet: my partner has no rating in the database.")
            return
        if partner not in form:
            form[partner] = metrics.performance_offsets(c.table(partner))["form_rating"]
        together = metrics.group_pairs(c.raw, [m for m in members if m not in (me, partner)])
        out, cols = [], PAIR_COLS
        if teams is not None:
            cols = ["team", "seed"] + PAIR_COLS if roster["seed"].notna().any() else ["team"] + PAIR_COLS
            if draw_of:
                cols = ["draw", *cols]
            n_together = {(r.p1_id, r.p2_id): r.matches for r in together.itertuples()}
            skipped = 0
            for t in teams:
                ps = t["players"]
                if t is my_team or any(p["player_id"] in (me, partner) for p in ps):
                    continue
                if len(ps) != 2 or any(p["rating"] is None for p in ps):
                    skipped += 1
                    continue
                ids = sorted(p["player_id"] for p in ps) if all(p["player_id"] is not None for p in ps) else None
                out.append({"draw": draw_of.get(t["team"]), "team": t["team"], "seed": t["seed"], "pair": f"{ps[0]['name']} / {ps[1]['name']}",
                            "together": n_together.get(tuple(ids), 0) if ids else None,
                            "players": ps, **outlook(partner, ps[0], ps[1])})
            if skipped:
                ui.label(f"{skipped} team(s) without a rating on the list are left out.").classes("ph-muted text-sm")
        else:
            for r in together.itertuples():
                if r.p1_id not in latest.index or r.p2_id not in latest.index:
                    continue
                ps = [{"name": r.p1, "player_id": r.p1_id, "rating": latest[r.p1_id]},
                      {"name": r.p2, "player_id": r.p2_id, "rating": latest[r.p2_id]}]
                out.append({"pair": f"{r.p1} / {r.p2}", "together": r.matches, "players": ps,
                            **outlook(partner, *ps)})
        if not out:
            theme.note("No pairs to show yet: nobody in this group has played together in the database.")
            return
        out.sort(key=lambda r: r["opp_avg"])
        df = pd.DataFrame(out)
        t = kit.table(df, cols + ["whatif"], height=620,
                      labels={"draw": "Group", "team": "Team", "seed": "Seed", "pair": "Pair", "together": "Matches together",
                              "opp_avg": "Their avg", "gap": "Rating gap", "form_chance": "On form", "whatif": ""},
                      formats={"draw": None, "team": "int", "seed": "int", "together": "int", "opp_avg": "f4", "gap": "f2",
                               "form_chance": "pct", "whatif": None})
        _report_links(t, lambda i: _team_report(c, me, partner, out[i], rows))
        # every score of this matchup in the What-if calculator
        t.add_slot("body-cell-whatif", """
            <q-td :props="props"><a v-if="props.value" class="ph-link" :href="props.value">all scores</a></q-td>""")
        t.mark("pairs")

    def set_partner(e) -> None:
        picked["partner"] = state["partner"] = e.value
        remember()
        table.refresh()

    kit.grey_others(ui.select(partners, value=picked["partner"], label="My partner", with_input=True,
                              on_change=set_partner).props(
        "outlined dense options-dense").style("max-width:380px").classes("w-full").mark("my-partner"))
    table()


async def _team_report(c: kit.Ctx, me: int, partner: int, team: dict, rows: pd.DataFrame) -> None:
    """Everything the database knows of one pair of opponents, in a dialog. team: a row of the pairs table."""
    known = [p["player_id"] for p in team["players"] if p["player_id"] is not None]
    with ui.dialog().props("maximized") as dialog, ui.card().classes("w-full items-stretch").mark("team-report"):
        with ui.element("div").classes("w-full").style("max-width:1100px;margin:0 auto"):
            with ui.row().classes("w-full items-start justify-between no-wrap"):
                with ui.element("div"):
                    theme.heading(team["pair"], f"Against {c.name(me)} / {c.name(partner)}")
                ui.button(icon="close", color=None, on_click=dialog.close).props(
                    'flat round aria-label="Close"').mark("team-report-close")
            content = ui.column().classes("w-full gap-3 q-mt-md")
            with content:
                ui.spinner(size="lg")
    dialog.on("hide", dialog.delete)
    dialog.open()

    def work() -> dict:
        return metrics.team_report({p: c.table(p) for p in (me, partner)}, tables)

    tables = await run.io_bound(lambda: {p: c.table(p) for p in known})
    r = await run.io_bound(work)
    if dialog.is_deleted:       # closed before it was ready
        return
    content.clear()
    with content:
        _report_body(c, me, partner, team, rows, tables, r)


def _report_body(c: kit.Ctx, me: int, partner: int, team: dict, rows: pd.DataFrame, tables: dict, r: dict) -> None:
    together, players = r["together"], team["players"]
    pct = lambda v: kit.format_value(v, "pct")      # noqa: E731
    with theme.grid():
        theme.metric("Win chance", pct(team["win_chance"]), "on the ratings")
        shift = None if team["form_chance"] is None else round(100 * (team["form_chance"] - team["win_chance"]))
        theme.metric("Win chance on form", pct(team["form_chance"]),
                     "too few rated matches of them" if shift is None else "same as on the ratings" if not shift else
                     f"{abs(shift)} points {'better' if shift > 0 else 'worse'} for us",
                     tone=None if not shift else "win" if shift > 0 else "loss",
                     help="With the form rating (last 10 rated matches, at least 5) of all four players instead of "
                          "their rating. Someone without a form rating counts with their rating. Ten matches is "
                          "not many: read it as a hint.")
        weak, strong = sorted(players, key=lambda p: -p["rating"])
        theme.metric("Rating gap", kit.format_value(team["gap"], "f2"),
                     f"{weak['name']} is the weaker one" if team["gap"] >= 0.005 else "equally rated",
                     help="Between the two of them, on their ratings now.")
        form = dict(zip(rows["player_id"], rows["form_rating"]))
        fw, fs = form.get(weak["player_id"]), form.get(strong["player_id"])
        if kit.is_set(fw) and kit.is_set(fs):
            low = weak if fw >= fs else strong
            theme.metric("Gap on form", kit.format_value(abs(fw - fs), "f2"),
                         f"{low['name']} is the weaker one" if abs(fw - fs) >= 0.005 else "equal on form",
                         help="Between their form ratings.")
        else:
            theme.metric("Gap on form", "–", "needs 5 rated matches of both")
        theme.metric("Their record together", metrics.wl(together) if len(together) else "–",
                     f"last on {together['date'].max():%d-%m-%Y}" if len(together) else "never played together here")
        x = r["pair_offset"]
        theme.metric("As a pair vs their ratings", kit.format_value(x, "chg2"),
                     f"needs {metrics.FORM_MIN_MATCHES} rated matches together" if x is None else
                     "better together than their ratings" if x <= -0.005 else
                     "worse together than their ratings" if x >= 0.005 else "exactly at their ratings",
                     help="How far from their ratings they played in their matches together. Negative = stronger.")

    missing = [p["name"] for p in players if p["player_id"] is None]
    if missing:
        theme.note(f"Not in the database yet: {', '.join(missing)}. Import the group's matches to see more.")
    imported = set(c.seasons["player_id"]) if len(c.seasons) else set()
    partial = [p["name"] for p in players if p["player_id"] is not None and p["player_id"] not in imported]
    if partial:
        ui.label(f"Of {' and '.join(partial)} only the matches on other players' pages are known.").classes(
            "ph-muted text-sm")

    theme.heading("The two players")
    kit.table(rows[rows["player_id"].isin(tables)], REPORT_PLAYER_COLS)

    meetings = r["meetings"]
    theme.heading("Earlier meetings", "Matches of me or my partner against either of them, from our side.")
    if len(meetings):
        pair = meetings[meetings["both"]]
        parts = [(f"Against the two of them: {metrics.wl(pair)}", pair),
                 (f"Against one of them: {metrics.wl(meetings[~meetings['both']])}", meetings[~meetings["both"]])]
        for title, part in parts:
            if len(part):
                ui.label(title).classes("text-sm")
                kit.match_table(metrics.newest_first(part).assign(
                    player=[c.name(ids[0]) for ids in metrics.newest_first(part)["who_ids"]],
                    player_id=[ids[0] for ids in metrics.newest_first(part)["who_ids"]]),
                    ["date", "result", "sets", "player", "partner", "opponents"], height=360)
    else:
        ui.label("None in the database.").classes("ph-muted text-sm")

    common = r["common"]
    theme.heading("Common opponents", "Opponents both sides have faced, with any partner: wins-losses and the share "
                                      "of the games won.")
    if len(common):
        kit.table(common, ["opponent", "us", "them", "us_games", "them_games"], height=360,
                  labels={"us": "We", "them": "They", "us_games": "Our games %", "them_games": "Their games %"},
                  formats={"us": None, "them": None, "us_games": "pct0", "them_games": "pct0"})
    else:
        ui.label("None in the database.").classes("ph-muted text-sm")

    theme.heading("Their latest matches")
    lists = [("Together", together)] if len(together) else []
    lists += [(c.name(pid), t) for pid, t in tables.items()]
    for title, t in lists:
        with ui.expansion(f"{title} · {metrics.wl(t) if len(t) else 'no matches'}",
                          value=title == "Together").classes("w-full ph-card"):
            kit.match_table(metrics.newest_first(t).head(REPORT_LATEST), REPORT_MATCH_COLS)
