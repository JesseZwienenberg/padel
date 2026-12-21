"""Import: upload saved MijnKNLTB pages, preview, validate, confirm."""
from __future__ import annotations

import contextlib
import re

import pandas as pd
from nicegui import run, ui

from padel import browser, db, importer, metrics, parser
from padel import ui as kit
from padel.core import theme

KIND = {"ok": "ok", "info": "info", "warning": "warning", "error": "error"}
INTRO = ("Bring in a player's **Wedstrijdgeschiedenis** (match history) from profiel.knltb.nl. Easiest, on a phone or a "
         "PC: the bookmark below collects every season and page and sends them here. Or save the pages yourself "
         "on a PC: choose **Padel** and the season, wait for the matches, save with Ctrl+S → 'Webpage, "
         "Complete', do the same for every page (the list shows 10 matches a page) and upload them together. "
         "Pages saved from the old Rating tab still work.")
OWN_HISTORY_URL = "https://profiel.knltb.nl/wedstrijdgeschiedenis?sport=Padel"
SAVE_ALL_HELP = """**Once: make the bookmark.** Tap **Copy bookmark** below, then:

- *Phone (Chrome on Android):* on any page tap ⋮ → ☆, then ⋮ → ☆ again to edit it. Name it **psave**, replace
  the URL by what you copied and go back.
- *PC (Chrome):* right-click the bookmarks bar (Ctrl+Shift+B shows it) → *Add page…*, name it **psave** and paste
  into the URL field. If Chrome syncs your bookmarks, your phone has it too.

**For every player:**

1. Open a match history on profiel.knltb.nl, Padel tab. Your own: on the Dashboard tap **Alle wedstrijden**
   (below your latest matches; the Dashboard itself shows only those). Another player's: the links in the table
   below.
2. Start the bookmark. *Phone:* tap the address bar, type **psave** and tap the suggestion with the star (from
   the bookmarks menu it does nothing). *PC:* click it.
3. It goes through every season and page the way you would, a few seconds per page, and shows how far it is in
   the corner. Keep that page open on your screen.
4. Tap **Send to padel app**. This page opens with the matches: check them and tap **Import**.

It only reads what the page shows, and sends it to this app only, when you tap the button. The app itself never
contacts the KNLTB site. If sending does not work, **Download file** gives you one file to upload here.
**Copy script** is the same thing for the browser console (F12 → Console)."""
WAITING = ("Waiting for the matches from the KNLTB tab… If nothing shows up here, go back to that tab and tap "
           "Send to padel app again, or download the file there and upload it below.")


