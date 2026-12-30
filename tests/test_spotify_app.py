"""Playing by name in Spotify with a pretend app: no window, sound or network."""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from types import SimpleNamespace as NS

import pytest

from ultron.server import spotify_app as s

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")

EN = {
    s._BACK: "Previous",
    s._NEXT: "Next",
    s._PLAY: "Play",
    s._PAUSE: "Pause",
    s._PLAY_ALSO: "Play",
    s._PLAY_IT: "Play {0}",
    s._PLAY_BY: "Play {0} by {1}",
    s._ARTIST: "Artist",
    s._LIB_OPEN: "Open Your Library",
    s._LIB_CLEAR: "Clear filters",
    s._LIB_SEARCH: "Search in Your Library",
    s._LIB_BOX: "Type to filter your library.",
    **{key: f"{kind.title()}s" for kind, key in s._TABS.items()},
    **{key: f"{kind.title()}s" for kind, key in s._LIB_TABS.items()},
}
DE = EN | {
    s._BACK: "Zurück",
    s._NEXT: "Weiter",
    s._PLAY: "Wiedergabe",
    s._PLAY_ALSO: "Wiedergabe",
    s._PLAY_IT: "{0} wiedergeben",
    s._PLAY_BY: "{0} von {1} abspielen",
    s._ARTIST: "Künstler*in",
}
WORDS = {key: [text] for key, text in EN.items()}
GERMAN = {key: [text] for key, text in DE.items()}


def _el(name, y=0, x=600):
    return s._El(name, x, y, NS(CurrentBoundingRectangle=NS(right=480)))


@pytest.fixture
def clock(monkeypatch):
    t = NS(now=0.0)
    monkeypatch.setattr(s.time, "monotonic", lambda: t.now)
    monkeypatch.setattr(s.time, "sleep", lambda sec: setattr(t, "now", t.now + sec))
    return t


@pytest.fixture
def app(monkeypatch, clock):
    """What stands in the window, what was opened, written and pressed."""
    a = NS(buttons=[], items=[], box=None, pages=[], wrote=[], pressed=[])
    monkeypatch.setattr(
        s,
        "_find",
        lambda h, kind=s._BUTTON: list(
            {s._BUTTON: a.buttons, s._LIST_ITEM: a.items}.get(kind, [])
        ),
    )
    monkeypatch.setattr(s, "_library_box", lambda h, w: a.box)
    monkeypatch.setattr(s, "_page", a.pages.append)
    monkeypatch.setattr(s, "_press", lambda el: a.pressed.append(el.name))
    monkeypatch.setattr(s, "_write", lambda box, text: a.wrote.append(text))
    return a


# -- the app's own words ------------------------------------------------------------


def test_the_language_is_read_from_the_app_and_seen_on_the_player(tmp_path):
    spa = tmp_path / "xpui.spa"
    with zipfile.ZipFile(spa, "w") as z:
        z.writestr("i18n/en.json", json.dumps(EN | {"other": "x", "plural": {"a": 1}}))
        z.writestr("i18n/en-GB.json", json.dumps(EN | {s._PLAY_IT: "Do play {0}"}))
        z.writestr("i18n/de.json", json.dumps(DE))
        z.writestr("i18n/__longest.json", json.dumps(EN))
        z.writestr("index.js", "nothing")
    files = s._languages(spa, 1.0)
    assert len(files) == 3 and "other" not in files[0]
    assert s.words_of(files, {"Zurück", "Weiter", "Pause"})[s._PLAY] == ["Wiedergabe"]
    # Two kinds of English have the same player buttons: both ways of saying it count.
    assert s.words_of(files, {"Previous", "Next"})[s._PLAY_IT] == [
        "Play {0}",
        "Do play {0}",
    ]
    assert s.words_of(files, {"Next", "Log in"}) is None
    assert s.words_of([], {"Next"}) is None


def test_a_play_button_tells_what_it_plays():
    assert ("Stand", "Me") in s._plays_what("Play Stand by Me", WORDS)
    assert ("Stand by Me", "") in s._plays_what("Play Stand by Me", WORDS)
    assert ("Jolene", "") in s._plays_what("Jolene wiedergeben", GERMAN)
    assert s._plays_what("Play", WORDS) == [] == s._plays_what("Playlist", WORDS)


@pytest.mark.parametrize(
    ("text", "wanted", "there"),
    [
        ("Beyoncé", "beyonce", True),
        ("the Game", "Game", True),
        ("Manifesto", "Man", False),
        ("IŞIK", "ışık", True),
        ("周杰倫", "周杰倫", True),
    ],
)
def test_names_are_compared_without_accents_and_case(text, wanted, there):
    assert s._has(text, wanted) is there


