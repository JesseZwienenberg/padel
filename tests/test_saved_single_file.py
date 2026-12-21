"""Pages saved as one file (.mht / .mhtml: Chrome's "Webpage, Single File", a phone browser's "save page")
read the same as the .html of the same page."""
import pytest

from conftest import FIXTURE, as_mhtml
from padel import parser

ENCODINGS = ["binary", "quoted-printable", "base64"]


@pytest.mark.parametrize("encoding", ENCODINGS)
def test_category_page_saved_as_one_file(encoding):
    html = (FIXTURE.parent / "made_up_category_hd5.html").read_bytes()
    plain, single = parser.parse_category_page(html), parser.parse_category_page(as_mhtml(html, encoding))
    assert parser.is_category_page(as_mhtml(html, encoding))
    assert single.ok and single.entries == plain.entries
    assert (single.tournament, single.category, single.starts_on) == (plain.tournament, plain.category, plain.starts_on)


@pytest.mark.parametrize("encoding", ENCODINGS)
def test_match_history_saved_as_one_file(encoding):
    html = (FIXTURE.parent / "made_up_history_2026-2027.html").read_bytes()
    [plain], [single] = parser.parse_file(html), parser.parse_file(as_mhtml(html, encoding))
    assert single.ok and single.layout == "history"
    assert [(m.date, m.sets, m.winner) for m in single.matches] == [(m.date, m.sets, m.winner) for m in plain.matches]


def test_html_page_is_left_alone():
    html = (FIXTURE.parent / "made_up_history_2026-2027.html").read_bytes()
    assert parser._text(html) == html.decode("utf-8")
