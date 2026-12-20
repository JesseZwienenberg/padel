"""Turn saved MijnKNLTB pages into test fixtures without real people.

    python scripts/anonymise_page.py saved1.html saved2.html

A saved page may never go into this repository as it is: it names other players, with their member numbers
and ratings. This script writes `tests/fixtures/made_up_<n>.html` for every page it gets (rename them, but
keep the `made_up_` prefix: git ignores every other .html file). What it does:

* Only the part of the page that the app reads is kept: no menus, scripts, photos or details of who was
  logged in.
* Players, member numbers, profile ids, tournaments, clubs, venues and links become made-up ones. Pages
  given together stay consistent: the same player gets the same made-up name on all of them.
* Ratings change too. Match results are public, so with real ratings somebody could still work out who is
  who and read their rating here. Every player's ratings move by one amount of their own, chosen so that
  the difference between the two teams stays the same in every match. So a rating still develops the way it
  did, and the rating changes are the real ones: these pages still test the formula against KNLTB's numbers.

Kept as they are: dates, scores, categories and rating changes. At the end the script reads the new pages
back, compares them with the old ones and stops when a real name or number is left. Look through the
result yourself too before you commit it.

`--names names.json` says what something must become ({"people": {"real": "made up"}, "places": {...}}).
`--save-names names.json` writes down what was chosen, to reuse next time. Keep that file out of git (the
`data/` folder is ignored): it says who is who.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from itertools import count
from pathlib import Path

import numpy as np
from bs4 import BeautifulSoup, Comment, NavigableString, Tag
from bs4.formatter import HTMLFormatter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from padel import genders, parser  # noqa: E402

PREFIX = "made_up_"
MEMBER_PREFIX = "99"                            # made-up member numbers: 99000001, 99000002, ...
PROFILE_PREFIX = "003FAKE"                      # made-up profile ids: 003FAKE00000001AAA
GUID_TAIL = "-0000-4000-8000-000000000000"      # made-up guids: 00000001-0000-4000-8000-000000000000
LEAST, MOST, TOP = 1000, 7000, 99000            # ratings move up by 0.1 to 0.7, and never past 9.9

MEN = """Daan Sem Luuk Milan Thijs Jurre Bram Gijs Tijn Stijn Ruben Sven Olaf Pepijn Joris Wout Koen Siebe Hidde
Mats Jelle Abel Boaz Ties Cas Lars Niek Roan Teunis Fedde""".split()
WOMEN = """Noor Lotte Fenna Sanne Lieke Roos Isa Evi Maud Femke Jette Puck Veerle Silke Merel Hanna Linde Mila
Tess Floor""".split()
ACCENTS = ["Zoë", "René", "Björn", "Noëlle", "Céline", "Joël", "Loïs"]
LAST = """Duinroos Roodborst Boomklever Winterkoning Sneeuwklok Klaproos Korenbloem Goudvink IJsvogel Zilverreiger
Merelveld Braamstruik Lavendel Zonnedauw Wintergroen Paardenbloem Vingerhoed Vuurdoorn Kruisbek Kwikstaart Grasmus
Zwartkop Tapuit Wielewaal Wulpenveld Kievitshoek Lepelaar Rietgors Waterlelie Dotterbloem Speenkruid Madelief
Boterbloem Kamperfoelie Hondsroos Meidoorn Sleedoorn Hazelaar Vlierbes Bosbes Veenbes Kastanje Beukenoot Eikelboom
Dennenappel Wilgenkat Elzenprop Lijsterbes Rozemarijn Citroenkruid Zilverschoon Duizendblad Herfsttijloos
Ooievaarsbek Akelei Monnikskap Nachtegaal Groenling Appelvink Barmsijs""".split()
LAST_ACCENT = "Vlinderić"                       # a letter outside Latin-1, as real names have
PARTICLES = {"van", "de", "den", "der", "ten", "ter", "te", "het", "op", "oude", "klein", "groot"}
PLACES = """Eikenrode Zilverdam Duinhaven Merelstad Wilgenoord Klaverhoek Sterrenberg Rietmeer Vossenburg Hazelveld
Lindenoever Beverwaard Kraanvoort Zonnewolde Maanschoten Distelbroek Vlinderloo Houtduinen Schelpwijk Bramenes
Heidelaer Kersenbeek Notendaal Appelgouw Pluimkerk Torenveen Molenzicht Wolkenrade Dauwsum Spechthorst""".split()

RATING = re.compile(r"\d+,\d{4}")
# every kind of number that points at somebody, in one go: a made-up one must not be replaced again
NUMBERS = re.compile(r"""(?P<guid>[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12})
    | (?<![0-9a-fA-F])(?P<hex>[0-9a-f]{32})(?![0-9a-fA-F])
    | (?<=/profiel/)(?P<profile>[A-Za-z0-9]{15,18})(?![A-Za-z0-9])
    | (?<=player[/=])(?P<number>\d+)
    | (?<![\dA-Za-z])(?P<member>\d{8})(?![\dA-Za-z])""", re.X)
MAKE = {"guid": lambda n: f"{n:08d}{GUID_TAIL}", "hex": lambda n: f"{n:032d}", "number": str,
        "profile": lambda n: f"{PROFILE_PREFIX}{n:08d}AAA", "member": lambda n: f"{MEMBER_PREFIX}{n:06d}"}
# the same for everybody: the kinds of rating (singles, doubles, padel) and the KNLTB itself
PUBLIC_GUIDS = {"9c3976b2-15cb-434d-a613-65f9bac9f9c1", "55d9ce5f-ff55-4f1f-99dc-bc1469c41544",
                "630bae5f-36fe-42ea-a2e5-999630abfeb8"}
PUBLIC_HEX = {g.replace("-", "") for g in PUBLIC_GUIDS}
GENERIC_PLACES = {"KNLTB Spelerspas", "KNLTB Toernooipas", "Padel"}


class SameOrder(HTMLFormatter):
    """Writes attributes in the order of the page (BeautifulSoup sorts them otherwise)."""

    def attributes(self, tag):
        return list(tag.attrs.items())


def text_of(tag: Tag) -> str:
    return tag.decode(formatter=SameOrder())


def units(text: str) -> int:
    """'(5,7310)' -> 57310: ratings are handled in whole ten-thousandths."""
    return int(RATING.search(text).group(0).replace(",", ""))


def set_rating(text: NavigableString, value: int) -> None:
    """Put another rating in a piece of text, and leave the rest of it alone."""
    text.replace_with(NavigableString(RATING.sub(f"{value // 10000},{value % 10000:04d}", str(text), count=1)))


# ------------------------------------------------------------------ the part of the page the app reads

def strip_page(raw: str) -> BeautifulSoup:
    """The saved page without everything the parser does not look at."""
    soup = BeautifulSoup(raw, "html.parser")
    if parser.is_history_page(raw):
        title, head, content = "Wedstrijdgeschiedenis | KNLTB", None, soup.find("main")
    elif parser.is_category_page(raw):
        title = soup.title.get_text().strip() if soup.title else "MijnKNLTB"
        head, content = soup.select_one(".page-head .media"), soup.find(id="content")
    else:
        title, head, content = "MijnKNLTB", soup.select_one(".page-head .media"), soup.find(id="page_content_profile")
    if content is None:
        raise SystemExit("This is not a MijnKNLTB page the app can read.")
    url = re.search(r"saved from url=\(\d+\)(\S+)", raw)
    out = BeautifulSoup("\n".join([
        "<!DOCTYPE html>", f"<!-- saved from url=({len(url.group(1)):04d}){url.group(1)} -->" if url else "",
        f'<html lang="nl-NL"><head><meta charset="utf-8"><title>{title}</title></head><body>',
        f'<div class="page-head">{text_of(head)}</div>' if head is not None else "", text_of(content),
        "</body></html>"]), "html.parser")
    for tag in out.select("script, style, link, iframe, input, .media__icons, .media__aside, .media__img img"):
        tag.decompose()
    for tag in out.select("[style*='url(']"):               # somebody's photo
        del tag["style"]
    for c in out.find_all(string=lambda s: isinstance(s, Comment)):
        if re.search(r"\w", c) and "saved from url" not in c and not c.strip().startswith("v-if"):
            c.extract()
    return out


# ------------------------------------------------------------------ the matches on it

# one match: per team the players, each with the piece of text that holds the rating (None without one)
Teams = list[list[tuple[str, "NavigableString | None"]]]


def matches_on(soup: BeautifulSoup) -> list[Teams]:
    """The players and ratings of every match, newest first. On both kinds of page."""
    found = []
    for tag in soup.select("div.match"):                    # the old Rating tab
        teams = []
        for row in tag.select(".match__row")[:2]:
            teams.append([])
            for v in row.select(".match__row-title-value"):
                aside = v.select_one(".match__row-title-aside")
                teams[-1].append((parser._clean((v.select_one(".nav-link__value") or v).get_text()),
                                  aside.find(string=RATING) if aside else None))
        found.append(teams)
    for card in parser._history_cards(soup):                # the match history page
        teams = [[], []]
        for n, li in parser._player_items(card):
            teams[n - 1].append((parser._history_player(li)[0].name, li.find(string=RATING)))
        found.append(teams)
    return found


def is_rated(teams: Teams) -> bool:
    return all(len(t) == 2 for t in teams) and all(text is not None for t in teams for _, text in t)


def rating_moves(matches: list[Teams], names: set[str], chosen: dict[str, float], rng: random.Random) -> dict[str, int]:
    """{player: how far all their ratings move, in ten-thousandths}.

    In every match both teams have to move equally far, so that the difference between them (what the
    formula works with) stays the same. `fits` turns any amounts into the nearest ones that do so; amounts
    that come out too small or too big are put back inside the limits, and it is tried again. That ends
    well, because everybody moves the same way: the same amount for everybody would already do."""
    people = sorted(names)
    at = {n: i for i, n in enumerate(people)}
    highest = {n: max([units(t) for teams in matches for team in teams for x, t in team if x == n and t] or [0])
               for n in people}
    least, most = np.full(len(people), LEAST), np.array([min(MOST, TOP - highest[n]) for n in people])
    rules, totals = [], []                                  # rules @ amounts == totals
    for one, two in sorted({tuple(sorted(tuple(sorted(n for n, _ in t)) for t in m)) for m in matches if is_rated(m)}):
        rules.append(sum(np.eye(len(people))[at[n]] for n in one) - sum(np.eye(len(people))[at[n]] for n in two))
        totals.append(0.0)
    for n in set(chosen) & names:
        rules.append(np.eye(len(people))[at[n]])
        totals.append(chosen[n] * 10000)
    if not rules:
        rules, totals = [np.zeros(len(people))], [0.0]
    inverse = np.linalg.pinv(np.array(rules), rcond=1e-9)   # many rules say the same: those count as zero
    start, fits = inverse @ np.array(totals), np.eye(len(people)) - inverse @ np.array(rules)
    want = np.array([rng.uniform(x, y) for x, y in zip(least, most)])
    for _ in range(5000):
        move = start + fits @ want
        if (move >= least).all() and (move <= most).all():
            return {n: int(round(move[i])) for n, i in at.items()}
        want = np.clip(move, least * 1.2, most * 0.95)
    raise SystemExit("No ratings found that fit every match. Try again, or with fewer pages at once.")


# ------------------------------------------------------------------ making things up

class MadeUp:
    """What every real name, number and place becomes. The same real one always gives the same made-up one."""

    def __init__(self, chosen: dict, rng: random.Random) -> None:
        self.rng = rng
        self.people: dict[str, str] = dict(chosen.get("people", {}))
        self.places: dict[str, str] = dict(chosen.get("places", {}))
        self.ids: dict[str, dict[str, str]] = {kind: {} for kind in MAKE}
        places = PLACES + [f"{p}-{part}" for part in ("Noord", "Oost", "Zuid", "West") for p in PLACES]
        self._free_places = [p for p in places if not any(p in v for v in self.places.values())]

    def add_people(self, names: set[str], sexes: dict[str, str]) -> None:
        taken = {n.lower() for n in self.people.values()} | {n.lower() for n in names}
        real_words = {w.lower() for n in names for w in re.findall(r"\w+", n)}
        lasts = [w for w in LAST if w.lower() not in real_words] or LAST        # a real Kastanje must not stay one
        for name in sorted(names - set(self.people)):
            first, *middle = name.split()
            last = middle.pop() if middle else ""
            firsts = {"M": MEN, "F": WOMEN}.get(sexes.get(name), MEN + WOMEN) if first.isascii() else ACCENTS
            new = name
            while new.lower() in taken:
                family = self.rng.choice(lasts) if last.isascii() else LAST_ACCENT
                if "-" in last:
                    family += "-" + self.rng.choice(lasts)
                if last[:1].islower():
                    family = family[:1].lower() + family[1:]
                new = " ".join([self.rng.choice(firsts), *(w for w in middle if w.lower() in PARTICLES), family])
            taken.add(new.lower())
            self.people[name] = new

    def add_place(self, real: str, kind: str) -> str:
        """A made-up name for a tournament ('event'), national competition ('league'), team, venue or club."""
        if real in self.places or not re.search(r"[A-Za-z]{2}", real) or real in GENERIC_PLACES:
            return self.places.get(real, real)
        if kind == "league":            # "<sponsor> najaar Padel 2026" -> "Najaarscompetitie Padel 2026"
            season = re.search(r"voorjaar|zomer|najaar|winter", real, re.I)
            year = re.search(r"\d{4}(/\d{4})?", real)
            season = season.group(0).capitalize() if season else "Padel"
            new = f"{season}{'s' if season.endswith('jaar') else ''}competitie Padel {year.group(0) if year else ''}".strip()
        else:
            if not self._free_places:
                raise SystemExit("Out of made-up places: add some to PLACES.")
            place = self._free_places.pop(0)
            new = {"event": f"{place} Open Padeltoernooi", "team": place.upper(), "venue": f"Padelhal {place}",
                   "club": f"T.V. {place}"}[kind]
        self.places[real] = new
        return new

    def add_places_of(self, page: parser.ParsedPage, soup: BeautifulSoup) -> None:
        for m in page.matches:
            self.add_place(m.event_name, "league" if m.event_type == "league" else "event")
            for team in filter(None, (m.team1_name, m.team2_name)):
                club = re.sub(r"\s+\d+$", "", team)
                self.places.setdefault(team, team.replace(club, self.add_place(club, "team")))
            for part in re.split(r",\s(?=Baan|\d)| - ", m.location or ""):
                if not re.match(r"(Padel\s?)?(baan|padel)?\s?\d|Padel$", part, re.I):
                    self.add_place(part, "venue")
        for small in soup.select(".media__subheading .nav-link__value"):
            for part in parser._clean(small.get_text()).split(" | "):
                if not re.match(r"\d", part):
                    self.add_place(part, "club")

    def numbers(self, text: str) -> str:
        """The text with every number that points at somebody (member, profile, link) replaced."""
        def new(m: re.Match) -> str:
            kind, real = m.lastgroup, m.group(0)
            real = real.lower() if kind == "guid" else real
            if real in PUBLIC_GUIDS or real in PUBLIC_HEX:
                return m.group(0)
            box = self.ids[kind]
            return box.setdefault(real, MAKE[kind](len(box) + 1))
        return NUMBERS.sub(new, text)

    def text(self, text: str) -> str:
        """The text with every name, place and number replaced."""
        words, clean = self.people | self.places, parser._clean(text)
        if clean in words:
            return text.replace(text.strip(), words[clean])
        text = re.sub(r"(?<=Afdeling )\d+", lambda m: str(1 + (int(m.group(0)) * 37 + 11) % 90), text)
        for real in sorted((w for w in words if len(w) > 4 and w in text), key=len, reverse=True):
            text = text.replace(real, words[real])
        return self.numbers(text)


# ------------------------------------------------------------------ rewriting a page

def move_header(soup: BeautifulSoup, by: int, first: int | None) -> None:
    """The owner's ratings in the summary move along. A whole start rating (9,0000) is where the KNLTB lets
    new players start: it stays, unless the owner's `first` match has it too."""
    for duo in soup.select("span.tag-duo"):
        for text in duo.find_all(string=RATING):
            padel = (duo.get("title") or "").lower().startswith("padel")
            set_rating(text, units(text) + by if padel else 80000)          # tennis: just a number
    panel = soup.find(id=parser.PADEL_PANEL_ID)
    for card in soup.select("div.module--card") if panel else []:           # the tennis part of the old page
        if panel not in card.descendants:
            for text in card.find_all(string=RATING):
                set_rating(text, 80000)
    stats = parser._stats(panel.select_one("div.accordion")) if panel else parser._history_stats(soup)
    start_end = []
    for key in ("startrating", "eindrating", "huidige rating"):
        if key in stats:
            text = stats[key].find(string=RATING)           # the first one; a change can come after it
            old = units(text)
            start_end.append(old + (by if old % 10000 or old == first else 0))
            set_rating(text, start_end[-1])
            aside = stats[key].select_one(".stats__value-aside")            # the old page: start minus end
            if aside is not None and len(start_end) == 2:
                set_rating(aside.find(string=RATING), abs(start_end[0] - start_end[1]))


