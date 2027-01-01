"""Glass & Glory (/game): sends the players to the game, and takes the list with what Jesse wrote about some of
them. The game opens this page ("Get my players" in its settings); Settings has a link to it as well."""
from __future__ import annotations

import json
import os
from datetime import date

from fastapi.responses import JSONResponse
from nicegui import app, run, ui

from padel import db, game
from padel import ui as kit
from padel.core import theme

# The only address the players are ever sent to.
GAME = "https://jessezwienenberg.github.io"
SCOPES = ("all", "mine")
PARCEL_PATH = "/game/players.json"
ANSWER_SECONDS = 15
SHOWN = 300     # lines of the list on the page


def game_origin() -> str:
    """GAME_ORIGIN is for trying it with a game that runs on this PC."""
    return os.environ.get("GAME_ORIGIN", "").strip().rstrip("/") or GAME


def send_script(scope: str, origin: str) -> str:
    """Fetches the parcel and posts it to the tab that opened this page, if that shows the game. Gives how many players
    arrived, or why none did ("no game": there is no such tab; "nobody"; "no answer"). The page fetches the parcel
    itself, because one of thousands of players takes ten seconds through NiceGUI's own connection."""
    return f"""return await (async () => {{
  const game = window.opener, origin = {json.dumps(origin)};
  if (!game) return 'no game';
  const answer = await fetch({json.dumps(f"{PARCEL_PATH}?scope={scope}")}, {{ cache: 'no-store' }});
  if (!answer.ok) throw new Error('status ' + answer.status);
  const parcel = await answer.json();
  if (!parcel.people.length) return 'nobody';
  return await new Promise(done => {{
    const end = result => {{ window.removeEventListener('message', hear); done(result); }};
    const hear = e => {{
      if (e.origin !== origin || e.source !== game || !e.data || e.data.glassGlory !== 'got') return;
      end(e.data.count);
      if (e.data.count) setTimeout(() => window.close(), 1500);
    }};
    window.addEventListener('message', hear);
    setTimeout(() => end('no answer'), {ANSWER_SECONDS * 1000});
    game.postMessage(parcel, origin);
  }});
}})().catch(() => 'failed')"""


def _make(scope: str) -> dict:
    """Everybody at once: seconds of work, so never in the page's own time."""
    c = kit.ctx()
    with db.session_scope() as s:
        said, secret = game.get_said(s), game.get_secret(s)
    return game.parcel(game.people(c.raw, c.players, c.tables(), said, secret, only=c.mine if scope == "mine" else None))


def _parcel(scope: str = "all") -> JSONResponse:
    """Behind the same Google sign-in as every page, and no other site can read it: it allows none to (CORS)."""
    return JSONResponse(_make(scope), headers={"Cache-Control": "no-store"})


def install() -> None:
    """main.py calls this: a route of its own next to the page."""
    app.add_api_route(PARCEL_PATH, _parcel, methods=["GET"], include_in_schema=False)


def render() -> None:
    with theme.page_shell("Glass & Glory"):
        c = kit.ctx()
        if c.raw.empty:
            kit.no_data(c)
            return
        _send()
        _said()


def _send() -> None:
    c = kit.ctx()
    there = {"all": len(c.players), "mine": int(c.players["player_id"].isin(c.mine).sum())}
    state = kit.load_prefs("game", {"scope": "all"})
    if state["scope"] not in SCOPES:
        state["scope"] = "all"

    def choose(e) -> None:
        state["scope"] = e.value
        kit.save_prefs("game", state)

    async def send() -> None:
        send_button.props(add="loading")
        try:
            got = await ui.run_javascript(send_script(state["scope"], game_origin()), timeout=ANSWER_SECONDS + 60)
        except TimeoutError:
            got = "no answer"
        send_button.props(remove="loading")
        if isinstance(got, int) and got:
            left = there[state["scope"]] - got
            say(f"{got:,} players are in the game now. Go back to it if this tab stays open."
                + (f" {left:,} stayed behind: they have no rating, and neither has anybody they played with."
                   if left > 0 else ""), "ok")
        elif got == "nobody":
            say("None of these players has a rating yet.", "warning")
        elif got == "no game":
            say("This page has lost the game. Open the game, go to Settings, Players, and tap Get my players. "
                "If that brings you here again: tap Download as a file, and then Open a file in the game.", "warning")
        else:
            say("The game did not answer. Tap Download as a file, and then Open a file in the settings of the game.",
                "warning")

    async def download() -> None:
        download_button.props(add="loading")
        try:
            made = await run.io_bound(_make, state["scope"])
            ui.download.content(json.dumps(made, ensure_ascii=False).encode(),
                                f"players-for-the-game-{date.today():%Y-%m-%d}.json", "application/json")
        except Exception as err:        # noqa: BLE001 - shown to the user
            ui.notify(f"That did not work: {err}", type="negative", multi_line=True)
        finally:
            download_button.props(remove="loading")

    def say(text: str, kind: str) -> None:
        result.clear()
        with result:
            theme.note(text, kind)

    with theme.card(cls="w-full"):
        theme.heading("Send your players to the game", "They go straight to the game in the tab that you came from, "
                                                        "and stay on this device. Do it again when ratings have changed.")
        ui.toggle({"all": f"Everyone in the database ({there['all']:,})", "mine": f"Only my players ({there['mine']:,})"},
                  value=state["scope"], on_change=choose).props("no-caps rounded unelevated").classes(
            "q-mt-sm").mark("game-scope")
        with ui.row().classes("items-center gap-3 q-mt-sm").style("flex-wrap:wrap"):
            send_button = ui.button("Send to Glass & Glory", icon="sports_esports", on_click=send).props(
                "unelevated rounded no-caps").mark("game-send")
            download_button = ui.button("Download as a file", icon="download", on_click=download).props(
                "outline rounded no-caps").mark("game-download")
        result = ui.column().classes("w-full q-mt-sm")
        ui.label("What goes along: name, rating, man or woman, who they play with most, and what you wrote below. "
                 "Who has no rating yet gets the average of the people they played with. "
                 "No member numbers and no matches. The file has full names in it: keep it to yourself.").classes(
            "ph-muted text-sm")


