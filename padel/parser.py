"""Parser for saved MijnKNLTB rating pages (KNLTB Padel DSS).

Built against real pages (tests/fixtures/ holds them with made-up players). Supports
  * the full saved page (player-profile/{guid}/Rating) with the padel "Dubbel" list expanded;
  * the bare match-list fragment (.../RatingMatchList?RatingCode=...);
  * the newer match history page on profiel.knltb.nl (profiel/{id}/wedstrijdgeschiedenis), which
    replaced the Rating tab in December 2026. `parse_page` tells them apart (`is_history_page`).

No Streamlit, no database.
"""
from __future__ import annotations

import copy
import email
import re
from dataclasses import dataclass, field, asdict
from datetime import date
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup, Tag

PADEL_RATING_CODE = "9c3976b2-15cb-434d-a613-65f9bac9f9c1"
PADEL_PANEL_ID = "s" + PADEL_RATING_CODE.replace("-", "")

NOT_EXPANDED_MESSAGE = (
    "This page was saved without the match list. Open the Padel 'Dubbel' section, wait for the "
    "matches to appear, then save with Ctrl+S → 'Webpage, Complete'."
)

_GUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_DATE_RE = re.compile(r"(\d{1,2})-(\d{1,2})-(\d{4})")
_NUM_RE = re.compile(r"-?\d+(?:[.,]\d+)?")


def parse_dutch_number(text: str | None) -> float | None:
    """'5,4124' -> 5.4124, ' (6,8831)' -> 6.8831, '-0,0610' -> -0.061."""
    if not text:
        return None
    m = _NUM_RE.search(text.replace("\xa0", " "))
    if not m:
        return None
    return float(m.group(0).replace(",", "."))


def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def normalize_season(label: str) -> str:
    """'Seizoen 2025 - 2026' -> '2025 - 2026'; '2019-2021' -> '2019 - 2021'."""
    s = _clean(label)
    s = re.sub(r"^Seizoen\s+", "", s, flags=re.I)
    s = re.sub(r"(\d{4})\s*-\s*(\d{4})", r"\1 - \2", s)
    return s


def season_start_year(label: str | None) -> int | None:
    m = re.search(r"(\d{4})", label or "")
    return int(m.group(1)) if m else None


@dataclass
class ParsedPlayer:
    name: str
    member_no: str | None = None
    rating: float | None = None
    href: str | None = None
    profile_id: str | None = None         # KNLTB profile id (profiel.knltb.nl/profiel/<id>), match history only
    stored_key: str | None = None         # set by importer.resolve_players: the key their stored matches use

    @property
    def key(self) -> str:
        """Who this is in a match's de-duplication key: the member number, else the KNLTB profile id
        (the match history page shows no member numbers), else the name. A stored player known by name
        only keeps that key (`stored_key`) until the import gives them the page's profile id."""
        if self.stored_key:
            return self.stored_key
        if self.member_no:
            return self.member_no
        return f"pid:{self.profile_id}" if self.profile_id else "name:" + self.name.lower()


@dataclass
class ParsedMatch:
    list_index: int                       # position in the page list (0 = top = most recent)
    date: date | None
    event_name: str
    draw: str = ""
    round: str = ""
    match_code: str = ""
    event_type: str = "tournament"        # 'league' or 'tournament'
    location: str = ""
    duration_min: int | None = None
    team1: list[ParsedPlayer] = field(default_factory=list)
    team2: list[ParsedPlayer] = field(default_factory=list)
    team1_name: str = ""
    team2_name: str = ""
    sets: list[tuple[int, int]] = field(default_factory=list)   # (team1 games, team2 games)
    winner: int | None = None             # 1 or 2
    reported_change: float | None = None  # as shown: change of the page owner's rating number
    owner_team: int | None = None         # team whose row carries the W/V tag
    owner_result: str | None = None       # 'W' or 'L'
    walkover: bool = False
    retired_team: int | None = None       # team that retired ("Opgave" tag on its row), 1 or 2
    message: str = ""
    ids_reordered: bool = False           # H2H link listed the players in another order than the rows
    date_inferred: bool = False           # the page showed no date: taken from another match of the event
    change_derived: bool = False          # match history: the change was worked out from the owner's ratings

    @property
    def score_text(self) -> str:
        return " ".join(f"{a}-{b}" for a, b in self.sets)

    @property
    def retired(self) -> bool:
        return self.retired_team is not None

    @property
    def players(self) -> list[ParsedPlayer]:
        return self.team1 + self.team2

    def to_dict(self) -> dict:
        d = asdict(self)
        d["date"] = self.date.isoformat() if self.date else None
        d["score_text"] = self.score_text
        return d


@dataclass
class ParsedSeason:
    label: str
    snapshot_guid: str | None = None
    start_rating: float | None = None
    n_matches: int | None = None
    end_rating: float | None = None
    total_change: float | None = None     # magnitude shown next to the end rating
    improved: bool | None = None
    is_current: bool = False              # header says 'Huidige rating' instead of 'Eindrating'


@dataclass
class ParsedPage:
    kind: str                             # 'page' or 'fragment'
    layout: str = "rating"                # 'rating' (the old Rating tab) or 'history' (the match history page)
    owner_name: str | None = None
    member_no: str | None = None
    profile_guid: str | None = None
    profile_id: str | None = None         # match history: the owner's KNLTB profile id
    page_no: int = 1                      # match history: which page of the list (10 matches a page) ...
    page_count: int = 1                   # ... of how many
    page_numbers: list[int] = field(default_factory=lambda: [1])   # the pages in this file (or files, merged)
    league_own_rating: bool = False       # match history: league matches show the league's own rating (old pages)
    level: int | None = None
    next_level: int | None = None
    next_level_from: str | None = None
    current_rating: float | None = None
    season: ParsedSeason | None = None
    seasons_available: list[tuple[str, str | None]] = field(default_factory=list)
    matches: list[ParsedMatch] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)    # matches without a result yet: left out (`no_result_yet`)
    nothing_played: bool = False    # a match history without any match, and no sign that one failed to load
    partial: bool = False       # only the newest matches of the season, on purpose (the browser script's update)
    has_padel_summary: bool = False
    match_list_loaded: bool = False
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


# ------------------------------------------------------------------ helpers

def _text(html: str | bytes) -> str:
    """The page as text. A page saved as one file ("Webpage, Single File" or Chrome's "Download page":
    .mht / .mhtml) is a MIME archive of the page and its images and styles: its first HTML part is the page,
    stored as is, quoted-printable or base64 depending on the browser."""
    raw = html.decode("utf-8", errors="replace") if isinstance(html, bytes) else html
    head = raw[:4000]
    if "MIME-Version:" not in head or "multipart/related" not in head.lower():
        return raw
    msg = email.message_from_bytes(html if isinstance(html, bytes) else html.encode("utf-8"))
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            body = part.get_payload(decode=True) or b""
            return body.decode(part.get_content_charset() or "utf-8", errors="replace")
    return raw


def _soup(html: str | bytes) -> BeautifulSoup:
    html = _text(html)
    try:
        return BeautifulSoup(html, "lxml")
    except Exception:  # lxml not installed
        return BeautifulSoup(html, "html.parser")


def _classes(tag: Tag) -> list[str]:
    return tag.get("class") or []


def _parse_date(text: str) -> date | None:
    m = _DATE_RE.search(text or "")
    if not m:
        return None
    d, mth, y = (int(x) for x in m.groups())
    try:
        return date(y, mth, d)
    except ValueError:
        return None


