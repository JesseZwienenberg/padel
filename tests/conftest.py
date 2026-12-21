import importlib
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
FIXTURE = ROOT / "tests" / "fixtures" / "made_up_rating_2025-2026.html"
# Milan ten Winterkoning's page: has a retirement ("Opgave") and a walkover
FIXTURE_RETIRED = ROOT / "tests" / "fixtures" / "made_up_rating_retired.html"

# Never touch the real data folder from a test run.
os.environ.setdefault("PADEL_DATA", str(ROOT / ".pytest_cache" / "padel-data"))

# The logic tests predate the `padel` package and import the modules by their
# old top-level names (`import parser`, `import db`, ...). Alias them so those
# test files stay exactly as they were. New tests should import from `padel`.
for _name in ("parser", "rating", "db", "importer", "metrics"):
    sys.modules[_name] = importlib.import_module(f"padel.{_name}")


@pytest.fixture(scope="session")
def html() -> bytes:
    return FIXTURE.read_bytes()


@pytest.fixture(scope="session")
def page(html):
    from padel import parser
    return parser.parse_page(html)


@pytest.fixture()
def db_url(tmp_path):
    return f"sqlite:///{tmp_path / 'test.db'}"


@pytest.fixture(scope="session")
def retired_page():
    from padel import parser
    return parser.parse_page(FIXTURE_RETIRED.read_bytes())


FIXTURE_LATE_ROUND = ROOT / "tests" / "fixtures" / "made_up_rating_late_round.html"     # a league round played late
FIXTURE_NO_DATE = ROOT / "tests" / "fixtures" / "made_up_rating_no_date.html"        # two matches without a date


@pytest.fixture(scope="session")
def late_round_page():
    return sys.modules["parser"].parse_page(FIXTURE_LATE_ROUND.read_bytes())


@pytest.fixture(scope="session")
def no_date_page():
    return sys.modules["parser"].parse_page(FIXTURE_NO_DATE.read_bytes())


# The match history page of profiel.knltb.nl (replaced the Rating tab in December 2026), saved by Daan
# ("me") from Olaf Goudvink's profile: rating changes only next to Daan, a walkover and a match not rated
# yet. All pages here are real ones with made-up players (scripts/anonymise_page.py).
FIXTURE_HISTORY = ROOT / "tests" / "fixtures" / "made_up_history_2026-2027.html"


@pytest.fixture(scope="session")
def history_html() -> bytes:
    return FIXTURE_HISTORY.read_bytes()


@pytest.fixture(scope="session")
def history_page(history_html):
    from padel import parser
    return parser.parse_page(history_html)


# Daan's own match history page (no name or member number line), page 1 of 2: 10 of 13 matches,
# league matches with their own rating, every change shown (none shown = 0).
FIXTURE_OWN_HISTORY = ROOT / "tests" / "fixtures" / "made_up_history_own_page1.html"


@pytest.fixture(scope="session")
def own_history_html() -> bytes:
    return FIXTURE_OWN_HISTORY.read_bytes()


@pytest.fixture(scope="session")
def own_history_page(own_history_html):
    from padel import parser
    return parser.parse_page(own_history_html)


@pytest.fixture(scope="session")
def category_page():
    """A saved tournament category page: 17 registered teams, schedule already made."""
    return sys.modules["parser"].parse_category_page(
        (FIXTURE.parent / "made_up_category_hd5.html").read_bytes())


# ------------------------------------------------------------------ the browser script's file

def main_of(html: bytes) -> str:
    """The <main> of a saved page without the page numbers, as the browser script copies it."""
    text = html.decode("utf-8")
    main = text[text.index("<main"):text.index("</main>") + len("</main>")]
    return re.sub(r'<nav data-slot="root".*?</nav>', "", main, flags=re.S)


def export_file(url: str, seasons: list[tuple[str, str]]) -> str:
    """A file as `padel/browser/save_history.js` writes it: one <section> per season."""
    head = (f'<!DOCTYPE html>\n<!-- saved from url={url} -->\n<html><head><meta charset="utf-8">'
            f'<meta name="padel-app-export" content="1"><link rel="canonical" href="{url.split("?")[0]}">'
            '<title>Wedstrijdgeschiedenis | KNLTB</title></head><body>')
    return head + "\n".join(f'<section class="padel-app-season" data-season="{label}">{main}</section>'
                            for label, main in seasons) + "</body></html>"


def without_result(history_html: bytes) -> str:
    """The fixture with its newest match as KNLTB lists it before processing it: no score, no winner."""
    from bs4 import BeautifulSoup
    from padel import parser
    soup = BeautifulSoup(history_html, "html.parser")
    card = parser._history_cards(soup)[0]
    for ol in card.find_all("ol")[:2]:
        ol["class"] = [c for c in ol.get("class", []) if c != "font-bold"]
        for li in ol.find_all("li", recursive=False):
            for text in li.find_all(string=True, recursive=False):
                text.replace_with("")
    return str(soup)


def as_mhtml(html: bytes, encoding: str = "binary") -> bytes:
    """A page saved as one file (.mht / .mhtml, as Chromium browsers save it): a MIME archive whose first
    part is the page, stored as is, quoted-printable or base64, followed by its styles."""
    import base64
    import quopri
    body = {"binary": html, "quoted-printable": quopri.encodestring(html),
            "base64": base64.encodebytes(html)}[encoding]
    b = b"----MultipartBoundary--made-up----"
    return (b"From: <Saved by Blink>\r\nSubject: made up\r\nMIME-Version: 1.0\r\n"
            b"Content-Type: multipart/related;\r\n\ttype=\"text/html\";\r\n\tboundary=\"" + b + b"\"\r\n\r\n\r\n"
            b"--" + b + b"\r\nContent-Type: text/html\r\nContent-Transfer-Encoding: " + encoding.encode()
            + b"\r\nContent-Location: https://example.test/page\r\n\r\n" + body + b"\r\n\r\n"
            b"--" + b + b"\r\nContent-Type: text/css\r\nContent-Transfer-Encoding: binary\r\n\r\nbody{}\r\n\r\n"
            b"--" + b + b"--\r\n")
