"""arrange_windows with pretend windows: nothing on the real screen moves."""

from __future__ import annotations

import sys

import pytest

from ultron.server import window_places

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
SCREEN = (0, 0, 1920, 1040)


@pytest.fixture
def screen(monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Windows only")  # desktop_control can't be imported elsewhere
    from ultron.server import desktop_control

    done = {"put": [], "active": []}
    windows = {"Chrome": 1, "Google Chrome": 1, "Spotify": 2, "Stubborn": 3, "": 4}
    monkeypatch.setattr(window_places, "_find", lambda app: windows.get(app, 0))
    monkeypatch.setattr(
        window_places,
        "_put",
        lambda hwnd, place: done["put"].append((hwnd, place)) or hwnd != 3,
    )
    monkeypatch.setattr(
        desktop_control, "focus", lambda hwnd: done["active"].append(hwnd) or True
    )
    return done


def arrange(*rows: tuple[str, str]) -> str:
    windows = [{"app": app, "place": place} for app, place in rows]
    return window_places.run("arrange_windows", {"windows": windows}, "")


@pytest.mark.parametrize(
    ("place", "box"),
    [
        ("left", (0, 0, 960, 1040)),
        ("right", (960, 0, 1920, 1040)),
        ("top", (0, 0, 1920, 520)),
        ("bottom", (0, 520, 1920, 1040)),
        ("top_left", (0, 0, 960, 520)),
        ("bottom_right", (960, 520, 1920, 1040)),
    ],
)
def test_where_a_place_is(place, box):
    assert window_places.spot(place, SCREEN) == box


def test_a_monitor_left_of_the_first_one():
    area = (-1280, 0, 0, 1000)
    assert window_places.spot("right", area) == (-640, 0, 0, 1000)


def test_side_by_side_and_the_first_one_active(screen):
    told = arrange(("Chrome", "left"), ("Spotify", "right"))
    assert told == "Chrome is on the left. Spotify is on the right."
    assert screen["put"] == [(1, "left"), (2, "right")]
    assert screen["active"] == [2, 1]


def test_a_minimised_window_is_not_brought_back(screen):
    arrange(("Chrome", "down"), ("Spotify", "full"))
    assert screen["active"] == [2]


def test_the_active_window(screen):
    assert "The active window is in the top right" in arrange(("active", "top_right"))
    assert screen["put"] == [(4, "top_right")]


def test_only_what_really_moved_is_said_to_have_moved(screen):
    told = arrange(("Excel", "left"), ("Stubborn", "right"))
    assert told == "Excel has no open window. Stubborn didn't go where it should."
    assert screen["active"] == []


def test_two_names_for_one_window(screen):
    arrange(("Chrome", "left"), ("Google Chrome", "right"))
    assert screen["put"] == [(1, "left")]


def test_nothing_asked_and_places_that_dont_exist(screen):
    assert "Nothing was moved" in window_places.run("arrange_windows", {}, "")
    assert "Nothing was moved" in arrange(("Chrome", "ceiling"))


def test_other_systems_say_so(monkeypatch):
    monkeypatch.setattr(window_places.sys, "platform", "linux")
    assert "Windows only" in arrange(("Chrome", "left"))


@windows_only
def test_the_brain_has_the_tool(monkeypatch):
    from ultron.server import ultron_brain

    monkeypatch.setattr(ultron_brain, "desktop_control_enabled", lambda: True)
    assert window_places in ultron_brain._modules()
