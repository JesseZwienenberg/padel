"""Visual identity + layout for the padel app.

Same family as the hub (dark, purple, glassy) and nutrition (Fraunces / Inter /
IBM Plex Mono, round ``ph-`` cards), tuned for a data-heavy app: quiet glass
cards on a deep violet backdrop, a lime "padel ball" accent, and tables that
scroll sideways inside their card on a phone with the first column pinned.

Every page also has a button back to the hub (``hub_button``); see ``go_to_hub``
for where it goes.
"""
from __future__ import annotations

import os
from contextlib import contextmanager

from nicegui import ui

# --- palette -----------------------------------------------------------------
BG = "#0a0714"
INK = "#ece9f5"
MUTED = "#a39dc0"
LINE = "rgba(255,255,255,.10)"
SURFACE = "rgba(255,255,255,.055)"
PRIMARY = "#8b5cf6"
PRIMARY_DEEP = "#6d3fe0"
ACCENT = "#c8f04a"          # padel-ball lime; also the hub tile accent
# status colours for win / loss, a fixed categorical order for players, one sequential hue
WIN, LOSS, NEUTRAL = "#4ade80", "#fb7185", "#8f89a8"
SERIES = ["#a78bfa", "#c8f04a", "#38bdf8", "#fbbf24", "#f472b6", "#34d399"]
SEQUENTIAL = ["#3b2a66", "#5b3fa6", "#7c5ce0", "#a78bfa", "#d6c8ff"]

_FONTS = (
    "https://fonts.googleapis.com/css2?"
    "family=Fraunces:opsz,wght@9..144,500;9..144,600;9..144,700&"
    "family=Inter:wght@400;500;600;700&"
    "family=IBM+Plex+Mono:wght@500;600&display=swap"
)