def render() -> None:
    files: list[dict] = []      # {"name", "page", "season", "owner"}: parsed uploads waiting for confirmation
    messages: list[str] = []
    from_site = kit.query("from") == "knltb"    # opened by the bookmark's "Send to padel app"

    with theme.page_shell("Import", active="import"):
        top = ui.column().classes("w-full gap-4") if from_site else contextlib.nullcontext()
        ui.markdown(INTRO).classes("ph-muted text-sm")

        async def uploaded(e) -> None:
            data = await e.file.read()
            if parser.is_category_page(data):
                ui.notify(f"{e.file.name} is a tournament category page: upload it on the Scouting page to "
                          "make a group of it.", type="warning", multi_line=True, timeout=10000)
                return
            pages = await run.io_bound(parser.parse_file, data)
            messages.clear()        # the result of the previous import does not belong to this upload
            for page in pages:      # a file from the browser script holds every season of a player
                if len(pages) > 1 and page.ok and not page.matches:
                    continue        # a season without matches: nothing to import
                several = len(pages) > 1 and page.season is not None
                add_file(files, f"{e.file.name} · {page.season.label}" if several else e.file.name, page)
            previews.refresh()

        uploader = ui.upload(label="Saved rating pages (.html, .mht)", multiple=True, auto_upload=True,
                             on_upload=uploaded, on_rejected=kit.upload_refused, max_file_size=50_000_000).props(
            f'accept="{kit.SAVED_PAGES}" flat color=secondary').mark("uploader")
        _save_all_help()

        busy = {"on": False}    # an import is running: the button keeps its spinner, a second tap does nothing

        def import_all(ready: list[tuple[dict, str]]) -> list:
            results = []
            for f, season in ready:
                with db.session_scope() as s:
                    results.append((f["name"], importer.import_page(
                        s, f["page"], filename=f["name"], season=season,
                        update_scores=bool(f.get("update_scores")))))
            kit.refresh()
            kit.ctx()       # reload the data here too, so the page stays responsive meanwhile
            return results

        async def do_import(button: ui.button, status: ui.label, ready: list[tuple[dict, str]]) -> None:
            if busy["on"]:
                return
            busy["on"] = True
            button.props(add="loading")
            status.set_visibility(True)
            try:
                results, error = await run.io_bound(import_all, ready), None
            except Exception as err:        # noqa: BLE001 - shown to the user, the files stay to try again
                results, error = [], err
            busy["on"] = False
            button.props(remove="loading")
            status.set_visibility(False)
            if error is not None:
                kit.refresh()               # a season before the failing one may have been stored
                ui.notify(f"Import failed: {error}", type="negative", multi_line=True)
                previews.refresh()
                overview.refresh()
                return
            messages.clear()
            for name, res in results:
                messages.append(f"{name}: {res.n_new} new matches, {res.n_existing} already present, "
                                f"{res.n_players_new} new players."
                                + (f" {res.n_updated} corrected score(s) updated." if res.n_updated else "")
                                + (f" {res.n_filled} match(es) stored without a result got their score."
                                   if res.n_filled else ""))
            new = sum(res.n_new for _, res in results)
            ui.notify(f"Import done: {new} new match{'es' if new != 1 else ''}", type="positive")
            files.clear()
            uploader.reset()
            if from_site:       # a reload from here on no longer asks the KNLTB tab for the same matches
                ui.navigate.history.replace("/import")
                ui.run_javascript("window.scrollTo(0, 0)")      # the result is at the top, above what you tapped
            previews.refresh()
            overview.refresh()

        @ui.refreshable
        def previews() -> None:
            c = kit.ctx()
            for msg in messages:
                theme.note(msg, "ok")
            if from_site and not files and not messages:
                theme.note(WAITING)
            known_seasons = sorted(set(c.raw["season"]) if len(c.raw) else set(),
                                   key=lambda s: parser.season_start_year(s) or 0, reverse=True)
            ready = []
            for f in files:
                with theme.card(pad=10, cls="w-full"):
                    season = _preview(f, c, known_seasons, previews.refresh)
                if season:
                    ready.append((f, season))
            if ready:
                n = len(ready)
                seasons = f"{n} season{'s' if n != 1 else ''}"
                with ui.row().classes("items-center gap-3"):   # while it runs: a spinner and a line saying so
                    button = ui.button(f"Import {seasons}", icon="download_done").props(
                        "unelevated rounded" + (" loading" if busy["on"] else "")).mark("import-button")
                    status = ui.label(f"Importing {seasons}… this takes a few seconds").classes(
                        "ph-muted text-sm").mark("import-status")
                    status.set_visibility(busy["on"])
                button.on_click(lambda: do_import(button, status, ready))

        @ui.refreshable
        def overview() -> None:
            _doubles(overview.refresh)
            _overview(kit.ctx())

        with top:               # matches sent by the bookmark go first: on a phone that is all you came for
            previews()
        ui.separator().style("opacity:.15")
        overview()
        if from_site:
            ui.run_javascript(browser.receiver(uploader.id))


async def _copy(make, message: str) -> None:
    """Copy the browser script, made for the address this app is open at (behind Google's sign-in only the
    browser knows it): that is where "Send to padel app" goes."""
    address = await ui.run_javascript("window.location.origin", timeout=10)
    if re.match(r"https?://(localhost|127\.|\[::1\])", address):
        message += " It sends to the app on this PC: for your phone, copy it from the online app."
    ui.clipboard.write(make(address))
    ui.notify(message, type="positive", multi_line=True)


def _save_all_help() -> None:
    """The browser script that collects every season and page of a match history, to copy."""
    with ui.expansion("Every season and page in one go, on phone or PC", icon="bookmark").classes(
            "w-full ph-card").mark("save-all"):
        ui.markdown(SAVE_ALL_HELP).classes("text-sm")
        with ui.row().classes("items-center gap-3"):
            ui.button("Copy bookmark", icon="content_copy", on_click=lambda: _copy(
                browser.loader, "Bookmark copied: paste it as the URL of a new bookmark.")).props(
                "unelevated rounded").mark("copy-bookmarklet")
            ui.button("Copy script", icon="code", on_click=lambda: _copy(
                browser.script, "Script copied: paste it in the console (F12) on the match history page.")).props(
                "flat rounded").mark("copy-script")
            ui.link("Your match history ↗", OWN_HISTORY_URL, new_tab=True).classes("ph-link text-sm")