# -- what is chosen -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("words", "play", "it"),
    [(WORDS, "Play", "Play {}"), (GERMAN, "Wiedergabe", "{} wiedergeben")],
)
def test_the_top_result_wins_else_the_first_row(words, play, it):
    rows = [_el(it.format("Jolene"), 395), _el(it.format("Jolene - Live"), 587)]
    bar, library = _el(play, 859), _el(it.format("My list"), 300, 36)
    assert s.best([bar, _el(play, 245), *rows], words).y == 245
    assert s.best([library, bar, *rows], words, left=480).y == 395
    assert s.best([bar, _el("Add to playlist", 407)], words) is None


def test_a_card_must_be_of_that_kind_and_name():
    shown = [
        _el("Manifesto 2024 • Someone"),
        _el("Play Manifesto by Someone", 1),
        _el("Man 2016 • Another"),
        _el("Play Man by Another", 2),
        _el("Queen Artist"),
        _el("Play Queen", 3),
        _el("Queen 1973 • Queen"),
        _el("Play Queen by Queen", 4),
        _el("Queen for the road By Spotify"),
        _el("Play Queen for the road", 5),
    ]

    def at(kind, name, by=""):
        hit = s.card(shown, WORDS, kind, name, by)
        return hit and hit.y

    assert at("album", "Man") == 2
    assert at("album", "manifesto", "Someone") == 1
    assert at("album", "manifesto", "Another") is None
    assert at("artist", "Queen") == 3 and at("album", "Queen") == 4
    assert at("playlist", "queen road") == 5
    assert at("artist", "Quee") is None


# -- finding it ---------------------------------------------------------------------


def test_a_playlist_is_found_in_the_library(app):
    app.box = _el("box")
    app.items = [_el("Playlists", x=900), _el("Playlists", x=40)]
    app.buttons = [
        _el("Play the Game", x=36),
        _el("Play road trip", x=36),
        _el("Play road trip", x=900),
    ]
    assert s._in_library(1, WORDS, "playlist", "Road Trip")
    assert app.pressed == ["Playlists", "Play road trip"]
    assert app.wrote == ["Road Trip", ""]  # and the library shows everything again
    app.pressed.clear()
    assert not s._in_library(1, WORDS, "playlist", "Nowhere")
    assert app.pressed == ["Playlists"] and app.wrote[-1] == ""
    app.box = None
    assert not s._in_library(1, WORDS, "playlist", "Road Trip")


def test_an_album_is_found_in_the_catalogue(app):
    app.items = [_el("Albums", x=700)]
    app.buttons = [_el("Abbey Road 1969 • The Beatles"), _el("Play Abbey Road")]
    assert s._in_catalogue(1, WORDS, "album", "Abbey Road", "The Beatles")
    assert app.pressed == ["Albums", "Play Abbey Road"]
    assert app.pages == ["search:The%20Beatles%20Abbey%20Road"]
    assert not s._in_catalogue(1, WORDS, "album", "Let It Be", "")
    assert app.pressed.count("Play Abbey Road") == 1


def test_the_last_searchs_page_is_not_taken_for_the_new_one(app, monkeypatch, clock):
    mine = _el("Play My list", 100, 36)
    app.buttons = [mine, _el("Play Old song", 300)]

    def search(link):
        app.pages.append(link)
        clock.shown_at = clock.now + 1

    def find(h, kind=s._BUTTON):
        late = app.pages and clock.now >= clock.shown_at
        return [mine, _el("Play New song", 300)] if late else app.buttons

    monkeypatch.setattr(s, "_page", search)
    monkeypatch.setattr(s, "_find", find)
    assert s._top_result(1, WORDS, "new/song")
    assert app.pressed == ["Play New song"] and app.pages == ["search:new%2Fsong"]


# -- what is said -------------------------------------------------------------------


@pytest.fixture
def spotify(monkeypatch, clock):
    """play() with the finding pretended; `after` is what Windows says once pressed."""
    a = NS(before=(False, ""), after=(True, "Dolly Parton - Jolene"), asked=[])
    a.library = a.catalogue = a.top = False
    a.words, a.hwnd = WORDS, 7
    seen = iter([None])
    monkeypatch.setattr(
        s, "_now", lambda: a.before if next(seen, 1) is None else a.after
    )
    monkeypatch.setattr(s, "_open", lambda: (a.hwnd, "No window."))
    monkeypatch.setattr(s, "_files", lambda h: [EN])
    monkeypatch.setattr(s, "_find", lambda h, kind=0: [])
    monkeypatch.setattr(s, "words_of", lambda files, shown: a.words)
    for way in ("library", "catalogue"):
        monkeypatch.setattr(
            s, f"_in_{way}", lambda *x, way=way: a.asked.append(way) or getattr(a, way)
        )
    monkeypatch.setattr(s, "_top_result", lambda *x: a.asked.append("top") or a.top)
    a.play = lambda **args: s.run("play_on_spotify", args, "")
    return a