_CSS = f"""
:root {{
  --ph-ink:{INK}; --ph-muted:{MUTED}; --ph-line:{LINE}; --ph-surface:{SURFACE};
  --ph-primary:{PRIMARY}; --ph-accent:{ACCENT}; --ph-win:{WIN}; --ph-loss:{LOSS};
}}
html, body {{ background:{BG}; color:var(--ph-ink);
  font-family:'Inter',system-ui,sans-serif; }}
.nicegui-content {{ padding:0 !important; gap:0 !important; max-width:none !important; }}
.q-page, .q-page-container, .q-layout {{ background:transparent !important; }}
.ph-display {{ font-family:'Fraunces',Georgia,serif; letter-spacing:-.02em; }}
.ph-num {{ font-family:'IBM Plex Mono',monospace; font-variant-numeric:tabular-nums; }}
.ph-muted {{ color:var(--ph-muted); }}
.ph-win {{ color:var(--ph-win); }} .ph-loss {{ color:var(--ph-loss); }}

/* the hub's backdrop, calmer: fixed glows behind everything */
.ph-page {{ min-height:100vh; width:100%; position:relative; }}
.ph-page::before {{ content:''; position:fixed; inset:0; z-index:0; pointer-events:none;
  background:
    radial-gradient(1100px 700px at 12% -12%, #2a1250 0%, transparent 60%),
    radial-gradient(900px 620px at 104% 4%, #141a44 0%, transparent 55%),
    radial-gradient(800px 700px at 70% 118%, #251038 0%, transparent 55%),
    linear-gradient(180deg, #0b0816 0%, {BG} 100%); }}
.ph-page > * {{ position:relative; z-index:1; }}
.ph-top {{ display:flex; align-items:center; justify-content:space-between; gap:12px;
  padding:20px 34px 6px; }}
.ph-content {{ padding:10px 34px 60px; max-width:min(1500px,96vw); margin:0 auto; }}
.ph-ball {{ width:14px; height:14px; border-radius:50%; background:{ACCENT};
  box-shadow:0 0 18px rgba(200,240,74,.55); }}

/* cards */
.ph-card {{ background:var(--ph-surface); border:1px solid var(--ph-line);
  border-radius:22px; box-shadow:0 14px 40px rgba(0,0,0,.28), inset 0 1px 0 rgba(255,255,255,.07);
  backdrop-filter:blur(10px); }}
.ph-grid {{ display:grid; gap:14px; width:100%;
  grid-template-columns:repeat(auto-fit, minmax(min(var(--ph-min, 210px), 100%), 1fr)); }}
.ph-metric-label {{ color:var(--ph-muted); font-size:12.5px; letter-spacing:.04em;
  text-transform:uppercase; }}
.ph-metric-value {{ font-size:28px; line-height:1.15; font-weight:600; overflow-wrap:anywhere; }}
.ph-metric-sub {{ color:var(--ph-muted); font-size:12.5px; }}
/* rating deltas: green = better (a lower rating), red = worse; beats the muted sub-line colour */
.ph-metric-sub.ph-win, .ph-metric-value.ph-win, .ph-table td.ph-win {{ color:var(--ph-win); }}
.ph-metric-sub.ph-loss, .ph-metric-value.ph-loss, .ph-table td.ph-loss {{ color:var(--ph-loss); }}
.ph-h2 {{ font-family:'Fraunces',Georgia,serif; font-size:22px; margin-top:8px; }}

/* navigation: round icons on wide screens, a menu sheet on a phone */
.ph-navdot {{ width:40px; height:40px; border-radius:50%; }}
.ph-navpill {{ height:40px; border-radius:20px; padding:0 14px 0 10px; font-size:13.5px; font-weight:500; }}
.ph-navpill .q-icon {{ font-size:20px; margin-right:6px; }}
.ph-nav-sep {{ width:1px; height:22px; background:var(--ph-line); margin:0 4px; }}
.ph-nav-wide {{ display:flex; }} .ph-nav-narrow {{ display:none; }}
.ph-menu-item {{ border-radius:14px; padding:13px 12px; cursor:pointer; }}
.ph-menu-item:hover {{ background:rgba(255,255,255,.07); }}

/* controls */
.q-btn {{ text-transform:none; }}
/* a toggle of single letters (M / F): each big enough to tap without hitting the other */
.ph-tap .q-btn {{ min-width:48px; min-height:40px; }}
.q-field--outlined .q-field__control {{ border-radius:14px; }}
.q-dialog .q-card, .q-menu {{ background:#171226 !important; color:var(--ph-ink);
  border:1px solid var(--ph-line); border-radius:18px; }}
.q-tab-panels, .q-expansion-item, .q-tab-panel {{ background:transparent !important; }}
.q-tab-panel {{ padding:14px 0 0 !important; }}
.q-uploader {{ background:transparent; border:1px dashed rgba(255,255,255,.25);
  border-radius:18px; box-shadow:none; width:100%; max-height:none; }}
.q-uploader__header {{ background:transparent; }}

/* tables: transparent, compact numbers, sideways scroll inside the card,
   header and first column pinned so rows stay readable on a phone.
   A cell is never wider than max-width (longer text is cut with an ellipsis), so
   one very long name can't take the room of the other columns. */
.ph-table.q-table__card {{ background:transparent; box-shadow:none; color:var(--ph-ink);
  width:100%; }}
.ph-table .q-table__middle {{ border:1px solid var(--ph-line); border-radius:16px; }}
.ph-table th {{ position:sticky; top:0; z-index:2; background:#191330 !important;
  color:var(--ph-muted); font-size:12px; font-weight:600; white-space:nowrap; }}
.ph-table td {{ font-size:13.5px; border-color:rgba(255,255,255,.06) !important;
  white-space:nowrap; max-width:240px; overflow:hidden; text-overflow:ellipsis; }}
.ph-table td:first-child, .ph-table th:first-child {{ position:sticky; left:0; z-index:1;
  background:#130e24 !important; }}
.ph-table th:first-child {{ z-index:3; background:#191330 !important; }}
.ph-table td.text-right {{ font-family:'IBM Plex Mono',monospace; font-size:13px; }}
/* only with a mouse: on a phone a touch that starts a scroll would light the row up and repaint it
   mid-scroll, and the pinned first column could come out without its background */
@media (hover:hover) {{ .ph-table tbody tr:hover td {{ background:#1d1636 !important; }} }}
.ph-table .q-table__bottom {{ border:0; color:var(--ph-muted); }}

/* ranked table (leaderboard): own header click, the rank as small muted type before the name, the selected
   row highlighted, and a copy of it stuck right under the header when it is far down */
.ph-ranked th {{ height:34px; }}
.ph-ranked th.ph-sortable {{ cursor:pointer; user-select:none; }}
.ph-ranked th.ph-sortable:hover {{ color:var(--ph-ink); }}
.ph-rank {{ display:inline-block; min-width:26px; margin-right:8px; text-align:right; font-size:11px;
  color:var(--ph-muted); opacity:.75; font-family:'IBM Plex Mono',monospace; }}
.ph-ranked tr.ph-sel td {{ background:rgba(200,240,74,.10) !important; }}
.ph-ranked tr.ph-sel td:first-child {{ background:#252a24 !important; box-shadow:inset 3px 0 0 {ACCENT}; }}
.ph-ranked tr.ph-sel .ph-rank {{ color:{ACCENT}; opacity:1; }}
.ph-ranked tr.ph-pin td {{ position:sticky; top:34px; z-index:2; background:#2a3022 !important;
  border-bottom:1px solid rgba(200,240,74,.35) !important; }}
.ph-ranked tr.ph-pin td:first-child {{ z-index:3; left:0; }}
.ph-pin-icon {{ color:{ACCENT}; vertical-align:-2px; }}
/* the stars in a ranked table: hidden until "Star players" is on (.ph-starring on the table), then small and
   faint; the button keeps a finger-sized tap area around the small icon (the negative margins keep the row
   as high as it was) */
.ph-star {{ display:none !important; }}
.ph-starring .ph-star {{ display:inline-flex !important; color:{MUTED}; opacity:.5; font-size:8px !important;
  min-width:32px; min-height:32px; margin:-12px -10px -12px -6px; }}
.ph-starring .ph-star.ph-star-on {{ color:{ACCENT}; opacity:.9; }}
/* a small note after the name (e.g. "partial"), and a greyed cell (e.g. an old rating) */
.ph-rownote {{ margin-left:8px; padding:1px 6px; border-radius:8px; font-size:10.5px; letter-spacing:.03em;
  color:var(--ph-muted); border:1px solid var(--ph-line); white-space:nowrap; text-indent:0;
  display:inline-block; vertical-align:1px; }}
.ph-table td.ph-dim {{ color:var(--ph-muted); opacity:.6; font-style:italic; }}
/* a table as a list on a phone (kit._phone_list): a block of two or three lines per row, with a sort picker
   above it and a list that starts short (ph-cap-15 / ph-cap-50, taken off by "Show all") */
.ph-phone-only {{ display:none; }}
.ph-table.q-table--grid {{ max-height:none !important; }}
.ph-table.q-table--grid > .q-table__middle {{ display:none; }}
.ph-table .q-table__grid-content {{ border:1px solid var(--ph-line); border-radius:16px; overflow:hidden; }}
.ph-cap-15 .q-table__grid-content > :nth-child(n+16),
.ph-cap-50 .q-table__grid-content > :nth-child(n+51) {{ display:none; }}
.ph-sortbar {{ align-items:center; gap:6px; width:100%; }}
.ph-matchrow {{ width:100%; padding:9px 12px; border-bottom:1px solid rgba(255,255,255,.06); font-size:13.5px; }}
.ph-stat-title {{ font-weight:500; overflow-wrap:anywhere; }}
.ph-matchrow:last-child {{ border-bottom:0; }}
.ph-matchrow-top {{ display:flex; justify-content:space-between; align-items:baseline; gap:10px; }}
.ph-matchrow-top > div:first-child {{ display:flex; gap:9px; align-items:baseline; min-width:0; }}
.ph-matchrow-names {{ display:flex; flex-wrap:wrap; gap:0 5px; margin-top:3px; font-size:13px; line-height:1.5; }}
.ph-matchrow-extra {{ margin-top:3px; font-size:11.5px; color:var(--ph-muted); line-height:1.45; }}
.ph-matchrow-extra > span:not(:last-child)::after {{ content:' ·'; }}
.ph-matchrow-extra > span {{ margin-right:4px; }}
.ph-tappable {{ cursor:pointer; }}
@media (hover:hover) {{ .ph-tappable:hover {{ background:rgba(255,255,255,.04); }} }}
/* match detail: the four players' ratings and the steps of the formula, as lines with a value at the end */
.ph-dialog {{ width:min(680px, 94vw); max-width:none !important; padding:18px 20px 22px; }}
.ph-ratings {{ display:grid; grid-template-columns:minmax(0,1fr) auto auto auto; gap:7px 16px; width:100%;
  align-items:baseline; font-size:14px; }}
.ph-ratings > .ph-head {{ font-size:11.5px; color:var(--ph-muted); text-align:right; }}
.ph-ratings > .ph-num {{ text-align:right; font-size:13px; }}
.ph-ratings > .ph-rule {{ grid-column:1 / -1; height:1px; background:var(--ph-line); }}
.ph-steps {{ width:100%; }}
.ph-step {{ display:flex; justify-content:space-between; align-items:baseline; gap:14px; padding:7px 0;
  border-bottom:1px solid rgba(255,255,255,.06); font-size:14px; }}
.ph-step:last-child {{ border-bottom:0; }}
.ph-step-how {{ color:var(--ph-muted); font-size:12px; line-height:1.4; overflow-wrap:anywhere; }}
.ph-step > .ph-num {{ white-space:nowrap; font-size:13.5px; }}
.ph-margins tr.ph-played td {{ background:rgba(200,240,74,.10); }}
.ph-margins td, .ph-margins th {{ padding:6px 8px; }}
.ph-dialog .q-expansion-item__content {{ padding-left:10px; padding-right:10px; }}
.ph-margins td:nth-child(2), .ph-margins th:nth-child(2) {{ text-align:left; }}
/* head-to-head matrix: a narrow column per player, tinted by who leads */
.ph-matrix td {{ font-family:'IBM Plex Mono',monospace; font-size:12.5px; padding:5px 7px; }}
.ph-matrix td:first-child {{ font-family:inherit; font-size:13.5px; }}
.ph-matrix th {{ padding:4px 7px; }}
.ph-matrix td.ph-win {{ background:rgba(74,222,128,.09); }} .ph-matrix td.ph-loss {{ background:rgba(251,113,133,.09); }}
.ph-matrix td.ph-self {{ background:rgba(255,255,255,.05); }} .ph-matrix td.ph-none {{ color:var(--ph-muted); opacity:.5; }}
/* the records of everybody: the best five, value first */
.ph-toprow {{ display:grid; grid-template-columns:minmax(64px,auto) 1fr; gap:12px; align-items:baseline; font-size:13.5px;
  padding:7px 6px; margin:0 -6px; border-top:1px solid rgba(255,255,255,.06); border-radius:8px; overflow-wrap:anywhere; }}
.ph-toprow.ph-first {{ border-top:0; margin-top:6px; }}
.ph-toprow.ph-first .ph-topvalue {{ font-size:20px; font-weight:600; }}
.ph-topvalue.ph-win {{ color:var(--ph-win); }}
/* controls that fold away on a phone (kit.phone_filters) */
.ph-filters {{ display:flex; flex-direction:column; gap:16px; }}
/* Compare: key stats side by side */
.ph-compare-wrap {{ overflow-x:auto; width:100%; }}
.ph-compare {{ width:100%; border-collapse:collapse; font-size:13.5px; }}
.ph-compare th {{ text-align:right; color:var(--ph-muted); font-size:12px; font-weight:600; padding:8px 12px;
  border-bottom:1px solid var(--ph-line); white-space:nowrap; }}
.ph-compare td {{ padding:7px 12px; border-bottom:1px solid rgba(255,255,255,.06); text-align:right;
  font-family:'IBM Plex Mono',monospace; font-size:13px; white-space:nowrap; }}
.ph-compare td:first-child {{ text-align:left; font-family:inherit; font-size:13.5px; color:var(--ph-muted); }}
.ph-compare tr:last-child td {{ border-bottom:0; }}
.ph-compare td.ph-best > div::before {{ content:''; display:inline-block; width:6px; height:6px; border-radius:50%;
  background:{ACCENT}; margin-right:8px; vertical-align:2px; }}
.ph-compare td > div {{ display:inline-block; }}
.ph-compare td.ph-win {{ color:var(--ph-win); }} .ph-compare td.ph-loss {{ color:var(--ph-loss); }}
/* a player's name in a table: a link to that player, quiet until hovered */
a.ph-link {{ color:inherit; text-decoration:none; border-bottom:1px dotted rgba(255,255,255,.22); }}
a.ph-link:hover {{ color:{ACCENT}; border-bottom-color:{ACCENT}; }}
/* a player outside "my players" (kit.who): grey, and as a link without its underline until touched */
.ph-other, a.ph-link.ph-other {{ color:{MUTED}; border-bottom-color:transparent; }}
a.ph-link.ph-other:hover {{ color:{ACCENT}; border-bottom-color:{ACCENT}; }}

/* a small laptop: the menu a little tighter, so the names stay next to their icons */
.ph-navpill .q-btn__content {{ flex-wrap:nowrap; }}
@media (max-width: 1370px) {{
  .ph-nav-wide .ph-navdot {{ width:36px; height:36px; min-width:36px; min-height:36px; }}
  .ph-navpill {{ height:36px; padding:0 10px 0 7px; font-size:13px; }}
  .ph-navpill .q-icon {{ font-size:18px; margin-right:5px; }}
  .ph-nav-sep {{ margin:0 2px; }}
}}
@media (max-width: 1250px) {{
  .ph-nav-wide {{ display:none; }} .ph-nav-narrow {{ display:flex; }}
}}
@media (max-width: 640px) {{
  .ph-top {{ padding:14px 14px 4px; }} .ph-content {{ padding:6px 12px 44px; }}
  .ph-card {{ border-radius:18px; }}
  /* two tiles side by side on a phone; a grid of wide cards (--ph-min-phone) keeps one per row */
  .ph-grid {{ grid-template-columns:repeat(auto-fit, minmax(min(var(--ph-min-phone, 150px), 100%), 1fr));
    gap:10px; }}
  .ph-metric-value {{ font-size:22px; }}
  /* the pinned first column stays narrow, so the scrolling columns keep most of the screen */
  .ph-table td {{ max-width:150px; padding:6px 8px; }} .ph-table th {{ padding:6px 8px; }}
  .ph-table td:first-child {{ max-width:130px; }}
  .ph-wide-only {{ display:none; }} .ph-phone-only {{ display:block; }}
  .ph-compare td, .ph-compare th {{ padding-left:5px; padding-right:5px; }}
  .ph-compare td {{ font-size:12px; }} .ph-compare td:first-child {{ font-size:13px; }}
  .ph-margins td, .ph-margins td:first-child {{ font-size:12px; }} .ph-margins td, .ph-margins th {{ padding:6px 3px; }}
  .ph-dialog {{ padding:16px 16px 20px; }}
  .ph-filters {{ display:none; }} .ph-filters.ph-open {{ display:flex; }}
  .ph-filter-toggle {{ display:inline-flex; padding:4px 14px; }} .ph-sortbar {{ display:flex; }}
  /* the leaderboard's name column: the whole name, on two lines when needed, instead of "Daan Dui…" */
  .ph-ranked td:first-child {{ max-width:46vw; min-width:132px; white-space:normal; overflow:visible;
    line-height:1.25; padding-left:34px; text-indent:-28px; }}
  .ph-ranked td:first-child .ph-rank {{ min-width:20px; margin-right:6px; text-indent:0; }}
}}
"""


