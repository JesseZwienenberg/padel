"""Scouting: a group of players (a tournament category, a club) lined up against me."""
from __future__ import annotations

import pandas as pd
from nicegui import run, ui

from padel import browser, db, importer, metrics, parser
from padel import ui as kit
from padel.core import theme

PLAYER_COLS = ["player", "rating_now", "rating_date", "history", "matches", "win_pct", "last10_win_pct",
               "form_rating", "form_offset", "vs_me", "with_me"]
PAIR_COLS = ["pair", "together", "opp_avg", "expected", "win_chance", "gain_if_won", "gain_if_lost"]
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
                   "schedule is; when more teams register, do it again: the group is updated.")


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
        e.sender.reset()
        if not page.ok:
            ui.notify(" ".join(page.errors) or "No registered players on this page.", type="warning",
                      multi_line=True, timeout=10000)
            return
        with db.session_scope() as s:
            gid = importer.import_category(s, page)
        kit.refresh()
        read = [h for h in page.played.values() if h.matches]
        n = sum(len(h.matches) for h in read)
        note = parser.export_note(data) if page.played else None
        trouble = note.split(". ", 1)[1] if note and ". " in note else ""     # who could not be read, stopped
        ui.notify(f"{importer.category_group_name(page)}: {len(page.players)} players in {len(page.entries)} teams."
                  + (f" From MijnKNLTB: {n} padel match{'es' if n != 1 else ''} of {len(read)} of them, to find "
                     "them by." if page.played else "")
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
        roster = _roster(c, group, rows) if group["roster"] else None
        if not members:
            return
        _players(rows, members)
        _pairs(c, members, state, remember, roster)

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
        kit.save_prefs("collect", {**kit.load_prefs("collect", {"what": "update", "days": 4}), "what": f"group:{gid}"})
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


def _pairs(c: kit.Ctx, members: list[int], state: dict, remember, roster: pd.DataFrame | None = None) -> None:
    """Me and a partner against the pairs of the group: the registered teams when the group comes from
    a tournament page, else the pairs who have played together in the database."""
    if c.me_id is None:
        return
    me = c.me_id
    mine = c.table(me)
    labels = c.player_labels()
    latest = metrics.latest_ratings(c.raw).set_index("player_id")["rating"]
    genders = c.players.set_index("player_id")["gender"].to_dict()
    partners = {pid: label for pid, label in labels.items() if pid != me}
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
                      "one on the list, unless the database has a newer one. Expected score and win chance "
                      "are before the match; the last two columns are what a normal win or loss would do to "
                      "my rating.")
    else:
        theme.heading("Pairs against me",
                      "The pairs in this group who have played together in the database, against me and the "
                      "partner chosen here. Expected score and win chance are before the match; the last two "
                      "columns are what a normal win or loss would do to my rating.")
    g = lambda pid: genders.get(pid) if genders.get(pid) in ("M", "F") else None      # noqa: E731

    def outlook(partner: int, a: dict, b: dict) -> dict:
        """a, b: {"player_id" (or None), "rating"} of the two opponents."""
        o = metrics.pair_outlook([latest[me], latest[partner]], [a["rating"], b["rating"]],
                                 ([g(me), g(partner)], [g(a["player_id"]), g(b["player_id"])]), c.c, c.win_k)
        both = a["player_id"] is not None and b["player_id"] is not None
        return {**o, "whatif": f"/whatif?a={me},{partner}&b={a['player_id']},{b['player_id']}" if both else None}

    @ui.refreshable
    def table() -> None:
        partner = picked["partner"]
        if partner is None or me not in latest.index or partner not in latest.index:
            theme.note("Nothing to show yet: my partner has no rating in the database.")
            return
        together = metrics.group_pairs(c.raw, [m for m in members if m not in (me, partner)])
        out, cols, labels_ = [], PAIR_COLS, {}
        if teams is not None:
            cols = ["team", "seed"] + PAIR_COLS if roster["seed"].notna().any() else ["team"] + PAIR_COLS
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
                out.append({"team": t["team"], "seed": t["seed"], "pair": f"{ps[0]['name']} / {ps[1]['name']}",
                            "together": n_together.get(tuple(ids), 0) if ids else None,
                            **outlook(partner, ps[0], ps[1])})
            if skipped:
                ui.label(f"{skipped} team(s) without a rating on the list are left out.").classes("ph-muted text-sm")
        else:
            for r in together.itertuples():
                if r.p1_id not in latest.index or r.p2_id not in latest.index:
                    continue
                out.append({"pair": f"{r.p1} / {r.p2}", "together": r.matches, **outlook(
                    partner, {"player_id": r.p1_id, "rating": latest[r.p1_id]},
                    {"player_id": r.p2_id, "rating": latest[r.p2_id]})})
        if not out:
            theme.note("No pairs to show yet: nobody in this group has played together in the database.")
            return
        df = pd.DataFrame(out).sort_values("opp_avg")
        t = kit.table(df, cols + ["whatif"], height=620,
                      labels={"team": "Team", "seed": "Seed", "pair": "Pair", "together": "Matches together",
                              "opp_avg": "Their avg", "whatif": ""},
                      formats={"team": "int", "seed": "int", "together": "int", "opp_avg": "f4", "whatif": None})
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