def _parse_duration(tag: Tag | None) -> int | None:
    """Use the visible text ('1h 31m', '54m'); the datetime attribute wraps at 24h."""
    if tag is None:
        return None
    txt = _clean(tag.get_text())
    h = re.search(r"(\d+)\s*h", txt)
    m = re.search(r"(\d+)\s*m", txt)
    if not h and not m:
        return None
    return (int(h.group(1)) if h else 0) * 60 + (int(m.group(1)) if m else 0)


def _member_ids(match_tag: Tag) -> dict[str, str]:
    a = match_tag.select_one("a.match__btn-h2h")
    if not a or not a.get("href"):
        return {}
    qs = parse_qs(urlparse(a["href"]).query)
    return {k: v[0] for k, v in qs.items() if k.endswith("MemberID") and v and v[0]}


def _parse_row(row: Tag, team_no: int, member_ids: dict[str, str]) -> tuple[list[ParsedPlayer], str]:
    header = row.select_one(".match__row-title-header")
    players: list[ParsedPlayer] = []
    for i, val in enumerate(row.select(".match__row-title-value"), start=1):
        name_tag = val.select_one(".nav-link__value")
        name = _clean(name_tag.get_text()) if name_tag else _clean(val.get_text())
        if not name:
            continue
        link = val.select_one("a.nav-link")
        aside = val.select_one(".match__row-title-aside")
        players.append(ParsedPlayer(
            name=name,
            member_no=member_ids.get(f"T{team_no}P{i}MemberID"),
            rating=parse_dutch_number(aside.get_text()) if aside else None,
            href=link.get("href") if link else None,
        ))
    return players, _clean(header.get_text()) if header else ""


# The tag on the row of the team that gave up during the match ("Walkover" = did not play).
_RETIRED_RE = re.compile(r"\b(opgave|opgegeven|retired)\b", re.IGNORECASE)


def parse_match(tag: Tag, list_index: int = 0) -> ParsedMatch:
    titles = [_clean(li.get_text()) for li in tag.select(".match__header-title-item")]
    event = titles[0] if titles else ""
    draw = titles[1] if len(titles) > 1 else ""
    rnd = titles[2] if len(titles) > 2 else ""
    code = titles[3] if len(titles) > 3 else ""

    change = None
    aside = tag.select_one(".match__header-aside")
    duration = None
    if aside:
        duration = _parse_duration(aside.select_one("time"))
        for t in aside.select("span.tag"):
            if "tag--placeholder" in _classes(t):
                continue
            change = parse_dutch_number(t.get_text())
            if change is not None:
                break

    member_ids = _member_ids(tag)
    rows = tag.select(".match__row")
    m = ParsedMatch(list_index=list_index, date=None, event_name=event, draw=draw, round=rnd,
                    match_code=code, duration_min=duration, reported_change=change)
    for n, row in enumerate(rows[:2], start=1):
        players, team_name = _parse_row(row, n, member_ids)
        if n == 1:
            m.team1, m.team1_name = players, team_name
        else:
            m.team2, m.team2_name = players, team_name
        if "has-won" in _classes(row):
            m.winner = n
        status = row.select_one(".match__status")
        if status:
            m.owner_team = n
            m.owner_result = "W" if _clean(status.get_text()).upper().startswith("W") else "L"
        msg = row.select_one(".match__message")
        if msg:
            m.message = _clean(msg.get_text())
            if _RETIRED_RE.search(m.message):
                m.retired_team = n

    for ul in tag.select(".match__result ul.points"):
        cells = [parse_dutch_number(li.get_text()) for li in ul.select("li.points__cell")]
        if len(cells) >= 2 and cells[0] is not None and cells[1] is not None:
            m.sets.append((int(cells[0]), int(cells[1])))

    for li in tag.select(".match__footer-list-item"):
        use = li.select_one("use")
        ref = (use.get("xlink:href") or use.get("href") or "") if use else ""
        text = _clean(li.get_text())
        if "icon-clock" in ref or (m.date is None and _DATE_RE.search(text)):
            m.date = _parse_date(text) or m.date
        elif "icon-marker" in ref:
            m.location = text

    hrefs = " ".join(p.href or "" for p in m.players)
    m.event_type = "league" if ("/league/" in hrefs or m.team1_name or m.team2_name) else "tournament"
    m.walkover = (not m.sets) or "walkover" in m.message.lower()
    if m.winner is None and m.owner_team and m.owner_result:
        m.winner = m.owner_team if m.owner_result == "W" else 3 - m.owner_team
    return m


def no_result_yet(m: ParsedMatch) -> bool:
    """No score, no winner and no walkover tag: KNLTB lists the match but has not processed it yet (a
    walkover always shows its winner and the tag). Such a match is left out of the page (`page.pending`)
    and comes in with its score when the page is imported again later."""
    return not m.sets and m.winner is None and "walkover" not in m.message.lower()


def _parse_match_list(container: Tag, page: ParsedPage) -> None:
    idx = 0
    for tag in container.select("div.match"):
        m = parse_match(tag, idx)
        idx += 1
        label = f"{m.date} {m.event_name} {m.round}".strip()
        if len(m.team1) != 2 or len(m.team2) != 2:
            page.skipped.append(f"Skipped (not a doubles match, so not padel): {label}")
            continue
        if no_result_yet(m):
            page.pending.append(label)
            continue
        page.matches.append(m)
    _infer_missing_dates(page)


def _infer_missing_dates(page: ParsedPage) -> None:
    """Give a match without a date the date of the nearest dated match of the same event in the list.

    The page shows some matches without a date line (seen: the one-set semi-final and final of an
    "Xpress" tournament; everything else about them is there). They used to be skipped, which broke
    the owner's rating chain. Such a tournament is played on one day, and the group matches of that
    day do have their date. A dateless match of an event without any dated match is still skipped.
    The list position of a dateless match is not reliable either; the importer puts same-date
    matches in the order that fits the rating chain.
    """
    kept = []
    for i, m in enumerate(page.matches):
        if m.date is None:
            near = [(abs(j - i), x.date) for j, x in enumerate(page.matches)
                    if x.date is not None and not x.date_inferred and x.event_name == m.event_name]
            if not near:
                page.skipped.append(f"Skipped (no date, and no other match of this event to take it from): "
                                    f"{m.event_name} {m.round}".strip())
                continue
            m.date, m.date_inferred = min(near)[1], True
        kept.append(m)
    page.matches[:] = kept


_PERMS = [(0, 1, 2, 3), (2, 3, 0, 1), (1, 0, 2, 3), (0, 1, 3, 2), (1, 0, 3, 2),
          (3, 2, 0, 1), (2, 3, 1, 0), (3, 2, 1, 0)]


def resolve_member_ids(page: ParsedPage) -> None:
    """Attach member numbers to the right players.

    The member numbers come from the H2H link (T1P1..T2P2). In the real data the link does not
    always list the teams in the same order as the rows, so every match is checked against the
    name <-> number pairs seen in the other matches (and the page owner), and the best of the
    8 team/partner permutations is used. The row order is kept unless the evidence says otherwise.
    """
    votes: dict[tuple[str, str], int] = {}
    for m in page.matches:
        for p in m.players:
            if p.member_no:
                votes[(p.name, p.member_no)] = votes.get((p.name, p.member_no), 0) + 1
    if page.owner_name and page.member_no:
        votes[(page.owner_name, page.member_no)] = votes.get((page.owner_name, page.member_no), 0) + 1000
    by_name: dict[str, dict[str, int]] = {}
    by_member: dict[str, dict[str, int]] = {}
    for (name, member), n in votes.items():
        by_name.setdefault(name, {})[member] = n
        by_member.setdefault(member, {})[name] = n

    for m in page.matches:
        players = m.players
        ids = [p.member_no for p in players]
        if len(players) != 4 or not all(ids):
            continue
        own = {(p.name, p.member_no): 1 for p in players}

        def score(perm) -> int:
            total = 0
            for p, j in zip(players, perm):
                member = ids[j]
                total += votes.get((p.name, member), 0) - own.get((p.name, member), 0)
                total -= max((n for mem, n in by_name.get(p.name, {}).items() if mem != member), default=0)
                total -= max((n for nm, n in by_member.get(member, {}).items() if nm != p.name), default=0)
            return total

        best, best_score = _PERMS[0], score(_PERMS[0])
        for perm in _PERMS[1:]:
            sc = score(perm)
            if sc > best_score:
                best, best_score = perm, sc
        if best != _PERMS[0]:
            for p, j in zip(players, best):
                p.member_no = ids[j]
            m.ids_reordered = True