def apply_theme() -> None:
    ui.add_head_html(f'<link rel="stylesheet" href="{_FONTS}">')
    ui.add_head_html('<meta name="theme-color" content="#0a0714">')
    ui.add_css(_CSS)
    ui.dark_mode(True)
    ui.colors(primary=PRIMARY, secondary="#2a2140", accent=ACCENT,
              positive=WIN, negative=LOSS, dark=BG, dark_page=BG)


# -----------------------------------------------------------------------------
# Back to the hub
# -----------------------------------------------------------------------------
def hub_url() -> str:
    """``HUB_URL`` if it is set, otherwise ``""``."""
    return os.environ.get("HUB_URL", "").strip().rstrip("/")


def _hub_script(port: str) -> str:
    """JavaScript that opens the hub, built from the address this app was opened
    with: on Cloud Run (``<service>-<project number>.<region>.run.app``) the hub
    is the ``hub`` service in the same project and region; anywhere else it is the
    same host on ``port``, which also works from a phone on the local network."""
    return (
        "(function () {"
        " var h = window.location.hostname;"
        " if (/\\.run\\.app$/.test(h)) {"
        " window.location.href = window.location.protocol + '//'"
        " + h.replace(/^.+?(?=-\\d+\\.)/, 'hub') + '/';"
        " } else {"
        f" window.location.href = window.location.protocol + '//' + h + ':{port}/';"
        " } })();")