def rewrite(soup: BeautifulSoup, matches: list[Teams], fake: MadeUp, moves: dict[str, int], owner: str | None) -> None:
    rated = [(n, text) for teams in matches for team in teams for n, text in team if text is not None]
    if owner:
        own = [units(text) for n, text in rated if n == owner]
        move_header(soup, moves[owner], own[-1] if own else None)
    for row in soup.select("table tbody tr"):               # a tournament category page: one row per team
        rated += zip((parser._clean(a.get_text()) for a in row.find_all("a")), row.find_all(string=RATING))
    for name, text in rated:
        set_rating(text, units(text) + moves[name])
    for text in soup.find_all(string=True):
        new = fake.numbers(str(text)) if isinstance(text, Comment) else fake.text(str(text))
        if new != str(text):
            text.replace_with(type(text)(new))
    for tag in soup.find_all(True):
        for a, v in list(tag.attrs.items()):
            if isinstance(v, str):
                tag[a] = fake.text(v) if a in ("title", "alt", "aria-label") else fake.numbers(v)
    for icon in soup.select(".profile-icon__abbr"):         # the owner's initials
        icon.string = "".join(w[0] for w in fake.people.get(owner, "X X").split() if w[0].isupper())[:2]


def anonymise(raws: list[str], chosen: dict | None = None, seed: int | None = None) -> tuple[list[str], MadeUp]:
    """The pages with made-up people, and what was made up."""
    chosen = chosen or {}
    rng = random.SystemRandom() if seed is None else random.Random(seed)
    fake = MadeUp(chosen, rng)
    soups = [strip_page(raw) for raw in raws]
    matches = [matches_on(s) for s in soups]
    names, sexes, owners = set(), {}, []
    for raw, soup, found in zip(raws, soups, matches):
        page = parser.parse_page(text_of(soup))
        players = [(p.name, genders.draw_category(m.draw, m.event_name)) for m in page.matches for p in m.players]
        if parser.is_category_page(raw):
            category = parser.parse_category_page(raw)
            players += [(p.name, genders.draw_category(category.category)) for p in category.players]
            fake.add_place(category.tournament, "event")
            for club in sorted({p.club for p in category.players if p.club}):
                fake.add_place(club, "club")
            page.owner_name = None                          # what looks like one is the tournament
        fake.add_places_of(page, soup)
        owners.append(page.owner_name)
        names |= {n for n, _ in players} | {n for teams in found for team in teams for n, _ in team}
        names |= {page.owner_name} - {None}
        sexes |= {n: sex for n, sex in players if sex in ("M", "F")}
    fake.add_people(names, sexes)
    moves = rating_moves([teams for found in matches for teams in found], names, chosen.get("moves", {}), rng)
    for soup, found, owner in zip(soups, matches, owners):
        rewrite(soup, found, fake, moves, owner)
    results = [text_of(s) for s in soups]
    problems = [p for raw, new in zip(raws, results) for p in differences(raw, new)] + left_over(results, fake)
    if problems:
        raise SystemExit("Nothing written, something went wrong:\n  " + "\n  ".join(problems[:20]))
    return results, fake


