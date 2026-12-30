"""Settings -> Desktop orb: the floating orb's look, kept on the PC for the desktop app.

With nothing saved it must look exactly as before."""

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron import desktop_orb as o
from ultron.server import ultron_brain as b


@pytest.fixture
def saved(tmp_path, monkeypatch):
    path = tmp_path / "cfg" / "desktop_orb.json"
    monkeypatch.setattr(o, "style_file", lambda: path)
    return path


@pytest.fixture
def web(saved, monkeypatch):
    calls = []
    monkeypatch.setattr(b, "_check", lambda *a, **k: calls.append(k))
    app = FastAPI()
    app.include_router(b.ultron_router)
    client = TestClient(app)
    client.checks = calls
    return client


def test_the_default_is_todays_orb(saved):
    d = pytest.importorskip("ultron.ultron_desktop")
    style = o.load_style()
    assert style == o.DEFAULTS
    # The values Widget had hard-coded before this setting existed.
    assert o.label_text(style) == "ULTRON"
    assert o.label_colour(style) == "#ff3b2e"
    assert o.orb_size(style) == 96 == d.Widget.SIZE
    assert style["idle_opacity"] / 100 == d.Widget.ALPHA["idle"] == 0.9
    assert o.tint_of(style) is None  # the red orb frames are used untouched


def test_untinted_frames_are_the_original_frames():
    d = pytest.importorskip("ultron.ultron_desktop")
    pytest.importorskip("PIL")
    a = d.orb_frames("idle", 48)
    c = d.orb_frames("idle", 48, None)
    assert [f.tobytes() for f in a] == [f.tobytes() for f in c]


def test_saved_then_read_back(web, saved):
    assert web.get("/v1/ultron/desktop-orb").json() == o.DEFAULTS
    got = web.post(
        "/v1/ultron/desktop-orb",
        json={
            "size": "large",
            "tint": "accent",
            "idle_opacity": 60,
            "accent": "#3F8CFF",
        },
    ).json()
    assert (got["size"], got["tint"], got["idle_opacity"], got["accent"]) == (
        "large",
        "accent",
        60,
        "#3f8cff",
    )
    assert web.get("/v1/ultron/desktop-orb").json()["size"] == "large"
    assert {
        "json_body": True
    } in web.checks  # the same guard as the other settings routes


@pytest.mark.parametrize(
    "bad",
    [
        {"size": "huge"},
        {"accent": "red"},
        {"accent": "#12345"},
        {"idle_opacity": 5},
        {"label": "maybe"},
    ],
)
def test_bad_values_are_refused(web, saved, bad):
    assert web.post("/v1/ultron/desktop-orb", json=bad).status_code == 422
    assert not saved.exists()


def test_a_broken_file_falls_back(saved):
    saved.parent.mkdir(parents=True)
    for text in (
        "not json",
        "[1]",
        json.dumps(
            {"size": "huge", "label": 3, "idle_opacity": True, "accent": "#zzzzzz"}
        ),
    ):
        saved.write_text(text, encoding="utf-8")
        assert o.load_style() == o.DEFAULTS


def test_labels():
    s = dict(o.DEFAULTS)
    assert (
        o.label_text({**s, "label_style": "dotted"})
        == "U\u00b7L\u00b7T\u00b7R\u00b7O\u00b7N"
    )
    assert o.label_text({**s, "label_style": "plain"}) == "Ultron"
    assert o.label_text({**s, "label": "off"}) == ""
    assert (
        o.label_colour({**s, "label_color": "accent", "accent": "#3f8cff"}) == "#3f8cff"
    )


def test_tint_keeps_shape_and_changes_hue():
    d = pytest.importorskip("ultron.ultron_desktop")
    pytest.importorskip("PIL")
    from PIL import Image

    red = Image.new("RGBA", (4, 4), (220, 30, 30, 200))
    blue = d.tint_frame(red, "#3f8cff")
    r, g, bl, a = blue.getpixel((1, 1))
    assert a == 200 and bl > r


def test_a_bigger_orb_stays_on_screen():
    # The default corner on a 1920x1080 screen: 96 px orb at sw - 96 - 24 = 1800.
    desk = (0, 0, 1920, 1080)
    x, y = 1920 - 96 - 24, 1080 - 96 - 90
    assert o.keep_on_screen(x, y, 96, desk) == (
        x,
        y,
    )  # today's size is left where it is
    assert o.keep_on_screen(x, y, 128, desk) == (
        1920 - 128,
        y,
    )  # Large no longer ends 8 px past the edge
    assert o.keep_on_screen(-50, 2000, 128, desk) == (0, 1080 - 128)
    # a second monitor to the left of the main one
    assert o.keep_on_screen(-1900, 10, 128, (-1920, 0, 3840, 1080)) == (-1900, 10)