def go_to_hub() -> None:
    """Open the hub in this window, from any page and however many pages deep
    (browser back only walks the history one page at a time).

    ``HUB_URL`` decides where it goes when it is set; otherwise see
    ``_hub_script`` (``HUB_PORT``, default 8000, is the local hub's port)."""
    url = hub_url()
    if url:
        ui.navigate.to(url)
        return
    port = os.environ.get("HUB_PORT", "8000").strip() or "8000"
    ui.run_javascript(_hub_script(port))


# the magnifying glass's action: set by padel.ui (which imports this module) to its player search
player_search = None


def search_button() -> None:
    if player_search is None:
        return
    ui.button(icon="search", color=None, on_click=player_search).props("round flat").classes(
        "ph-navdot").style(f"color:{INK}").tooltip("Find a player").mark("search-button")


def hub_button() -> None:
    # color=None: otherwise Quasar's text-primary class wins over the style below
    ui.button(icon="apps", color=None, on_click=go_to_hub).props("round flat").classes(
        "ph-navdot").style(f"background:rgba(139,92,246,.22);color:{INK}").tooltip(
        "Back to the hub").mark("hub-link")


PHONE_TILE_PX = 150     # width from which two metric tiles fit side by side on a phone


def page_title(url: str) -> str:
    """The page's name as the menu shows it ("Match explorer"), for the browser tab."""
    for _group, items in NAV:
        for _key, label, _icon, item_url in items:
            if item_url == url:
                return label
    return "Padel"