# ------------------------------------------------------------------ checking the result

def differences(raw: str, new: str) -> list[str]:
    """What the app reads differently on the new page, apart from the names, places and ratings."""
    if parser.is_category_page(raw):
        a, b = ([(e.seed, e.status, len(e.players)) for e in parser.parse_category_page(x).entries] for x in (raw, new))
        return [] if a and a == b else ["the category page no longer has the same teams"]
    a, b = parser.parse_page(raw), parser.parse_page(new)
    out = [] if (len(a.matches), a.errors, a.level) == (len(b.matches), b.errors, b.level) else ["other matches or errors"]
    for x, y in zip(a.matches, b.matches):
        for what in ("date", "sets", "winner", "reported_change", "round", "match_code", "event_type", "walkover",
                     "retired_team", "owner_team", "duration_min", "change_derived", "ids_reordered"):
            was, now = getattr(x, what), getattr(y, what)
            rounding = 1.5e-4 if what == "reported_change" and x.change_derived else 0      # out of two ratings
            if was != now and not (rounding and was is not None and now is not None and abs(was - now) < rounding):
                out.append(f"match {x.list_index}: {what} is {now}, was {was}")
        if all(p.rating is not None for p in x.players):
            gaps = [sum(p.rating for p in m.team1) - sum(p.rating for p in m.team2) for m in (x, y)]
            if abs(gaps[0] - gaps[1]) > 2.5e-4:             # four ratings, each rounded to 4 decimals
                out.append(f"match {x.list_index}: the difference between the teams changed")
    return out


