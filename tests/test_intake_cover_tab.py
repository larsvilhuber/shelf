"""Local patch: Intake → Record cover tab (app/routers/music_photo.py)."""

import pytest


@pytest.fixture
def bridge(monkeypatch):
    monkeypatch.setenv("SHELF_COVER_BRIDGE_URL", "http://127.0.0.1:9")


def test_cover_tab_page_shows_both_tabs(editor_client, bridge):
    r = editor_client.get("/intake/cover")
    assert r.status_code == 200
    assert 'data-testid="intake-tabs"' in r.text
    assert 'action="/intake/cover"' in r.text
    assert 'href="/intake"' in r.text


def test_music_page_carries_no_cover_form(editor_client, bridge):
    r = editor_client.get("/music")
    assert r.status_code == 200
    assert "/intake/cover" not in r.text


def test_no_tabs_without_the_bridge(editor_client, monkeypatch):
    monkeypatch.delenv("SHELF_COVER_BRIDGE_URL", raising=False)
    r = editor_client.get("/intake/cover")
    assert 'data-testid="intake-tabs"' not in r.text


def test_form_posts_with_htmx_and_shows_a_wait_line(editor_client, bridge):
    r = editor_client.get("/intake/cover")
    assert 'hx-post="/intake/cover"' in r.text and 'hx-select="#cover-results"' in r.text
    assert 'id="cover-results"' in r.text and 'id="cover-wait"' in r.text