# -----------------------------------------------------------------------------
# Page shell: wordmark home, grouped icon nav (menu sheet on a phone)
# -----------------------------------------------------------------------------
# The pages that show their name next to the icon on a wide screen: {key: short label}.
NAV_NAMED = {"dashboard": "Dashboard", "leaderboard": "Leaderboard", "matches": "Matches", "compare": "Compare"}
NAV_NAMED_LAST = "compare"
NAV: list[tuple[str, list[tuple[str, str, str, str]]]] = [
    ("Analysis", [
        # the home page and the three most-used pages first; on a wide screen they get a text label (NAV_NAMED)
        ("dashboard", "Dashboard", "show_chart", "/"),
        ("leaderboard", "Leaderboard", "format_list_numbered", "/leaderboard"),
        ("matches", "Match explorer", "table_rows", "/matches"),
        ("compare", "Compare", "compare_arrows", "/compare"),
        ("scouting", "Scouting", "groups", "/scouting"),
        ("partners", "Partners", "handshake", "/partners"),
        ("opponents", "Opponents", "sports_kabaddi", "/opponents"),
        ("events", "Tournaments", "military_tech", "/events"),
        ("records", "Records", "emoji_events", "/records"),
        ("stats", "Stats", "insights", "/stats"),
        ("time", "Time", "calendar_month", "/time"),
        ("season", "Season review", "auto_stories", "/season"),
    ]),
    ("Tools", [
        ("whatif", "What-if calculator", "calculate", "/whatif"),
        ("annotations", "Annotations", "edit_note", "/annotations"),
    ]),
    ("Data", [
        ("import", "Import", "upload_file", "/import"),
        ("checks", "Data checks", "fact_check", "/checks"),
        ("settings", "Settings", "settings", "/settings"),
    ]),
]