def _stats(accordion: Tag) -> dict[str, Tag]:
    out = {}
    for body in accordion.select(".accordion__header .stats__body"):
        title = body.select_one(".stats__title")
        value = body.select_one(".stats__value")
        if title and value:
            out[_clean(title.get_text()).lower()] = value
    return out


def _own_text(tag: Tag) -> str:
    return _clean("".join(t for t in tag.find_all(string=True, recursive=False)))


# ------------------------------------------------------------------ entry point

def parse_page(html: str | bytes) -> ParsedPage:
    """Any saved rating page: the match history page (profiel.knltb.nl), the old Rating tab or its
    bare match-list fragment. Never raises on a page it cannot read: problems are in `errors`."""
    raw = _text(html)
    if is_history_page(raw):
        return parse_history_page(raw)
    soup = _soup(raw)
    panel = soup.find(id=PADEL_PANEL_ID)
    is_full_page = panel is not None or soup.select_one(".page-head") is not None

    if not is_full_page:
        page = ParsedPage(kind="fragment")
        _parse_match_list(soup, page)
        page.match_list_loaded = bool(page.matches) or "Geen wedstrijden gevonden" in raw
        if not page.match_list_loaded:
            page.errors.append("No matches found in this file. Is it a saved MijnKNLTB rating page?")
        else:
            resolve_member_ids(page)
            _infer_fragment_owner(page)
        return page

    page = ParsedPage(kind="page")

    # --- header: name, member number, profile guid, level
    title = soup.select_one(".page-head h2.media__title")
    if title:
        name = title.select_one(".nav-link__value")
        page.owner_name = _clean(name.get_text()) if name else None
        aside = title.select_one(".media__title-aside")
        if aside:
            m = re.search(r"\d+", aside.get_text())
            page.member_no = m.group(0) if m else None
    m = re.search(rf"player-profile/({_GUID})", raw)
    page.profile_guid = m.group(1).lower() if m else None

    level_tag = None
    for t in soup.select(".page-head span.tag-duo[title]"):
        if t["title"].strip().lower().startswith("padel"):
            level_tag = t
            break
    if level_tag is not None:
        m = re.search(r":\s*(\d+)\s+vanaf\s+([\d-]+)", level_tag["title"])
        if m:
            page.next_level, page.next_level_from = int(m.group(1)), m.group(2)
        lvl = level_tag.select_one(".tag-duo__title")
        if lvl:
            m = re.search(r"\d+", lvl.get_text())
            page.level = int(m.group(0)) if m else None
        val = level_tag.select_one(".tag-duo__value")
        page.current_rating = parse_dutch_number(val.get_text()) if val else None

    if panel is None:
        page.errors.append("No 'KNLTB Padel DSS' section found on this page.")
        return page

    # --- season tabs
    tabs = soup.find("ul", attrs={"data-tabcontentid": PADEL_PANEL_ID})
    active_label, active_guid = None, None
    if tabs:
        for li in tabs.select("li.js-page-nav__item"):
            a = li.select_one("a.js-tab")
            if not a:
                continue
            label = normalize_season(a.get_text())
            g = re.search(rf"/rating/({_GUID})/", a.get("data-href", ""))
            guid = g.group(1).lower() if g else None
            page.seasons_available.append((label, guid))
            if "page-nav__item--active" in _classes(li) or a.get("aria-selected") == "true":
                active_label, active_guid = label, guid

    # --- summary + match list (padel only has 'Dubbel')
    accordions = panel.select("div.accordion")
    if not accordions:
        page.errors.append("The padel section is empty. Open the page again and wait for it to load.")
        return page
    acc = accordions[0]
    page.has_padel_summary = True
    stats = _stats(acc)
    season = ParsedSeason(label=active_label or "unknown", snapshot_guid=active_guid)
    if "startrating" in stats:
        season.start_rating = parse_dutch_number(stats["startrating"].get_text())
    if "wedstrijden" in stats:
        n = parse_dutch_number(stats["wedstrijden"].get_text())
        season.n_matches = int(n) if n is not None else None
    end_tag = stats.get("eindrating")
    if end_tag is None and "huidige rating" in stats:
        end_tag = stats["huidige rating"]
        season.is_current = True
    if end_tag is not None:
        season.end_rating = parse_dutch_number(_own_text(end_tag) or end_tag.get_text())
        aside = end_tag.select_one(".stats__value-aside")
        if aside:
            season.total_change = parse_dutch_number(aside.get_text())
            ref = " ".join((u.get("xlink:href") or "") for u in aside.select("use"))
            season.improved = True if "dropup" in ref else (False if "dropdown" in ref else None)
    page.season = season

    body = acc.select_one(".accordion__body") or acc
    _parse_match_list(body, page)
    no_matches_note = "Geen wedstrijden gevonden" in body.get_text()
    resolve_member_ids(page)
    page.match_list_loaded = bool(page.matches) or no_matches_note or season.n_matches == 0
    if not page.match_list_loaded:
        page.errors.append(NOT_EXPANDED_MESSAGE)
    return page


def _infer_fragment_owner(page: ParsedPage) -> None:
    """In a bare fragment the owner is the one member present in every match's W/V row."""
    common: set[str] | None = None
    names: dict[str, str] = {}
    for m in page.matches:
        team = m.team1 if m.owner_team == 1 else m.team2 if m.owner_team == 2 else []
        keys = set()
        for p in team:
            if p.member_no:
                keys.add(p.member_no)
                names[p.member_no] = p.name
        common = keys if common is None else common & keys
    if common and len(common) == 1:
        page.member_no = next(iter(common))
        page.owner_name = names[page.member_no]


def owner_view(page: ParsedPage, m: ParsedMatch) -> dict | None:
    """The owner's rating and change in one match, or None (walkover / owner not found)."""
    team = m.team1 if m.owner_team == 1 else m.team2 if m.owner_team == 2 else None
    if team is None or (page.layout == "history" and m.event_type == "league" and page.league_own_rating):
        return None     # on an old match history page a league match shows the rating the league uses
    me = None
    for p in team:
        if page.member_no and p.member_no == page.member_no:
            me = p
    if me is None:
        for p in team:
            if page.owner_name and p.name.lower() == page.owner_name.lower():
                me = p
    if me is None or me.rating is None or m.reported_change is None:
        return None
    return {"start": me.rating, "change": m.reported_change}


# ------------------------------------------------------------------ match history page
# profiel.knltb.nl/profiel/<id>/wedstrijdgeschiedenis?sport=Padel, which replaced the Rating tab.
# One card per match: tournament and draw in the header, a row per team (names, ratings before the
# match, games per set; the winners in bold), and date, venue and court below. The page shows a rating
# change only next to the logged-in player (the "viewer"), so on someone else's page most changes are
# missing: they are worked out from the owner's rating before each match (`_derive_owner_changes`).
# There are no member numbers, except the owner's in the header; players carry their profile id.