def _said() -> None:
    new: dict = {}      # an uploaded list that waits for Save: {"said", "lost", "problems"}

    def line(pid: int, words: dict) -> None:
        with ui.element("div").classes("w-full"):
            ui.link(kit.ctx().name(pid), kit.profile_url(pid)).classes("ph-link text-sm")
            ui.label(" · ".join(words[k] for k in ("looks", "traits", "side", "other") if words.get(k))).classes(
                "ph-muted text-sm")

    def lines(said: dict) -> None:
        for pid in sorted(said)[:SHOWN]:
            line(pid, said[pid])
        if len(said) > SHOWN:
            ui.label(f"and {len(said) - SHOWN} more").classes("ph-muted text-sm")

    async def uploaded(e) -> None:
        data = await e.file.read()
        uploader.reset()
        try:
            said, problems = await run.io_bound(game.read_list, data)
        except game.ListError as err:
            ui.notify(str(err), type="negative", multi_line=True)
            return
        here = {int(p) for p in kit.ctx().players["player_id"]}
        new.update(said={p: w for p, w in said.items() if p in here}, lost=[p for p in said if p not in here],
                   problems=problems)
        body.refresh()

    def save() -> None:
        with db.session_scope() as s:
            game.set_said(s, new["said"])
        ui.notify(f"Saved for {len(new['said'])} players. Send them to the game to see it there.", type="positive")
        new.clear()
        body.refresh()

    def cancel() -> None:
        new.clear()
        body.refresh()

    @ui.refreshable
    def body() -> None:
        with db.session_scope() as s:
            stored = game.get_said(s)
        if new:
            n = len(new["said"])
            ui.label(f"{n} player{'s' if n != 1 else ''} in this list. Check that the names fit what you wrote.").classes(
                "text-sm")
            if new["lost"]:
                theme.note("Not in the app, so left out: player " + ", ".join(map(str, new["lost"])) + ".", "warning")
            if new["problems"]:
                theme.note("\n".join(new["problems"][:20]), "warning")
            with ui.row().classes("items-center gap-3"):
                if n:
                    ui.button(f"Save, in place of the {len(stored)} there are" if stored else "Save", icon="check",
                              on_click=save).props("unelevated rounded no-caps").mark("said-save")
                ui.button("Cancel", on_click=cancel).props("flat rounded no-caps").mark("said-cancel")
            lines(new["said"])
        elif stored:
            with ui.expansion(f"{len(stored)} players described").classes("w-full").mark("said-stored"):
                lines(stored)
        else:
            ui.label("Nobody described yet.").classes("ph-muted text-sm")

    with theme.card(cls="w-full"):
        theme.heading("What you wrote about players", "An Excel file (.xlsx) with the columns Player (the number in the "
                      "address of their profile), Description, Traits, Side and Other. Everybody who is not in it gets "
                      "a balanced profile that fits their rating, and a plain look.")
        uploader = ui.upload(label="Your list (.xlsx)", auto_upload=True, on_upload=uploaded, max_file_size=5_000_000,
                             on_rejected=lambda: ui.notify("Choose an Excel file (.xlsx).", type="warning")).props(
            'accept=".xlsx" flat color=secondary').classes("q-mt-sm").mark("said-upload")
        body()