@contextmanager
def page_shell(title: str, *, subtitle: str = "", active: str = ""):
    with ui.element("div").classes("ph-page"):
        with ui.element("div").classes("ph-top"):
            with ui.row().classes("items-center gap-3 no-wrap").style("cursor:pointer").on(
                    "click", lambda: ui.navigate.to("/")):
                ui.element("div").classes("ph-ball")
                ui.label("Padel").classes("ph-display text-xl")
            with ui.row().classes("items-center gap-2 no-wrap"):
                _nav(active)
        with ui.element("div").classes("ph-content"):
            with ui.column().classes("w-full gap-4"):
                with ui.column().classes("gap-0").style("margin-bottom:2px"):
                    ui.label(title).classes("ph-display text-4xl leading-none")
                    if subtitle:
                        ui.label(subtitle).classes("ph-muted text-sm").style("margin-top:6px")
                yield


def _nav(active: str) -> None:
    """The navigation, then the player search and the way back to the hub: after the icons on a wide
    screen, and on a phone just left of the menu button, which stays the rightmost."""
    with ui.row().classes("ph-nav-wide items-center gap-1 no-wrap"):
        for i, (_group, items) in enumerate(NAV):
            if i:
                ui.element("div").classes("ph-nav-sep")
            for key, label, icon, url in items:
                # color=None: otherwise Quasar's text-primary class wins over the style below
                if key in NAV_NAMED:      # icon and name, so the main pages need no guessing
                    b = ui.button(NAV_NAMED[key], icon=icon, color=None, on_click=lambda u=url: ui.navigate.to(u)).props(
                        "flat rounded no-caps dense").classes("ph-navpill")
                else:
                    b = ui.button(icon=icon, color=None, on_click=lambda u=url: ui.navigate.to(u)).props(
                        "round flat").classes("ph-navdot").tooltip(label)
                b.style(f"background:rgba(139,92,246,.22);color:{INK}" if key == active
                        else f"color:{MUTED}")
                if key == NAV_NAMED_LAST:
                    ui.element("div").classes("ph-nav-sep")
    with ui.dialog().props("position=right") as menu, ui.card().style(
            "width:min(320px,86vw);padding:14px"):
        for group, items in NAV:
            ui.label(group).classes("ph-metric-label").style("margin:8px 12px 2px")
            for key, label, icon, url in items:
                with ui.row().classes("ph-menu-item items-center gap-3 w-full no-wrap").on(
                        "click", lambda u=url: ui.navigate.to(u)).style(
                        "background:rgba(139,92,246,.22)" if key == active else ""):
                    ui.icon(icon).classes("text-xl").style(f"color:{MUTED}")
                    ui.label(label)
    search_button()
    hub_button()
    with ui.row().classes("ph-nav-narrow items-center"):
        ui.button(icon="menu", color=None, on_click=menu.open).props("round flat").classes(
            "ph-navdot").style(f"color:{INK}").tooltip("Menu")