HISTORY_HOST = "profiel.knltb.nl"
_HISTORY_RE = re.compile(r"profiel\.knltb\.nl/profiel/[^\"'\s/]+/wedstrijdgeschiedenis"
                         r"|<h1[^>]*>\s*Wedstrijdgeschiedenis\s*</h1>", re.I)
_OWNER_URL_RE = re.compile(r"profiel\.knltb\.nl/profiel/([A-Za-z0-9]{15,18})/wedstrijdgeschiedenis")
# a player's link: absolute in a page saved with Ctrl+S, relative ("/profiel/<id>") in a file from the browser script
_PROFILE_RE = re.compile(r"^(?:https?://profiel\.knltb\.nl)?/profiel/([A-Za-z0-9]{15,18})(?![A-Za-z0-9])")
_RATING_TEXT_RE = re.compile(r"\(\s*\d+(?:,\d+)?\s*\)")
_SIGNED_RE = re.compile(r"([+\-−])?\s*(\d+(?:,\d+)?)")

NO_HISTORY_MATCHES_MESSAGE = (
    "No matches found on this match history page. Open the page, choose Padel and the season, wait "
    "until the matches appear, then save with Ctrl+S → 'Webpage, Complete'."
)


def is_history_page(html: str | bytes) -> bool:
    """True for a saved match history page (Wedstrijdgeschiedenis) of profiel.knltb.nl."""
    html = _text(html)
    return _HISTORY_RE.search(html) is not None


def _signed_number(text: str | None) -> float | None:
    """'+0,0227' -> 0.0227, '-0,0062' -> -0.0062 (also with a typographic minus)."""
    m = _SIGNED_RE.search((text or "").replace("\xa0", " "))
    if not m:
        return None
    value = float(m.group(2).replace(",", "."))
    return -value if m.group(1) in ("-", "−") else value


def _visible_text(tag: Tag) -> str:
    """The text of a tag without its screen-reader-only labels ('Set 1:', 'Uw speelsterkte:')."""
    parts = [s for s in tag.find_all(string=True)
             if not any("sr-only" in _classes(p) for p in s.parents if isinstance(p, Tag))]
    return _clean(" ".join(parts))


def _history_player(li: Tag) -> tuple[ParsedPlayer, float | None]:
    """One player line: the name (a link to their profile, or plain text for the page owner), the
    rating before the match in brackets, and the change of the rating number for the viewer only."""
    name_tag = li.find(["a", "span"])
    href = name_tag.get("href") if name_tag is not None and name_tag.name == "a" else None
    if href and href.startswith("/"):
        href = "https://" + HISTORY_HOST + href
    p = ParsedPlayer(name=_clean(name_tag.get_text()) if name_tag is not None else _clean(li.get_text()), href=href)
    m = _PROFILE_RE.search((href or "").replace("https://" + HISTORY_HOST, "", 1))
    p.profile_id = m.group(1) if m else None
    change = None
    for span in li.find_all("span"):
        if span is name_tag:
            continue
        text = _clean(span.get_text())
        if _RATING_TEXT_RE.fullmatch(text):
            p.rating = parse_dutch_number(text)
        elif _SIGNED_RE.fullmatch(text):
            change = _signed_number(text)
    return p, change


def _games(ol: Tag) -> list[int | None]:
    """Games per set of one team. Only the cell's own text: not 'Set 1:' or a tiebreak superscript."""
    out = []
    for li in ol.find_all("li", recursive=False):
        m = re.search(r"\d+", "".join(li.find_all(string=True, recursive=False)))
        out.append(int(m.group(0)) if m else None)
    return out


def _badges(box: Tag) -> str:
    """The visible tags next to a team's score ('Walkover'); the other row has an invisible copy."""
    texts = []
    for label in box.find_all("span", attrs={"data-slot": "label"}):
        hidden, node = False, label
        while node is not None and node is not box:
            hidden = hidden or "invisible" in _classes(node)
            node = node.parent
        if not hidden and _clean(label.get_text()):
            texts.append(_clean(label.get_text()))
    return " ".join(texts)


def _history_cards(soup: BeautifulSoup) -> list[Tag]:
    cards, seen = [], set()
    for h3 in soup.find_all("h3"):
        card = h3.find_parent("div", class_="rounded-xl")
        if card is None or id(card) in seen or len(card.find_all("ol")) < 2:
            continue
        seen.add(id(card))
        cards.append(card)
    return cards


def _player_items(card: Tag):
    """(team 1 or 2, the <li> of one player) for the two team rows of a card (not the date/venue chips)."""
    for n, ol in enumerate(card.find_all("ol")[:2], start=1):
        row = ol.find_parent("div", class_="justify-between") or ol.parent
        ul = row.find("ul")
        for li in (ul.find_all("li", recursive=False) if ul else []):
            yield n, li


def _unlinked_in_every_match(cards: list[Tag]) -> str | None:
    """The name shown without a link in every match: the page owner (other players link to their profile)."""
    common = None
    for card in cards:
        names = set()
        for _, li in _player_items(card):
            first = li.find(["a", "span"])
            if first is not None and first.name == "span" and _clean(first.get_text()):
                names.add(_clean(first.get_text()))
        common = names if common is None else common & names
    return next(iter(common)) if common and len(common) == 1 else None


def _dashboard_name(cards: list[Tag]) -> str | None:
    """The logged-in player on someone else's page: their name links to their own dashboard."""
    for card in cards:
        for _, li in _player_items(card):
            a = li.find("a")
            if a is not None and (a.get("href") or "").rstrip("/").endswith("/dashboard"):
                return _clean(a.get_text())
    return None


def _history_match(card: Tag, list_index: int, owner_name: str | None,
                   viewer_name: str | None = None) -> tuple[ParsedMatch, int | None, float | None]:
    """One match card. Also returns the row (team) carrying the viewer's change and that change. The
    site shows no change when it is 0: a rated match of the viewer without one counts as 0."""
    h3 = card.find("h3")
    links = h3.find_all("a") if h3 else []
    parts = [_clean(a.get_text()) for a in links] or [x for x in _clean(h3.get_text() if h3 else "").split(" - ")]
    event = parts[0] if parts else ""
    rest = " - ".join(parts[1:])
    draw, rnd = rest.rsplit(" - ", 1) if " - " in rest else (rest, "")
    m = ParsedMatch(list_index=list_index, date=None, event_name=event, draw=draw, round=rnd)
    m.event_type = "league" if any("/league/" in (a.get("href") or "") for a in links) else "tournament"
    if m.event_type == "league" and rnd.isdigit():
        m.round, m.match_code = "", rnd     # "3e klasse - 4": the 4th match of the team match, not a round

    tag_team, tag_change = None, None
    games, messages = [], []
    for n, ol in enumerate(card.find_all("ol")[:2], start=1):
        players = []
        for team, li in _player_items(card):
            if team != n:
                continue
            p, change = _history_player(li)
            if not p.name:
                continue
            players.append(p)
            if change is not None:
                tag_team, tag_change = n, change
            elif tag_team is None and viewer_name and p.name == viewer_name and p.rating is not None:
                tag_team, tag_change = n, 0.0
        if n == 1:
            m.team1 = players
        else:
            m.team2 = players
        if "font-bold" in _classes(ol):
            m.winner = n if m.winner is None else None   # both rows bold: decided below from the sets
        games.append(_games(ol))
        messages.append(_badges(ol.parent))
    if len(games) == 2:
        m.sets = [(a, b) for a, b in zip(*games) if a is not None and b is not None]
    if m.winner is None and m.sets:
        won = sum(1 for a, b in m.sets if a > b) - sum(1 for a, b in m.sets if b > a)
        m.winner = 1 if won > 0 else 2 if won < 0 else None
    m.message = " ".join(x for x in messages if x)
    m.walkover = (not m.sets) or "walkover" in m.message.lower()
    if _RETIRED_RE.search(m.message) and m.winner:
        m.retired_team = 3 - m.winner      # whichever row shows the tag, the team that gave up lost

    chips = [_clean(s.get_text()) for s in card.select("ul > li span[data-slot=label]")]
    for text in chips:
        if m.date is None and _DATE_RE.search(text):
            m.date = _parse_date(text)
    m.location = ", ".join(t for t in chips if t and not _DATE_RE.search(t))

    if owner_name:
        for n, team in ((1, m.team1), (2, m.team2)):
            if any(p.name.lower() == owner_name.lower() for p in team):
                m.owner_team = n
        if m.owner_team and m.winner:
            m.owner_result = "W" if m.owner_team == m.winner else "L"
    return m, tag_team, tag_change