def add_file(files: list[dict], name: str, page: parser.ParsedPage) -> None:
    """Add an uploaded file to the list waiting for confirmation. A file uploaded again replaces the
    earlier copy. Pages of one player's match history in one season (saved page by page) become one
    entry: `parser.merge_history_pages` puts them together."""
    for f in files:
        if name in f["names"]:
            i = f["names"].index(name)
            del f["names"][i], f["parts"][i]
    files[:] = [f for f in files if f["names"]]
    key = parser.history_key(page)
    entry = next((f for f in files if key and parser.history_key(f["parts"][0]) == key), None)
    if entry is None:
        entry = {"names": [], "parts": [], "season": None, "owner": None, "short_ok": False}
        files.append(entry)
    entry["names"].append(name)
    entry["parts"].append(page)
    for f in files:
        f["name"] = " + ".join(f["names"])
        f["page"] = parser.merge_history_pages(f["parts"]) if len(f["parts"]) > 1 else f["parts"][0]


def _preview(f: dict, c: kit.Ctx, known_seasons: list[str], redraw) -> str | None:
    """Preview and validation of one uploaded file, as one line that opens to the full report.
    Returns the season when the file can be imported."""
    page = f["page"]
    if page.errors:
        ui.label(f["name"]).classes("ph-h2")
        for e in page.errors:
            theme.note(e, "error")
        return None
    season = page.season.label if page.season else None
    owner_member = page.member_no
    fragment = page.kind == "fragment"
    if fragment:
        f["season"] = f["season"] or (known_seasons[0] if known_seasons else "2025 - 2026")
        season = parser.normalize_season(f["season"]) if f["season"] else None
        if f["owner"]:
            owner_member = f["owner"]
            page.member_no = owner_member

    with db.session_scope() as s:
        # (a match history page's players are matched to the stored ones here, before the checks)
        n_new, n_known = importer.count_new(s, page)
        # a stored match with the same date and players but another score: corrected on the site?
        conflicts = [{"date": x["match"].date, "team 1": " / ".join(p.name for p in x["match"].team1),
                      "team 2": " / ".join(p.name for p in x["match"].team2),
                      "stored score": x["stored"].score_text or "walkover",
                      "score on this page": x["match"].score_text or "walkover"}
                     for x in importer.score_conflicts(s, page)]
    report = importer.validate(page, season, c.formula_from, c.c)
    status = importer.report_status(report)
    walkovers = sum(1 for m in page.matches if m.walkover)
    header_n = page.season.n_matches if page.season else None
    short = header_n is not None and len(page.matches) + len(page.skipped) + len(page.pending) < header_n
    ready = bool(season and (owner_member or page.kind == "page")) and (not short or f.get("short_ok"))
    needs_input = fragment or short or bool(conflicts)

    # one line per file: who, which season, how many matches, how many of them are new, and whether
    # every check passed. It opens by itself when something needs a look.
    icon, colour = {"ok": ("check_circle", theme.WIN), "warning": ("warning", "#fbbf24"),
                    "error": ("error", theme.LOSS)}[status]
    line = (f"{page.owner_name or owner_member or 'Unknown player'} · {season or 'season?'} · "
            f"{len(page.matches)} matches" + (f" ({walkovers} walkovers)" if walkovers else "")
            + (f" + {len(page.pending)} without a result yet" if page.pending else "")
            + f" · {n_new} new, {n_known} already in the database")
    verdict = "all checks ok" if status == "ok" else "check the warnings"
    with ui.expansion(value=status != "ok" or needs_input).classes("w-full").props("dense") as exp:
        with exp.add_slot("header"):
            with ui.row().classes("items-center gap-3 w-full no-wrap").style("padding:4px 0"):
                ui.icon(icon).classes("text-xl").style(f"color:{colour}")
                with ui.column().classes("gap-0").style("min-width:0"):
                    ui.label(line).classes("text-sm").style("font-weight:600").mark("file-summary")
                    ui.label(f"{f['name']} · {verdict}").classes("text-xs ph-muted")
        if fragment:
            theme.note("This is a bare match list without the page header, so the season is not in the file.")

            def set_field(key):
                def handler(e) -> None:
                    f[key] = (e.sender.value or "").strip() or None
                    redraw()
                return handler

            with ui.row().classes("gap-3 w-full"):
                ui.input("Season", value=f["season"]).props("outlined dense").on("change", set_field("season")).tooltip(
                    "Written like on MijnKNLTB, e.g. 2025 - 2026")
                if not page.member_no or f["owner"]:
                    ui.input("Member number of the page owner", value=f["owner"] or "").props(
                        "outlined dense").on("change", set_field("owner"))

        if conflicts:
            n = len(conflicts)
            theme.note(f"{n} match{'es' if n != 1 else ''} on this page {'have' if n != 1 else 'has'} the same "
                       "date and players as a stored match, but another score, and the stored score is no "
                       "longer on the page. The score was probably corrected on MijnKNLTB. Tick the box to "
                       "update the stored match (its side, note and exclusion are kept); otherwise the "
                       "match is added next to the old one and both count.", "warning")
            kit.table(pd.DataFrame(conflicts), formats={"date": "date"})

            def set_update(e) -> None:
                f["update_scores"] = bool(e.value)

            ui.checkbox(f"Update the stored score of {'these matches' if n != 1 else 'this match'}",
                        value=bool(f.get("update_scores")), on_change=set_update).mark("update-scores")
        for chk in report["checks"]:
            with ui.column().classes("w-full gap-1"):
                theme.note(f"{chk['name']} · {chk['detail']}", KIND[chk["status"]])
                if chk["items"]:
                    with ui.expansion(f"Details ({len(chk['items'])})").classes("w-full"):
                        items = chk["items"]
                        # reported / predicted (formula check) are the owner's change of the rating number
                        kit.table(pd.DataFrame(items if isinstance(items[0], dict) else {"item": items}), height=320,
                                  formats={"reported": "chg4", "predicted": "chg4", "date": "date"})

        with ui.expansion(f"Preview of the {len(page.matches)} parsed matches").classes("w-full"):
            def team(players) -> str:
                return " / ".join(f"{p.name} ({p.rating:.4f})" if p.rating is not None else p.name for p in players)

            prev = pd.DataFrame([{
                "date": m.date, "event": m.event_name, "round": m.round, "team 1": team(m.team1),
                "team 2": team(m.team2), "score": m.score_text or m.message or "walkover",
                "winner": f"team {m.winner}", "owner": m.owner_result, "change": m.reported_change,
            } for m in page.matches])
            kit.table(prev, height=420, formats={"date": "date", "change": "chg4"})

    if short:
        # fewer matches than the header says: probably a page that was cut off or saved too early
        def confirm_short(e) -> None:
            f["short_ok"] = bool(e.value)
            redraw()

        ui.checkbox(f"Import anyway: this file has {len(page.matches)} of the {header_n} matches",
                    value=f.get("short_ok", False), on_change=confirm_short).mark("short-ok")
    if ready:
        return season
    if not short:
        theme.note("Fill in the fields above to import this file.", "warning")
    return None