@windows_only
def test_it_tells_what_it_saw_playing_as_untrusted_text(spotify):
    spotify.top = True
    said = spotify.play(name="Jolene")
    assert said["untrusted"] == "Spotify" and spotify.asked == ["top"]
    assert said["data"] == {
        "now_playing": "Dolly Parton - Jolene",
        "asked_for": "Jolene",
    }


@windows_only
@pytest.mark.parametrize(
    ("before", "after"),
    [
        ((False, ""), (False, "")),
        ((False, "A - B"), (False, "A - B")),
        ((True, "A - B"), (True, "A - B")),  # the old song just went on
    ],
)
def test_it_never_says_it_plays_when_it_has_not_seen_that(spotify, before, after):
    spotify.top, spotify.before, spotify.after = True, before, after
    assert "haven't seen it start" in spotify.play(name="Jolene")


@windows_only
def test_the_song_that_already_plays_counts(spotify):
    spotify.top = True
    spotify.before = spotify.after = (True, "Dolly Parton - Jolene")
    assert "now_playing" in spotify.play(name="jolene", by="Dolly Parton")["data"]


@windows_only
def test_the_users_library_comes_first(spotify):
    spotify.library = True
    assert "note" not in spotify.play(name="Road Trip", kind="playlist")["data"]
    assert spotify.asked == ["library"]
    spotify.asked.clear()
    spotify.catalogue = True
    spotify.play(name="Queen", kind="artist")
    assert spotify.asked == ["catalogue"]


@windows_only
def test_another_result_than_the_album_is_said(spotify):
    spotify.top = True
    said = spotify.play(name="Jolene", kind="album")
    assert spotify.asked == ["library", "catalogue", "top"]
    assert "no album of that name" in said["data"]["note"]


@windows_only
def test_nothing_is_pressed_without_a_window_or_known_buttons(spotify):
    spotify.words = None
    assert "pressed nothing" in spotify.play(name="Jolene")
    spotify.hwnd = 0
    assert spotify.play(name="Jolene") == "No window."
    assert spotify.asked == []


@windows_only
def test_nothing_found_and_a_page_that_changed(spotify, monkeypatch):
    assert "found nothing" in spotify.play(name="Jolene")

    def gone(*_):
        raise OSError

    monkeypatch.setattr(s, "_top_result", gone)
    assert "can't say that it plays" in spotify.play(name="Jolene")


@windows_only
def test_pilots_stop_switch_stops_the_pressing(monkeypatch):
    from ultron.server import desktop_control

    monkeypatch.setattr(desktop_control, "HALT", lambda: True)
    with pytest.raises(OSError, match="stopped"):
        s._press(_el("Play"))


def test_what_plays_is_read_from_windows(monkeypatch):
    def answer(text):
        monkeypatch.setattr(s.subprocess, "run", lambda *a, **k: NS(stdout=text))
        return s._now()

    assert answer('{"playing":true,"song":"A - B"}\n') == (True, "A - B")
    assert answer("") == (False, "") == answer("no json")

    def slow(*a, **k):
        raise subprocess.TimeoutExpired("powershell", 15)

    monkeypatch.setattr(s.subprocess, "run", slow)
    assert s._now() == (False, "")


def test_other_systems_and_empty_names(monkeypatch):
    monkeypatch.setattr(s, "play", lambda *a: pytest.fail("played"))
    monkeypatch.setattr(s.sys, "platform", "linux")
    assert "Windows only" in s.run("play_on_spotify", {"name": "x"}, "")
    monkeypatch.setattr(s.sys, "platform", "win32")
    assert s.run("play_on_spotify", {"name": " ?! "}, "") == "Say what to play."


@windows_only
def test_ultron_has_the_tool(monkeypatch):
    from ultron.server import ultron_brain as b

    monkeypatch.delenv("ULTRON_DISABLE_DESKTOP_CONTROL", raising=False)
    assert "play_on_spotify" in {t["function"]["name"] for t in b._all_tools()}
    assert "play_on_spotify" in b._guard_prompt()