def _history_owner_player(page: ParsedPage, m: ParsedMatch) -> ParsedPlayer | None:
    team = m.team1 if m.owner_team == 1 else m.team2 if m.owner_team == 2 else []
    return next((p for p in team if page.owner_name and p.name.lower() == page.owner_name.lower()), None)


def _league_shows_own_rating(page: ParsedPage) -> bool:
    """Whether the league matches on this match history page show the league's own rating instead of the
    owner's running one. Pages saved before KNLTB took the rating processing over (December 2026) did:
    a league match showed the rating from before the season, and its change did not count in the
    running rating either. Since then a league match is in the running rating like any other.

    Told by the changes the page shows (all of them on your own page, the viewer's on another's): a
    league match whose rating is not the previous match's rating plus that match's shown change does
    not continue the chain. Without such evidence the league matches count (the current site).
    """
    rated = [(m, me.rating) for m in reversed(page.matches)         # oldest first
             if not m.walkover and (me := _history_owner_player(page, m)) is not None and me.rating is not None]
    fits = misfits = 0
    for (prev, before), (m, rating) in zip(rated, rated[1:]):
        if m.event_type != "league" or prev.reported_change is None or prev.change_derived:
            continue
        if abs(before + prev.reported_change - rating) <= 0.00015:
            fits += 1
        else:
            misfits += 1
    return misfits > fits


def _derive_owner_changes(page: ParsedPage) -> None:
    """Fill in the owner's change where the page shows none: the owner's rating before the next rated
    match (in page order, oldest first) minus the rating before this one. Ratings are shown to 4
    decimals, so a worked-out change can be 0.0001 off the site's own number.

    Left out: walkovers, matches without ratings (not rated yet) and, on an old page, league matches,
    which showed the rating the league uses (`_league_shows_own_rating`). The newest rated match gets
    no change: the header's current rating was seen to lag behind the matches, so it cannot be used. A
    later page, with the next match, fills it in.
    """
    page.league_own_rating = _league_shows_own_rating(page)
    chain = []      # (match, owner's rating before it), oldest first
    for m in reversed(page.matches):
        me = _history_owner_player(page, m)
        if (not m.walkover and not (m.event_type == "league" and page.league_own_rating)
                and me is not None and me.rating is not None):
            chain.append((m, me.rating))
    for i, (m, before) in enumerate(chain[:-1]):
        after = chain[i + 1][1]
        if m.reported_change is None:
            m.reported_change = round(after - before, 4) + 0.0
            m.change_derived = True


def _history_stats(soup: BeautifulSoup) -> dict[str, Tag]:
    """The summary tiles: <dl><dt>label</dt><dd>value</dd></dl> (the label may come after the value)."""
    out = {}
    for dl in soup.find_all("dl"):
        dt, dd = dl.find("dt"), dl.find("dd")
        if dt is not None and dd is not None:
            out.setdefault(_visible_text(dt).lower(), dd)
    return out


def parse_history_page(html: str | bytes, season_label: str | None = None) -> ParsedPage:
    """A saved match history page of profiel.knltb.nl (Padel tab). Never raises. `season_label`: the
    season, when it is known from elsewhere (a season of a file saved by the app's browser script)."""
    raw = _text(html)
    soup = _soup(raw)
    page = ParsedPage(kind="page", layout="history")

    # --- owner: name in the h1, member number ("Bondsnummer") next to it, profile id in the page's URL
    label = soup.find("span", class_="sr-only", string=re.compile("bondsnummer", re.I))
    if label is not None:
        line = label.parent
        m = re.search(r"\d+", _visible_text(line))
        page.member_no = m.group(0) if m else None
        h1 = line.find_previous_sibling("h1") or line.find_previous("h1")
        page.owner_name = _clean(h1.get_text()) if h1 else None
    m = _OWNER_URL_RE.search(raw)
    page.profile_id = m.group(1) if m else None
    cards = _history_cards(soup)
    # your own page (profiel.knltb.nl/wedstrijdgeschiedenis) has no name and member number line; you are
    # the one player shown without a link in every match, and the one whose changes it shows
    own_page = label is None and page.profile_id is None
    if not page.owner_name and own_page:
        page.owner_name = _unlinked_in_every_match(cards)
    viewer = page.owner_name if own_page else _dashboard_name(cards)
    if not page.owner_name:
        page.errors.append("The player's name was not found on this match history page.")
        return page

    # --- sport: the page has a Tennis and a Padel tab
    current = soup.select_one("nav button[aria-current=true]")
    sport = _clean(current.get_text()) if current else ""
    if sport and sport.lower() != "padel":
        page.errors.append(f"This is the {sport} match history. Choose Padel on the page and save it again.")
        return page

    # --- seasons: the chosen one is the highlighted button
    active = None
    for btn in soup.find_all("button"):
        text = _clean(btn.get_text())
        if not re.match(r"Seizoen\s+\d{4}", text, re.I):
            continue
        label_here = normalize_season(text)
        if (label_here, None) not in page.seasons_available:
            page.seasons_available.append((label_here, None))
        li = btn.find_parent("li")
        if li is not None and "bg-white" in _classes(li):
            active = label_here
    if season_label:
        active = normalize_season(season_label)
    if active is None:   # narrow layout: only the chosen season is shown, as a label
        for span in soup.find_all("span", class_="bg-white"):
            if re.match(r"Seizoen\s+\d{4}", _clean(span.get_text()), re.I):
                active = normalize_season(span.get_text())
                break
    if active is None:
        page.errors.append("The chosen season was not found on this match history page.")
        page.nothing_played = not cards
        return page

    # --- summary
    stats = _history_stats(soup)
    season = ParsedSeason(label=active)
    if "dubbel" in stats:
        lvl = re.findall(r"\d+", _visible_text(stats["dubbel"]))
        page.level = int(lvl[-1]) if lvl else None
    if "startrating" in stats:
        season.start_rating = parse_dutch_number(_visible_text(stats["startrating"]))
    if "wedstrijden" in stats:
        n = parse_dutch_number(_visible_text(stats["wedstrijden"]))
        season.n_matches = int(n) if n is not None else None
    end_tag = stats.get("eindrating")
    if end_tag is None and "huidige rating" in stats:
        end_tag = stats["huidige rating"]
        # every season says "Huidige rating" (for a past one: its end rating); only the newest is current
        newest = max((season_start_year(x) or 0 for x, _ in page.seasons_available), default=0)
        season.is_current = (season_start_year(active) or 0) >= newest
    if end_tag is not None:
        numbers = _SIGNED_RE.findall(_visible_text(end_tag))
        season.end_rating = parse_dutch_number(numbers[0][1]) if numbers else None
        if len(numbers) > 1:
            change = _signed_number("".join(numbers[1]))
            if not numbers[1][0]:      # no sign: the arrow says which way the rating number went
                icons = " ".join(" ".join(_classes(i)) for i in end_tag.select(".iconify"))
                change = -change if "down" in icons else change
            season.total_change = abs(change)
            season.improved = change < 0 if change else None
    page.season = season
    page.has_padel_summary = bool(stats)
    if season.is_current:
        page.current_rating = season.end_rating

    # --- pages: the list shows 10 matches a page; only the page on screen is in the saved file
    numbers = {}
    for btn in soup.select("button[data-type=page]"):
        n = re.search(r"\d+", btn.get("aria-label") or btn.get_text())
        if n:
            numbers[int(n.group(0))] = btn.get("aria-current") == "page" or btn.get("data-selected") == "true"
    if numbers:
        page.page_count = max(numbers)
        page.page_no = next((n for n, chosen in numbers.items() if chosen), 1)
        page.page_numbers = [page.page_no]

    # --- matches, newest first
    for i, card in enumerate(cards):
        m, tag_team, tag_change = _history_match(card, i, page.owner_name, viewer)
        label = f"{m.date} {m.event_name} {m.round}".strip()
        if len(m.team1) != 2 or len(m.team2) != 2:
            page.skipped.append(f"Skipped (not a doubles match, so not padel): {label}")
            continue
        if m.owner_team is None:
            page.skipped.append(f"Skipped ({page.owner_name} is not in this match): {label}")
            continue
        if no_result_yet(m):
            page.pending.append(label)
            continue
        for p in m.team1 if m.owner_team == 1 else m.team2:
            if p.name.lower() == page.owner_name.lower():
                p.member_no, p.profile_id = page.member_no, p.profile_id or page.profile_id
        if tag_change is not None:
            # the viewer's change; the other team's rating moved the opposite way
            m.reported_change = tag_change if tag_team == m.owner_team else -tag_change
        page.matches.append(m)
    _infer_missing_dates(page)
    _derive_owner_changes(page)
    page.match_list_loaded = bool(page.matches) or season.n_matches == 0
    page.nothing_played = not cards and not season.n_matches
    if not page.match_list_loaded:
        page.errors.append(NO_HISTORY_MATCHES_MESSAGE)
    return page