_FRESH_FORMATS = {"imported_at": "date", "last_match": "date", "newest_match": "date", "end_rating": "f4",
                  "n_matches": "int", "level": "int", "next_level": "int", "newer_elsewhere": "int",
                  "page_url": None}
_FRESH_LABELS = {"player": "Player", "imported_at": "Imported on", "last_match": "Last match on page",
                 "newest_match": "Newest match elsewhere", "newer_elsewhere": "Newer elsewhere",
                 "end_rating": "End rating", "n_matches": "Matches (header)", "level": "Level",
                 "next_level": "Next year's level", "page_url": "KNLTB"}


def _page_links(t):
    """A plain link to the player's match history: you open it yourself, the app never contacts the site.
    The raw address (`props.row`), not `props.value`: that is the formatted cell, "–" when there is none."""
    t.add_slot("body-cell-page_url", """
        <q-td :props="props"><a v-if="props.row.page_url" class="ph-link" :href="props.row.page_url"
          target="_blank" rel="noopener noreferrer">match history ↗</a></q-td>""")
    return t


def _doubles(redraw) -> None:
    """Players stored twice by earlier imports (`importer.find_doubles`), to merge after a look."""
    with db.session_scope() as s:
        pairs = importer.find_doubles(s)
    if not pairs:
        return
    n = len(pairs)
    theme.heading("Players stored twice",
                  "Made by imports before 21 December 2026, which did not always recognise a player: players "
                  "sent by the bookmark came without their KNLTB profile, and your own page made a second you.")
    theme.note(f"{n} player{'s are' if n != 1 else ' is'} stored twice: once with a member number or KNLTB "
               "profile, and once by name only. Merging moves everything of the copy (matches, seasons, imported "
               "pages, notes) to the first one, and a match stored under both becomes one. Untick a name that "
               "is really two different people.", "warning")
    chosen = {p["drop"]: True for p in pairs}
    with ui.column().classes("w-full gap-2"):
        for p in pairs:
            m = p["drop_matches"]
            parts = [f"{m} match{'es' if m != 1 else ''} under the copy"]
            if p["copies"]:
                parts.append(f"{p['copies']} of them stored twice")
            if p["pages"]:
                parts.append(f"{p['pages']} imported page{'s' if p['pages'] != 1 else ''} filed under it")
            ui.checkbox(f"{p['name']} · {', '.join(parts)} · kept: the one with the {p['kept_by']} "
                        f"({p['keep_matches']} matches)", value=True,
                        on_change=lambda e, d=p["drop"]: chosen.__setitem__(d, bool(e.value))).classes("text-sm")

    async def merge() -> None:
        todo = [(p["keep"], p["drop"]) for p in pairs if chosen[p["drop"]]]
        if not todo:
            ui.notify("Nothing ticked.")
            return

        def merge_all() -> dict:
            totals = {"matches": 0, "folded": 0}
            with db.session_scope() as s:
                for keep, drop in todo:
                    for k, v in importer.merge_players(s, keep, drop).items():
                        totals[k] += v
            return totals
        try:
            totals = await run.io_bound(merge_all)
        except ValueError as err:
            ui.notify(f"Nothing merged: {err}", type="negative", multi_line=True)
            return
        kit.refresh()
        f = totals["folded"]
        ui.notify(f"Merged {len(todo)} player{'s' if len(todo) != 1 else ''}"
                  + (f"; {f} match{'es' if f != 1 else ''} stored twice {'are' if f != 1 else 'is'} now one." if f else "."),
                  type="positive", multi_line=True)
        redraw()

    ui.button("Merge the ticked players", icon="call_merge", on_click=merge).props(
        "unelevated rounded").mark("merge-doubles")


