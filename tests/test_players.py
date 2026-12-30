"""Pausing everything: every player, checked afterwards, and never a guess."""

import subprocess
from types import SimpleNamespace

import pytest

from ultron.server import assistant_tools as tools
from ultron.server import players
from ultron.server.ultron_brain import _INSTANT

WEB, MUSIC = "Chrome._crx_abc", "SpotifyAB.SpotifyMusic_x!Spotify"


@pytest.fixture
def pc(monkeypatch):
    """A pretend Windows: app -> [state, second], and apps that don't obey."""
    now = SimpleNamespace(apps={}, stubborn=set(), calls=[])

    def ask(*args):
        now.calls.append(args)
        rows = []
        for app, it in now.apps.items():
            was, answer = it[0], ""
            obeys = app not in now.stubborn
            if args[:1] == ("-Pause",) and was == "Playing":
                it[0], answer = ("Paused" if obeys else was), str(obeys)
            if args[:1] == ("-Resume",) and app in args[1].split(";"):
                it[0], answer = "Playing", "True"
            if args == ("-Restart", app):
                it[1], answer = (0 if obeys else it[1]), str(obeys)
            if args == ("-Where",):
                answer = f"{it[1]};6000"
            rows.append((app, was, answer))
        return rows

    monkeypatch.setattr(players, "_ask", ask)
    monkeypatch.setattr(players, "available", lambda: True)
    monkeypatch.setattr(players.time, "sleep", lambda s: None)
    monkeypatch.setattr(players, "_paused", [])
    return now


def _do(action):
    return tools.run("media_control", {"action": action}, "")


def test_everything_that_plays_is_paused_and_only_that_goes_on(pc):
    pc.apps = {WEB: ["Playing", 9], MUSIC: ["Playing", 9], "vlc.exe": ["Paused", 9]}
    assert _do("pause_all") == "Paused: Chrome, SpotifyMusic."
    assert _do("resume_all") == "Playing again: Chrome, SpotifyMusic."
    assert pc.apps["vlc.exe"][0] == "Paused"
    assert _do("resume_all") == "There is nothing that I paused."


def test_a_player_that_goes_on_is_not_called_paused(pc):
    pc.apps = {WEB: ["Playing", 9], MUSIC: ["Playing", 9]}
    pc.stubborn = {WEB}
    assert _do("pause_all") == "Paused: SpotifyMusic. Still playing: Chrome."


def test_what_did_not_come_back_is_said_and_kept(pc):
    pc.apps = {WEB: ["Playing", 9], MUSIC: ["Playing", 9]}
    pc.stubborn = {WEB}
    _do("pause_all")
    pc.stubborn = set()
    _do("pause_all")
    del pc.apps[MUSIC]  # closed in the meantime
    said = _do("resume_all")
    assert said == "Playing again: Chrome. Still paused: SpotifyMusic."
    assert players._paused == [MUSIC]


def test_silence_and_no_answer_are_two_things(pc, monkeypatch):
    assert _do("pause_all") == "Nothing is playing."

    def broken(*args):
        raise subprocess.TimeoutExpired("powershell", 20)

    monkeypatch.setattr(players, "_ask", broken)
    assert "couldn't reach" in _do("pause_all")
    assert "couldn't take it back" in _do("restart")


def test_restart_looks_whether_it_went_back(pc):
    pc.apps = {WEB: ["Playing", 5000], MUSIC: ["Paused", 100]}
    assert _do("restart") == "Started from the beginning: Chrome."
    pc.apps[WEB][1], pc.stubborn = 5000, {WEB}
    assert "didn't go back" in _do("restart")
    pc.apps[WEB][1] = 10  # near the beginning, and still refused
    assert "didn't go back" in _do("restart")
    pc.apps[WEB][1], pc.stubborn = 5000, set()
    pc.apps[MUSIC][0] = "Playing"
    assert _do("restart") == "Which one? Playing now: Chrome, SpotifyMusic."


def test_other_systems_say_so(monkeypatch):
    monkeypatch.setattr(players, "available", lambda: False)
    monkeypatch.setattr(players, "_ask", lambda *a: pytest.fail("asked Windows"))
    assert _do("pause_all") == "That works on Windows only so far."


def test_the_scripts_lines_are_read(monkeypatch):
    out = "a|b.exe|Playing|True\r\nnoise\r\nx|Paused|\r\n"
    done = SimpleNamespace(returncode=0, stdout=out, stderr="")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: done)
    assert players._ask() == [("a|b.exe", "Playing", "True"), ("x", "Paused", "")]
    assert players._SCRIPT.is_file()


@pytest.mark.parametrize(
    "said, action",
    [
        ("pause everything", "pause_all"),
        ("stop all the videos", "pause_all"),
        ("pause everything that's playing", "pause_all"),
        ("resume everything", "resume_all"),
        ("pause", "play_pause"),
        ("pause the video", "play_pause"),
    ],
)
def test_plain_words_need_no_model(said, action):
    hit = next(make(m) for rx, make in _INSTANT if (m := rx.fullmatch(said)))
    assert hit == ("media_control", {"action": action})