EXPORT_MARKER = re.compile(r'<meta[^>]+name="padel-app-export"', re.I)


def parse_file(html: str | bytes) -> list[ParsedPage]:
    """Every page in a saved file: one, or one per season for a file made by the app's browser script
    (`padel/browser/save_history.js`), which holds all seasons and all pages of a match history.
    Never raises."""
    raw = _text(html)
    if not EXPORT_MARKER.search(raw):
        return [parse_page(raw)]
    head = raw[:raw.find("<body")] if "<body" in raw else ""      # the page's address is in there
    # cut up as text, one season in memory at a time: a file with 60 players whole took 350 MB
    starts = list(_SECTION_RE.finditer(raw))
    if not starts:
        page = ParsedPage(kind="page", layout="history")
        page.errors.append("This file from the browser script holds no seasons. Run the script again on the "
                           "match history page.")
        return [page]
    pages = []
    for i, start in enumerate(starts):
        sec = _soup(start.group(0)).section
        html_of = raw[start.start():starts[i + 1].start() if i + 1 < len(starts) else len(raw)]
        # a file with several players has each season's own address on its section; "partial": only the
        # newest pages of the season were read, because the rest is already imported
        url = sec.get("data-url") or ""
        own_head = EXPORT_HEAD.format(url=url.replace("--", "")) if _SECTION_URL_RE.match(url) else head
        page = parse_history_page(own_head + "<body>" + html_of + "</body>",
                                  season_label=sec.get("data-season") or "")
        page.partial = sec.get("data-partial") == "1"
        pages.append(page)
    return pages


_SECTION_RE = re.compile(r'<section\b[^>]*\bclass="padel-app-season"[^>]*>', re.I)
EXPORT_HEAD = ('<!-- saved from url={url} --><html><head><meta charset="utf-8">'
               '<meta name="padel-app-export" content="1"></head>')
_SECTION_URL_RE = re.compile(r"https://profiel\.knltb\.nl/[A-Za-z0-9/_?=&.%-]*$")
_EXPORT_NOTE_RE = re.compile(r'<meta[^>]+name="padel-app-note"[^>]+content="([^"]*)"', re.I)


def export_note(html: str | bytes) -> str | None:
    """What the browser script says about its run in a file with several players (who it could not find
    or read, whether it was stopped early), for the Import page."""
    import html as html_lib
    m = _EXPORT_NOTE_RE.search(_text(html)[:20000])
    return _clean(html_lib.unescape(m.group(1)))[:600] or None if m else None


def players_without_matches(pages: list[ParsedPage]) -> list[tuple[str | None, str]]:
    """(profile id, name) of the players in a file from the browser script who were read and have no padel
    matches at all: every season on their page is in the file and empty. Someone stopped halfway is not one."""
    by_player: dict[tuple, list[ParsedPage]] = {}
    for p in pages:
        if p.layout == "history" and p.owner_name:
            by_player.setdefault((p.profile_id, p.owner_name), []).append(p)
    return [who for who, own in by_player.items() if all(p.nothing_played for p in own)
            and len(own) >= max(len(p.seasons_available) for p in own)]


def history_key(page: ParsedPage) -> tuple | None:
    """Pages with the same key are pages of one player's match history in one season (two players of
    one name differ by their profile)."""
    if page.layout != "history" or page.errors or not page.owner_name or not page.season:
        return None
    return page.owner_name.lower(), page.season.label, page.profile_id


def merge_history_pages(parts: list[ParsedPage]) -> ParsedPage:
    """The pages of one player's match history in one season (saved one by one) as one page: matches in
    page order, page 1 (the newest) first, and the owner's changes worked out again over all of them,
    so the newest match of a later page gets its change from the oldest of the page before. A page
    saved twice counts once. The parts are not changed."""
    parts = sorted(parts, key=lambda p: p.page_no)
    merged = copy.deepcopy(parts[0])
    merged.matches, merged.skipped, merged.pending, merged.page_numbers = [], [], [], []
    merged.partial = any(p.partial for p in parts)
    for part in parts:
        if part.page_no in merged.page_numbers:
            continue
        merged.page_numbers.append(part.page_no)
        merged.skipped += part.skipped
        merged.pending += part.pending
        for m in copy.deepcopy(part.matches):
            if m.change_derived:
                m.reported_change, m.change_derived = None, False
            merged.matches.append(m)
    for i, m in enumerate(merged.matches):
        m.list_index = i
    _derive_owner_changes(merged)
    return merged


# ------------------------------------------------------------------ tournament category page
# A saved "event.aspx" page of one tournament category (Toernooi -> Onderdelen -> the category):
# its "Inschrijvingen" table lists every registered team. It is there before the schedule is made.

KNLTB_HOST = "mijnknltb.toernooi.nl"


@dataclass
class CategoryPlayer:
    name: str
    club: str | None = None
    rating: float | None = None
    url: str | None = None          # the player's page inside this tournament (not the rating page)