def _overview(c: kit.Ctx) -> None:
    theme.heading("Imported players and seasons",
                  "Oldest import first. 'Newer elsewhere' counts matches of that player that arrived through "
                  "other players' pages after their own page was saved: their page is out of date.")
    if c.seasons.empty:
        ui.label("Nothing imported yet.").classes("ph-muted text-sm")
        return
    fresh = metrics.import_freshness(c.seasons, c.imports, c.raw, c.orders, c.players, c.me_id)
    stale = metrics.stale_pages(fresh)
    if len(stale):
        n = len(stale)
        theme.note(f"{n} page{'s are' if n != 1 else ' is'} out of date: newer matches of "
                   f"{'these players' if n != 1 else 'this player'} are already in the database through "
                   "someone else's page. Save and import their page again to complete their history.", "warning")
        _page_links(kit.table(stale, ["player", "last_match", "newest_match", "newer_elsewhere", "page_url"],
                              formats=_FRESH_FORMATS, labels=_FRESH_LABELS)).mark("stale-pages")
    _page_links(kit.table(fresh, ["player", "season", "imported_at", "last_match", "newer_elsewhere", "n_matches",
                                  "end_rating", "level", "next_level", "page_url"], height=420,
                          formats=_FRESH_FORMATS, labels=_FRESH_LABELS))
    ui.label(f"{len(c.raw)} matches and {len(c.players)} players in the database.").classes(
        "ph-muted text-sm").mark("db-counts")
    with ui.expansion("Import history").classes("w-full ph-card"):
        h = c.imports.copy()
        h["owner"] = h["owner_player_id"].map(c.name)
        kit.table(h[["imported_at", "filename", "owner", "season", "n_matches", "n_new"]], height=420,
                  formats={"n_matches": "int", "n_new": "int"},
                  labels={"imported_at": "Imported at", "n_matches": "Matches", "n_new": "New"})
