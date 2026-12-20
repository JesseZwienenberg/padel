"""The idle-tab safeguard of the online version (padel/core/idle.py)."""
from __future__ import annotations

import pytest
from nicegui import Client, ui
from nicegui.testing import user_simulation

from padel.core import idle


def test_minutes_come_from_the_environment(monkeypatch):
    monkeypatch.delenv("IDLE_MINUTES", raising=False)
    assert idle.minutes_from_env() == 0
    monkeypatch.setenv("IDLE_MINUTES", " ")
    assert idle.minutes_from_env() == 0
    monkeypatch.setenv("IDLE_MINUTES", "20")
    assert idle.minutes_from_env() == 20
    monkeypatch.setenv("IDLE_MINUTES", "-3")
    assert idle.minutes_from_env() == 0
    monkeypatch.setenv("IDLE_MINUTES", "soon")
    with pytest.raises(ValueError):
        idle.minutes_from_env()


@pytest.mark.parametrize("value, expected", [
    ("/today/2026-05-01?x=1#top", "/today/2026-05-01?x=1#top"),
    ("/", "/"),
    (None, "/"),
    ("", "/"),
    ("//evil.example", "/"),
    ("https://evil.example", "/"),
    ("/\\evil.example", "/"),
    ("javascript:alert(1)", "/"),
])
def test_only_paths_on_this_site_are_followed(value, expected):
    assert idle.safe_next(value) == expected


def test_paused_page_escapes_the_way_back():
    page = idle.paused_html('/x"><script>alert(1)</script>')
    assert "<script>alert(1)" not in page
    assert 'href="/x&quot;&gt;&lt;script&gt;' in page


def test_script_uses_the_limit():
    assert "var limit = 1200000," in idle.script(20)
    assert "location.reload()" in idle.script(20)


def test_off_when_not_configured(monkeypatch):
    monkeypatch.delenv("IDLE_MINUTES", raising=False)
    before = Client.shared_head_html
    assert idle.install() is False
    assert idle.install(0) is False
    assert Client.shared_head_html == before


async def test_every_page_gets_the_script_and_paused_works():
    async with user_simulation(lambda: ui.label("hello")) as user:
        assert idle.install(20) is True
        assert idle.install(20) is True      # a second call changes nothing

        home = await user.http_client.get("/")
        assert home.status_code == 200
        assert home.text.count("var limit = 1200000,") == 1

        paused = await user.http_client.get("/paused", params={"next": "/today"})
        assert paused.status_code == 200
        assert paused.headers["cache-control"] == "no-store"
        assert 'href="/today"' in paused.text
        assert "_nicegui_ws" not in paused.text     # no live connection on this page

        sneaky = await user.http_client.get("/paused", params={"next": "//evil.example"})
        assert 'href="/"' in sneaky.text