@dataclass
class CategoryEntry:
    players: list[CategoryPlayer] = field(default_factory=list)
    seed: int | None = None
    status: str | None = None       # "Hoofdschema", "Reservelijst", ...


@dataclass
class PlayedMatch:
    """A padel match on a registered player's MijnKNLTB profile, as seen from that player. No ratings
    (only the player's own Rating tab has them): it only says with and against whom they played when,
    so that they can be found in the database or on profiel.knltb.nl (see metrics.match_roster)."""
    date: date
    partner: list[str] = field(default_factory=list)       # one name (none in a singles match)
    opponents: list[str] = field(default_factory=list)
    members: list[str] = field(default_factory=list)       # the member numbers in the H2H link, any order
    league: bool = False

    def to_json(self) -> dict:
        return {"d": self.date.isoformat(), "p": self.partner, "o": self.opponents, "m": self.members,
                "l": int(self.league)}


@dataclass
class PlayedHistory:
    """What the browser script read of one registered player on MijnKNLTB: their profile's tournament
    and league matches (newest years only). `member_no`: the number in (nearly) every match's H2H link."""
    url: str                                # their page in the tournament (the roster's link)
    name: str = ""
    profile_guid: str | None = None         # mijnknltb.toernooi.nl/player-profile/<guid>
    member_no: str | None = None
    matches: list[PlayedMatch] = field(default_factory=list)


@dataclass
class CategoryPage:
    tournament: str = ""
    category: str = ""
    starts_on: date | None = None
    ends_on: date | None = None
    entries: list[CategoryEntry] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    # from the browser script's file: per registered player (`player_key` of their link) what they played
    played: dict[str, PlayedHistory] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors and bool(self.entries)

    @property
    def players(self) -> list[CategoryPlayer]:
        return [p for e in self.entries for p in e.players]


def _knltb_url(href: str | None) -> str | None:
    """Only a link to MijnKNLTB itself is kept; anything else in a saved file is dropped."""
    if not href:
        return None
    u = urlparse(href.strip())
    return href.strip() if u.scheme == "https" and u.hostname == KNLTB_HOST else None


def _cell_lines(cell: Tag) -> list[str]:
    """The texts of a cell that holds one <p> per player (or just text)."""
    ps = cell.find_all("p")
    return [_clean(p.get_text(" ")) for p in ps] if ps else [_clean(cell.get_text(" "))]


def is_category_page(html: str | bytes) -> bool:
    html = _text(html)
    return re.search(r"<caption[^>]*>\s*Inschrijvingen", html) is not None


def parse_category_page(html: str | bytes) -> CategoryPage:
    """The registered teams of one tournament category. Never raises: problems are in `errors`.

    A file from the browser script (run on the category page) holds the page in `<section
    class="padel-app-category">` and, per registered player, the padel matches on their MijnKNLTB
    profile in a `<section class="padel-app-played">`: those go into `played`."""
    soup = _soup(html)
    root = soup.select_one("section.padel-app-category") or soup
    title = _clean(soup.title.get_text(" ")) if soup.title else ""
    page = _parse_category(root, title)
    for sec in soup.select("section.padel-app-played"):
        history = parse_played(sec)
        if history is not None:
            page.played[player_key(history.url)] = history
    return page


def _parse_category(soup: Tag, title_text: str) -> CategoryPage:
    page = CategoryPage()
    title = soup.select_one("h2.media__title")
    page.tournament = _clean(title.get("title") or title.get_text(" ")) if title else ""
    days = [d for d in (_parse_date(_clean(t.get_text(" "))) for t in soup.find_all("time")) if d]
    if days:
        page.starts_on, page.ends_on = min(days), max(days)

    table = None
    for t in soup.find_all("table"):
        caption = _clean(t.caption.get_text(" ")) if t.caption else ""
        heads = [_clean(th.get_text(" ")).lower() for th in t.select("thead th, thead td")]
        if caption.lower().startswith("inschrijvingen") or "speler" in heads:
            table = t
            break
    if table is None:
        page.errors.append("No 'Inschrijvingen' table found. Save the page of one category of the tournament "
                           "(Toernooi -> Onderdelen -> the category), not the tournament's front page.")
        return page
    # the category name is the heading above the tables ("Padel HD5")
    heading = table.find_previous("h3")
    page.category = re.sub(r"^padel\s+", "", _clean(heading.get_text(" ")), flags=re.I) if heading else ""
    if not page.category and title_text:
        page.category = title_text.rsplit(" - ", 1)[-1]

    heads = [_clean(th.get_text(" ")).lower() for th in table.select("thead th, thead td")]
    col = {name: heads.index(name) for name in ("speler", "club", "rating", "plaatsing") if name in heads}
    if "speler" not in col:
        page.errors.append("The 'Inschrijvingen' table has no 'Speler' column.")
        return page
    for tr in table.select("tbody tr"):
        cells = tr.find_all("td")
        if len(cells) <= col["speler"]:
            continue
        cell = cells[col["speler"]]
        links = cell.find_all("a")
        names = [(_clean(a.get_text(" ")), _knltb_url(a.get("href"))) for a in links] if links else [
            (n, None) for n in _cell_lines(cell)]
        names = [(n, u) for n, u in names if n]
        if not names:
            continue

        def lines(key: str) -> list[str]:
            return _cell_lines(cells[col[key]]) if key in col and len(cells) > col[key] else []

        clubs, ratings, seed = lines("club"), lines("rating"), lines("plaatsing")
        entry = CategoryEntry(status=_clean(cells[0].get_text(" ")) or None if col["speler"] > 0 else None)
        m = re.search(r"\d+", seed[0]) if seed else None
        entry.seed = int(m.group(0)) if m else None
        for i, (name, url) in enumerate(names):
            entry.players.append(CategoryPlayer(
                name=name, url=url, club=(clubs[i] or None) if i < len(clubs) else None,
                rating=parse_dutch_number(ratings[i]) if i < len(ratings) else None))
        page.entries.append(entry)
    if not page.entries:
        page.errors.append("The 'Inschrijvingen' table is empty: nobody has registered yet.")
    return page


_TOURNAMENT_PLAYER_RE = re.compile(rf"/tournament/({_GUID})/player/(\d+)", re.I)


def player_key(url: str | None) -> str:
    """One key for a player's page in a tournament, however the link is written: a saved page has
    `sport/player.aspx?id=<tournament>&player=<n>` (relative on the live page, absolute when saved), which
    the site sends on to `/tournament/<tournament>/player/<n>`. '' for anything else."""
    if not url:
        return ""
    u = urlparse(url.strip())
    m = _TOURNAMENT_PLAYER_RE.search(u.path)
    if m:
        return f"{m.group(1).lower()}:{m.group(2)}"
    if u.path.lower().endswith("player.aspx"):
        qs = {k.lower(): v[0] for k, v in parse_qs(u.query).items() if v}
        if re.fullmatch(_GUID, qs.get("id", "")) and qs.get("player", "").isdigit():
            return f"{qs['id'].lower()}:{qs['player']}"
    return ""


_PLAYER_PROFILE_RE = re.compile(rf"/player-profile/({_GUID})", re.I)
PLAYED_MAX = 200        # matches kept per player: the newest (two years of a busy player)


