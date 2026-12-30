"""The floating orb: see-through, carried with an animation, and its name's settings."""

from __future__ import annotations

import pytest

from ultron import orb_window
from ultron.server import sentinel_mode

Image = pytest.importorskip("PIL.Image")
pytest.importorskip("numpy")


def test_dark_parts_become_see_through_and_light_keeps_its_colour():
    im = Image.new("RGBA", (2, 1), (10, 0, 0, 90))
    im.putpixel((1, 0), (250, 40, 30, 255))
    out = orb_window.glow(im)
    assert out.getpixel((0, 0))[3] < 20
    r, g, b, a = out.getpixel((1, 0))
    assert r == 255 and g < 60 and b < 60 and a > 240


def test_carried_orb_trails_then_settles_exactly_where_it_was_put():
    m = orb_window.Motion(100, 100)
    assert m.still
    m.tx, m.held = 600, True
    m.step(0.03)
    assert 100 < m.x < 600 and m.scale > 1 and not m.still
    for _ in range(60):
        m.step(0.016)
    m.held = False
    for _ in range(200):
        m.step(0.016)
    assert m.still and (m.x, m.y, m.scale) == (600, 100, 1.0)


def test_a_slow_frame_does_not_throw_the_orb_away():
    m = orb_window.Motion(0, 0)
    m.tx, m.held = 500, True
    for _ in range(50):
        m.step(3.0)
        assert -300 < m.x < 1000


def test_picture_grows_for_a_big_name_and_works_without_one():
    orb = Image.new("RGBA", (96, 96), (255, 0, 0, 255))
    plain, cx, cy = orb_window.compose(orb, None)
    assert plain.size == (144, 144) and (cx, cy) == (72, 72)
    assert plain.getpixel((0, 0))[3] == 0
    big = orb_window.name_tag(60, "#3ee6ff")
    named, cx, _ = orb_window.compose(orb, big)
    assert named.width == big.width > 144 and cx == named.width // 2


def test_orb_settings_are_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(sentinel_mode, "_ORB_FILE", tmp_path / "orb.json")
    assert sentinel_mode.orb() == {"show": None, "label": True, "label_size": 100}
    sentinel_mode.set_orb(label_size=150)
    sentinel_mode.set_orb(label=False, show=None)
    assert sentinel_mode.orb() == {"show": None, "label": False, "label_size": 150}
