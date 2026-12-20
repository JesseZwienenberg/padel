"""The way back to the hub, from any page."""
from __future__ import annotations

import pytest
from nicegui import ui
from nicegui.testing import User

from padel import ui as kit
from padel.core import theme


@pytest.fixture()
def empty_db(db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    kit.refresh()
    yield db_url
    kit.refresh()


def test_hub_url_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("HUB_URL", " https://hub.example/ ")
    assert theme.hub_url() == "https://hub.example"
    monkeypatch.delenv("HUB_URL")
    assert theme.hub_url() == ""


def test_hub_script_knows_cloud_run_and_the_local_port():
    js = theme._hub_script("8123")
    assert "run\\.app" in js and "'hub'" in js        # *.run.app: the hub service next door
    assert "':8123/'" in js                            # anywhere else: same host, the hub's port


@pytest.mark.parametrize("url", ["/", "/matches", "/partners", "/settings"])
async def test_every_page_has_a_button_back_to_the_hub(empty_db, user: User, url):
    await user.open(url)
    assert len(user.find(marker="hub-link").elements) == 1


async def test_hub_button_opens_the_hub_url(empty_db, user: User, monkeypatch):
    monkeypatch.setenv("HUB_URL", "https://hub.example")
    opened = []
    monkeypatch.setattr(ui.navigate, "to", lambda target, *a, **k: opened.append(target))
    await user.open("/")
    user.find(marker="hub-link").click()
    assert opened == ["https://hub.example"]


async def test_without_hub_url_the_address_is_worked_out_in_the_browser(empty_db, user: User, monkeypatch):
    monkeypatch.delenv("HUB_URL", raising=False)
    monkeypatch.delenv("HUB_PORT", raising=False)
    ran = []
    monkeypatch.setattr(ui, "run_javascript", lambda code, *a, **k: ran.append(code))
    await user.open("/")
    user.find(marker="hub-link").click()
    assert ran == [theme._hub_script("8000")]
