"""The red ring: found on this PC first, never pressed. No real screen or input."""

from __future__ import annotations

import json
import subprocess
import sys
from types import SimpleNamespace as NS

import pytest

from ultron.server import screen_ring, show_on_screen

PRESSES = ("click_at", "press", "type_text", "drag", "scroll")
TWO_SCREENS = (-1920, 0, 3840, 1080)  # the first monitor is on the right


def test_the_ring_is_drawn_where_the_thing_is():
    assert screen_ring.oval((-900, 500, 200, 100), TWO_SCREENS) == (904, 436, 1136, 564)
    small = screen_ring.oval((100, 100, 4, 4), (0, 0, 1920, 1080))
    assert small[2] - small[0] == 100  # an icon still gets a ring that can be seen


def test_the_label_stays_on_the_screen():
    assert screen_ring.label_at((5, 5, 10, 10), (0, 0, 1920, 1080)) == (350, 91)
    x, y = screen_ring.label_at((1900, 1070, 10, 10), (0, 0, 1920, 1080))
    assert (x, y) == (1570, 986)  # above the thing, not under the edge


windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


@pytest.fixture
def screen(monkeypatch):
    from ultron.server import desktop_control as d

    s = NS(items=[], lines=[], seen=None, looked=[], rings=[], draws=True)
    win = NS(NativeWindowHandle=1, Name="Paint")
    monkeypatch.setattr(d, "_window", lambda app: None if app == "Gone" else win)
    monkeypatch.setattr(d, "focus", lambda h: True)
    monkeypatch.setattr(d, "_snapshot", lambda *a, **k: s.items)
    monkeypatch.setattr(d, "_read", lambda w: (s.lines, 100, 200))
    monkeypatch.setattr(d, "_locate", lambda w, t: s.looked.append(t) or s.seen)
    for name in PRESSES:
        monkeypatch.setattr(d, name, lambda *a, **k: pytest.fail("pressed something"))
    monkeypatch.setattr(
        show_on_screen, "_ring", lambda at, t: s.rings.append((at, t)) or s.draws
    )
    s.add = lambda name, kind="Button", x=50, password=False: s.items.append(
        d._El(name, kind, x, 60, password, 40, 20)
    )
    s.show = lambda what="Save", app="": show_on_screen.run(
        "show_on_screen", {"what": what, "app": app}, ""
    )
    return s


@windows_only
def test_a_named_button_is_ringed_without_a_picture(screen):
    screen.add("Save", "Heading", x=1)
    screen.add("Save as")
    screen.add("Save", x=70)
    assert "red ring" in screen.show("the Save button")
    assert screen.rings == [([(70, 60, 40, 20)], "the Save button")]
    assert screen.looked == []


@windows_only
def test_written_words_are_found_on_this_pc(screen):
    screen.lines = [[["Play", 10, 20, 40, 10]]]
    screen.show("Play")
    assert screen.rings == [([(130, 225, 110, 30)], "Play")] and screen.looked == []


@windows_only
def test_what_has_no_words_is_looked_for(screen):
    screen.add("", x=70)
    screen.seen = (70, 60)
    screen.show("the red heart")
    assert screen.looked == ["the red heart"]
    assert screen.rings[0][0] == [(70, 60, 40, 20)]


@windows_only
@pytest.mark.parametrize("how", ["field", "label"])
def test_no_picture_of_a_window_with_a_password_field(screen, how):
    if how == "field":
        screen.add("Secret", "Edit", password=True)
    else:
        screen.lines = [[["Password", 10, 20, 40, 10]]]
    assert "password field" in screen.show("the blue arrow")
    assert screen.looked == [] and screen.rings == []
    screen.add("Sign in")  # what is known by name needs no picture
    screen.show("Sign in")
    assert screen.rings


@windows_only
def test_several_places_are_all_ringed(screen):
    for x in range(6):
        screen.add("Edit", x=x * 100)
    assert "6 times" in screen.show("Edit")
    assert len(screen.rings[0][0]) == show_on_screen.MOST


@windows_only
def test_nothing_there_and_no_window(screen):
    assert "couldn't see" in screen.show("Unicorn")
    assert "Is it open?" in screen.show(app="Gone")
    assert show_on_screen.run("show_on_screen", {}, "") == "Say what to show."
    assert screen.rings == []


@windows_only
def test_no_picture_when_the_words_could_not_be_read(screen):
    screen.lines = None
    screen.seen = (70, 60)
    assert "won't send a picture" in screen.show("the red heart")
    assert screen.looked == [] and screen.rings == []


@windows_only
def test_it_says_so_when_nothing_was_drawn(screen):
    screen.add("Save")
    screen.draws = False
    said = screen.show("Save")
    assert "couldn't draw" in said and "red ring" not in said


def test_a_ring_that_died_is_no_ring(monkeypatch):
    def start(code):
        def popen(args, **_kw):
            return real([sys.executable, "-c", code])

        monkeypatch.setattr(show_on_screen.subprocess, "Popen", popen)
        return show_on_screen._ring([(1, 2, 3, 4)], "x")

    real = subprocess.Popen
    assert start("raise SystemExit(1)") is False
    assert start("import time; time.sleep(4)") is True

    def gone(*a, **k):
        raise OSError

    monkeypatch.setattr(show_on_screen.subprocess, "Popen", gone)
    assert show_on_screen._ring([(1, 2, 3, 4)], "x") is False


def test_the_ring_gets_a_process_of_its_own(monkeypatch):
    started = []

    def popen(args, **_kw):
        started.append(args)
        return NS(wait=lambda seconds: 0)

    monkeypatch.setattr(show_on_screen.subprocess, "Popen", popen)
    show_on_screen._ring([(1, 2, 3, 4)], "x" * 200)
    _exe, script, job = started[0]
    assert script.endswith("screen_ring.py")
    assert json.loads(job)["boxes"] == [[1, 2, 3, 4]]
    assert len(json.loads(job)["text"]) == 80


@windows_only
def test_the_tool_is_offered_with_desktop_control(monkeypatch):
    from ultron.server import ultron_brain as brain

    def offered():
        return "show_on_screen" in {t["function"]["name"] for t in brain._all_tools()}

    assert offered()
    monkeypatch.setenv("ULTRON_DISABLE_DESKTOP_CONTROL", "1")
    assert not offered()