# -----------------------------------------------------------------------------
# Building blocks
# -----------------------------------------------------------------------------
@contextmanager
def card(*, pad: int = 18, cls: str = ""):
    with ui.element("div").classes(f"ph-card {cls}").style(f"padding:{pad}px"):
        yield


@contextmanager
def grid(min_px: int = 210):
    # The widths go in as CSS variables, not as an inline grid-template-columns: an inline style would
    # beat the phone rule in the stylesheet. Small tiles (up to 210px) go two per row on a phone
    # (150px each); wider cards keep their own width there, so they get a row each.
    phone = PHONE_TILE_PX if min_px <= 210 else min_px
    with ui.element("div").classes("ph-grid").style(f"--ph-min:{min_px}px;--ph-min-phone:{phone}px"):
        yield


def metric(label: str, value, sub: str | None = None, *, help: str | None = None,
           tone: str | None = None, value_tone: str | None = None):
    """One number in a glass tile. ``tone`` / ``value_tone`` is 'win' / 'loss' to colour the sub line /
    the value (green = better, red = worse)."""
    with ui.element("div").classes("ph-card").style("padding:14px 16px"):
        with ui.row().classes("items-center gap-1 no-wrap"):
            ui.label(label).classes("ph-metric-label")
            if help:
                ui.icon("help_outline").classes("text-sm").style(f"color:{MUTED}").tooltip(help)
        ui.label(str(value)).classes("ph-metric-value ph-num" + (f" ph-{value_tone}" if value_tone else ""))
        if sub:
            ui.label(sub).classes("ph-metric-sub" + (f" ph-{tone}" if tone else ""))


def heading(text: str, caption: str | None = None) -> None:
    ui.label(text).classes("ph-h2")
    if caption:
        ui.label(caption).classes("ph-muted text-sm")


def note(text: str, kind: str = "info") -> None:
    """An inline message: info / ok / warning / error."""
    icon, color = {"info": ("info", PRIMARY), "ok": ("check_circle", WIN),
                   "warning": ("warning", "#fbbf24"), "error": ("error", LOSS)}[kind]
    with ui.element("div").classes("ph-card w-full").style(
            f"padding:12px 14px;border-color:{color}55"):
        with ui.row().classes("items-start gap-2 no-wrap"):
            ui.icon(icon).classes("text-lg").style(f"color:{color};margin-top:1px")
            ui.label(text).classes("text-sm").style("white-space:pre-wrap")