def left_over(results: list[str], fake: MadeUp) -> list[str]:
    """Real names, places and numbers that are still in the new pages."""
    html = "\n".join(results)
    text = (html + BeautifulSoup(html, "html.parser").get_text(" ")).lower()
    out = [f"a person is still there ({len(n)} letters)" for n, new in fake.people.items() if n != new and n.lower() in text]
    out += [f"a place is still there: {p}" for p, new in fake.places.items()
            if p != new and len(p) > 4 and re.search(rf"(?<!\w){re.escape(p.lower())}(?!\w)", text)]
    return out + [f"a real {kind} is still there" for kind, box in fake.ids.items() if kind != "number"
                  for real, new in box.items() if real != new and real.lower() in text]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Turn saved MijnKNLTB pages into test fixtures without real people.")
    ap.add_argument("pages", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "tests" / "fixtures")
    ap.add_argument("--names", type=Path, help="what certain names must become (JSON, see above)")
    ap.add_argument("--save-names", type=Path, help="write down who became who (keep it out of git)")
    args = ap.parse_args(argv)
    chosen = json.loads(args.names.read_text(encoding="utf-8")) if args.names else {}
    results, fake = anonymise([p.read_text(encoding="utf-8", errors="replace") for p in args.pages], chosen)
    for page, text in zip(args.pages, results):
        name = chosen.get("files", {}).get(page.name)
        target = args.out / name if name else next(
            f for f in (args.out / f"{PREFIX}{n}.html" for n in count(1)) if not f.exists())
        target.write_text(text, encoding="utf-8")
        print(f"{page.name} -> {target.name}")
    if args.save_names:
        args.save_names.write_text(json.dumps({"people": fake.people, "places": fake.places}, ensure_ascii=False,
                                              indent=1), encoding="utf-8")
    print("Look through the new files before you commit them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
