"""The theme colour picked in the Ultron window reaches the desktop app's orb."""

from __future__ import annotations

import pytest

from ultron.server import sentinel_mode

Image = pytest.importorskip("PIL.Image")
ultron_desktop = pytest.importorskip("ultron.ultron_desktop")


def test_accent_is_saved_and_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(sentinel_mode, "_ACCENT_FILE", tmp_path / "accent.json")
    assert sentinel_mode.accent() == ""
    assert sentinel_mode.set_accent("#3EE6FF")
    assert sentinel_mode.accent() == "#3ee6ff"
    assert not sentinel_mode.set_accent("red; x")
    assert sentinel_mode.accent() == "#3ee6ff"


def test_orb_turns_to_the_theme_colour_and_keeps_its_shape():
    red = Image.new("RGBA", (4, 4), (255, 42, 31, 90))
    r, g, b, a = ultron_desktop.tint_orb(red, "#3ee6ff").getpixel((0, 0))
    assert b > 200 and g > 150 and r < 80 and a == 90
    for same in ("", "#ff2a1f", "nonsense"):
        assert ultron_desktop.tint_orb(red, same) is red


def test_error_orb_stays_red():
    themed = ultron_desktop.orb_frames("error", 24, "#3ee6ff")
    assert themed[0].tobytes() == ultron_desktop.orb_frames("error", 24)[0].tobytes()