def parse_played(sec: Tag) -> PlayedHistory | None:
    """One `<section class="padel-app-played">` of the browser script's file: the padel matches on a
    registered player's MijnKNLTB profile. The script only puts padel matches in (`data-sport`); doubles
    with a date and a result are kept. Who the player is in each match: their name, else (a name written
    otherwise) the one member number that is in every match. None without a usable link."""
    url = sec.get("data-player") or ""
    if not player_key(url):
        return None
    name = _clean(sec.get("data-name"))
    m = _PLAYER_PROFILE_RE.search(sec.get("data-profile") or "")
    history = PlayedHistory(url=url, name=name, profile_guid=m.group(1).lower() if m else None)
    parsed = []
    for tag in sec.select("div.match"):
        pm = parse_match(tag)
        if len(pm.team1) != 2 or len(pm.team2) != 2 or pm.date is None or pm.walkover or no_result_yet(pm):
            continue
        parsed.append(pm)
    counts: dict[str, int] = {}
    for pm in parsed:
        for no in {p.member_no for p in pm.players if p.member_no}:
            counts[no] = counts.get(no, 0) + 1
    with_ids = sum(1 for pm in parsed if any(p.member_no for p in pm.players))
    top = sorted(counts.items(), key=lambda kv: -kv[1])
    # in (nearly) every match, and the only one: a fixed partner is in every match too, then it is unclear
    if top and with_ids and top[0][1] >= max(1, 0.8 * with_ids) and (len(top) == 1 or top[1][1] < top[0][1]):
        history.member_no = top[0][0]
    key = name.lower()
    seen = set()
    for pm in parsed:
        side = next((t for t in (pm.team1, pm.team2) if any(p.name.lower() == key for p in t)), None)
        if side is None and history.member_no:     # (the H2H link mostly lists the players in row order)
            side = next((t for t in (pm.team1, pm.team2)
                         if any(p.member_no == history.member_no for p in t)), None)
        if side is None:
            continue
        me = next((p for p in side if p.name.lower() == key), None) or next(
            (p for p in side if p.member_no and p.member_no == history.member_no), side[0])
        other = pm.team2 if side is pm.team1 else pm.team1
        pm_out = PlayedMatch(date=pm.date, partner=[p.name for p in side if p is not me],
                             opponents=[p.name for p in other],
                             members=sorted({p.member_no for p in pm.players if p.member_no}),
                             league=pm.event_type == "league")
        k = (pm_out.date, tuple(sorted(pm_out.partner + pm_out.opponents)))
        if k not in seen:
            seen.add(k)
            history.matches.append(pm_out)
    history.matches.sort(key=lambda x: x.date, reverse=True)
    del history.matches[PLAYED_MAX:]
    return history


# ------------------------------------------------------------------ a group (poule) of a category

@dataclass
class DrawMatch:
    """A match of a group; `team1` / `team2` are places in `DrawPage.teams`."""
    team1: int
    team2: int
    at: str | None = None           # "2026-11-24T18:00", or the day alone; None when not scheduled yet
    winner: int | None = None       # 1 or 2, None when not played yet
    sets: list[tuple[int, int]] = field(default_factory=list)
    round: int | None = None        # 2 for "Ronde 2": the order of play while there are no times


@dataclass
class DrawPage:
    """One group ("Groep C") of a tournament category, from its page on MijnKNLTB. No ratings on it; the
    players are the ones of the category page (`player_key`)."""
    key: str = ""                   # "<tournament>:<number of the draw>"
    name: str = ""                  # "Groep C"
    category: str = ""              # "HD5"
    teams: list[list[tuple[str, str]]] = field(default_factory=list)    # [(player key, name), ...], as in the standings
    matches: list[DrawMatch] = field(default_factory=list)

    @property
    def tournament_id(self) -> str:
        return self.key.split(":")[0]

    def to_json(self) -> dict:
        return {"key": self.key, "name": self.name,
                "teams": [[{"key": k, "name": n} for k, n in t] for t in self.teams],
                "matches": [{"a": m.team1, "b": m.team2, "at": m.at, "winner": m.winner,
                             "sets": [list(x) for x in m.sets], "round": m.round} for m in self.matches]}


_DRAW_RE = re.compile(rf"/tournament/({_GUID})/draw/(\d+)", re.I)
_SEED_RE = re.compile(r"\s*\[[^\]]*\]\s*$")        # "Jan Jansen [3]" in the matches


def parse_draws(html: str | bytes) -> list[DrawPage]:
    """The groups in a file: one from a saved draw page, any number from the browser script's file
    (`<section class="padel-app-draw">`). A knock-out draw gives nothing, nor does any other page."""
    soup = _soup(html)
    roots = soup.select("section.padel-app-draw") or ([] if soup.select_one("section.padel-app-category") else [soup])
    pages = [_parse_draw(r) for r in roots]
    return [p for p in pages if p is not None]


def _draw_team(links) -> list[tuple[str, str]]:
    team = []
    for a in links:
        key = player_key(a.get("href"))
        if key:
            team.append((key, _SEED_RE.sub("", _clean(a.get_text(" ")))))
    return team


def _draw_key(soup: Tag) -> str:
    """"<tournament>:<number of the draw>": from the menu with the draws, else the address the browser script
    noted, else the "Favoriet" button (a category with few groups has links instead of a menu, and a page saved
    by hand has no address in it that every browser writes the same way). '' when there is none."""
    chosen = soup.select_one("option[selected][value*='/draw/' i]")
    m = _DRAW_RE.search((chosen.get("value") if chosen else "") or soup.get("data-url") or "")
    if m:
        return f"{m.group(1).lower()}:{m.group(2)}"
    b = soup.select_one(".page-subhead [data-uldata1][data-uldata2]")
    if b and re.fullmatch(_GUID, b["data-uldata1"], re.I) and b["data-uldata2"].isdigit():
        return f"{b['data-uldata1'].lower()}:{b['data-uldata2']}"
    return ""


def _parse_draw(soup: Tag) -> DrawPage | None:
    key = _draw_key(soup)
    heading = soup.select_one(".page-subhead h4.media__title")
    if not key or heading is None:
        return None
    category, _, name = _clean(heading.get_text(" ")).rpartition(" - ")
    page = DrawPage(key=key, name=name[:60],
                    category=re.sub(r"^padel\s+", "", category, flags=re.I))
    for table in soup.find_all("table"):
        heads = [_clean(th.get_text(" ")).lower() for th in table.select("thead th")]
        if "spelers" in heads and "pt" in heads:
            page.teams = [t for t in (_draw_team(tr.find_all("a")) for tr in table.select("tbody tr")) if t]
            break
    else:
        return None                 # no standings: a knock-out draw
    where = {frozenset(k for k, _ in t): i for i, t in enumerate(page.teams)}
    seen = set()
    for tag in soup.select("div.match"):
        rows = [frozenset(k for k, _ in _draw_team(r.find_all("a"))) for r in tag.select(".match__row")[:2]]
        if len(rows) != 2 or rows[0] not in where or rows[1] not in where or rows[0] == rows[1]:
            continue                # a bye, or a team that is not in the standings
        a, b = where[rows[0]], where[rows[1]]
        if frozenset((a, b)) in seen:
            continue
        seen.add(frozenset((a, b)))
        pm = parse_match(tag)
        clock = re.search(r"\d{4}\s+(\d{1,2}):(\d{2})", _clean(tag.select_one(".match__footer").get_text(" "))
                          if tag.select_one(".match__footer") else "")
        at = pm.date.isoformat() if pm.date else None
        if at and clock:
            at += f"T{int(clock.group(1)):02d}:{clock.group(2)}"
        head = tag.select_one(".match__header")
        rnd = re.search(r"\bronde\s+(\d+)", _clean(head.get_text(" ")) if head else "", re.I)
        page.matches.append(DrawMatch(a, b, at, pm.winner, pm.sets, int(rnd.group(1)) if rnd else None))
    return page if len(page.teams) > 1 else None
