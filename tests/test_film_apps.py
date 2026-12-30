"""Playing a film by name: the right window, the right title, really playing."""

from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace as NS

import pytest

from ultron.server import media_sessions

FILM = "Chrome._crx_abc|Playing|5400"


@pytest.fixture
def sessions(monkeypatch):
    asked, rows = [], [FILM]
    names = "Chrome._crx_abc|For You | Disney+\nChrome._crx_x|Prime Video"

    def powershell(cmd, **_kw):
        args = cmd[cmd.index("-File") + 2 :]
        asked.append(args)
        return NS(stdout=names if args == ["-Names"] else "\n".join(rows))

    monkeypatch.setattr(subprocess, "run", powershell)
    media_sessions._names.cache_clear()
    yield NS(asked=asked, rows=rows)
    media_sessions._names.cache_clear()


def test_a_web_app_is_known_by_its_start_menu_name(sessions):
    assert media_sessions.film_on("Disney+")
    assert not media_sessions.film_on("Prime Video")
    sessions.rows[:] = ["AmazonVideo.PrimeVideo_x!App|Playing|5400", "noise", "a|b|c"]
    assert media_sessions.film_on("Prime Video")


@pytest.mark.parametrize("state", ["Paused|5400", "Playing|95"])  # 95 s: a trailer
def test_paused_or_a_trailer_is_no_film(sessions, state):
    sessions.rows[:] = [f"Chrome._crx_abc|{state}"]
    assert media_sessions.players("Disney+") and not media_sessions.film_on("Disney+")


def test_only_this_apps_player_is_paused(sessions):
    sessions.rows.append("Spotify.exe|Playing|200")
    media_sessions.pause("Disney+")
    assert ["-Pause", "Chrome._crx_abc"] in sessions.asked
    assert ["-Pause", "Spotify.exe"] not in sessions.asked


def test_no_powershell_is_no_player(monkeypatch):
    def gone(*a, **k):
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", gone)
    assert media_sessions.players("Disney+") == []


if sys.platform == "win32":
    from tests.screen_fakes import FakeApp
    from ultron.server import desktop_control as d
    from ultron.server import (
        film_apps,
        film_finder,
        pc_control,
        screen_jobs,
        screen_task,
    )
    from ultron.server import ultron_brain as brain

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


@windows_only
@pytest.mark.parametrize(
    "app, title, ours",
    [
        ("disney", "Home | Disney+", True),
        ("disney", "Home | Disney+ - Google Chrome", False),
        ("prime", "Prime Video: Welcome", True),
        ("prime", "Prime Video: Welcome - Google Chrome", False),
        ("prime", "Disney+", False),
    ],
)
def test_only_the_apps_own_window(monkeypatch, app, title, ours):
    monkeypatch.setattr(d, "_windows", lambda exes: [7])
    monkeypatch.setattr(screen_task, "_title", lambda h: title)
    assert film_apps._hwnd(app) == (7 if ours else 0)


@pytest.fixture
def disney(monkeypatch, tmp_path):
    """Disney+ with a search page, two films and a player."""
    app = FakeApp(monkeypatch)
    app.names = {"playing": "Moana 2 | Disney+"}
    app.add("home", "Home", "Search")
    app.add("search", "Search for titles", kind="Edit")
    app.add("results", "Moana", "Moana 2", kind="Hyperlink")
    app.add("film", "Play", "Trailer")
    app.add("playing", "Pause")
    app.opens = {
        "Search": "search",
        "enter": "results",
        "Moana 2": "film",
        "Play": "playing",
    }
    app.closed, app.old, app.paused = [], [], []
    monkeypatch.setattr(screen_task, "_memory_file", lambda: tmp_path / "m.json")
    monkeypatch.setattr(film_apps, "_hwnd", lambda name: 1)
    monkeypatch.setattr(film_apps, "_close", app.closed.append)
    monkeypatch.setattr(screen_jobs, "run", lambda work: work())
    monkeypatch.setattr(media_sessions, "players", lambda name: app.old)
    monkeypatch.setattr(media_sessions, "pause", app.paused.append)
    monkeypatch.setattr(media_sessions, "film_on", lambda n: app.page == "playing")
    app.play = lambda title="Moana 2": film_apps.run(
        "play_film", {"app": "disney", "title": title}, ""
    )["final"]
    return app


WAY = (
    "DO: search 2 | Moana 2",
    "DO: click 2 | Moana 2",
    "DO: click 1 | Play",
)


@windows_only
def test_searches_picks_plays_and_checks(disney, monkeypatch):
    asked = disney.answers(monkeypatch, *WAY, "DO: done | Moana 2", "SAME")
    assert disney.play() == "Playing in Disney+: Moana 2."
    assert disney.did[-2:] == ["click Moana 2", "click Play"]
    assert "Moana 2 | Disney+" in asked[-1] and disney.closed == []


@windows_only
def test_said_to_play_but_nothing_plays(disney, monkeypatch):
    disney.answers(monkeypatch, *["DO: done | Moana 2"] * 3)
    assert disney.play().startswith("“Moana 2” didn't start in Disney+")


@windows_only
def test_an_older_film_in_the_app_is_closed_first(disney, monkeypatch):
    disney.old = [media_sessions.Player("x", "Paused", 5400)]
    disney.answers(monkeypatch, "DO: fail | It isn't there.")
    assert disney.play().endswith("It isn't there.") and disney.closed == [1]


@windows_only
def test_stopped_after_the_click_on_play_it_is_paused(disney, monkeypatch):
    def ask(prompt):
        disney.halt = True
        return ""

    monkeypatch.setattr(screen_task, "ask", ask)
    assert disney.play() == "Stopped." and disney.paused == ["Disney+"]


@windows_only
def test_no_such_app(disney, monkeypatch):
    monkeypatch.setattr(film_apps, "_open", lambda name: 0)
    assert "Install it as an app" in disney.play()
    assert "Say which" in film_apps.run("play_film", {"app": "vhs", "title": "x"}, "")


# -- no app named


@pytest.fixture
def apps(monkeypatch, tmp_path):
    """Both installed; *has* says where the film really plays."""
    got = NS(has=[], tried=[], names=[], halt=False, clock=[0.0])

    def play(app, title, names=()):
        got.tried.append(app)
        got.names.append(list(names))
        return (True, f"Playing in {app}.") if app in got.has else (False, f"No {app}.")

    links = {"disney+": "", "prime video": ""}
    monkeypatch.setattr(pc_control, "_start_menu_shortcuts", lambda: links)
    monkeypatch.setattr(film_apps, "_hwnd", lambda app: 0)
    monkeypatch.setattr(film_apps, "play", play)
    monkeypatch.setattr(film_finder, "_file", lambda: tmp_path / "films.json")
    monkeypatch.setattr(screen_jobs, "run", lambda work: work())
    monkeypatch.setattr(d, "HALT", lambda: got.halt)
    hits = [{"title": "Shrek", "link": "", "snippet": "Stream it on Prime Video"}]
    monkeypatch.setattr(brain, "web_search", lambda q: hits)
    monkeypatch.setattr(screen_task, "ask", lambda p: "Shrek | Şrek | Prime Video")
    got.links, got.hits = links, hits
    got.find = lambda: film_apps.run("play_film", {"title": "Shrek"}, "")["final"]
    return got


@windows_only
def test_the_webs_hint_goes_first_and_what_worked_is_kept(apps, monkeypatch):
    apps.has = ["prime"]
    assert apps.find() == "Playing in prime."
    assert apps.tried == ["prime"] and apps.names == [["Shrek", "Şrek"]]
    monkeypatch.setattr(brain, "web_search", lambda q: pytest.fail("known already"))
    assert apps.find() == "Playing in prime."


@windows_only
def test_a_wrong_hint_or_none_costs_only_a_try(apps, monkeypatch):
    apps.has = ["disney"]
    assert apps.find() == "Playing in disney."
    assert apps.tried == ["prime", "disney"]
    film_finder._remember("Shrek", "")
    apps.tried.clear()
    monkeypatch.setattr(brain, "web_search", lambda q: 1 / 0)
    assert apps.find() == "Playing in disney." and apps.tried == ["disney"]


@windows_only
def test_gone_from_where_it_was(apps):
    film_finder._remember("Shrek", "prime")
    assert apps.find() == "No prime. No disney."
    assert film_finder._seen() == {}


@windows_only
def test_an_answer_naming_other_apps_is_ignored(apps, monkeypatch):
    for reply in ("Shrek | - | Some Site", "no idea", ""):
        monkeypatch.setattr(screen_task, "ask", lambda p, r=reply: r)
        assert film_finder.where("Shrek", ["prime"])[1] == []


@windows_only
def test_stop_or_time_out_tries_no_other_app(apps, monkeypatch):
    def play(app, title, names=()):
        apps.tried.append(app)
        apps.halt = True
        return False, "Stopped."

    monkeypatch.setattr(film_apps, "play", play)
    assert apps.find() == "Stopped." and apps.tried == ["prime"]
    apps.halt = False
    monkeypatch.setattr(film_finder, "_LONGEST", -1)
    assert "ran out of time" in apps.find()


@windows_only
def test_a_user_who_took_the_mouse_is_not_followed_to_the_next_app(apps, monkeypatch):
    def play(app, title, names=()):
        apps.tried.append(app)
        return False, "It didn't start: You are using the PC, so I left it to you."

    monkeypatch.setattr(film_apps, "play", play)
    assert "You are using the PC" in apps.find() and apps.tried == ["prime"]


@windows_only
def test_only_installed_apps_are_tried(apps):
    del apps.links["disney+"]
    assert apps.find() == "No prime." and apps.tried == ["prime"]
    apps.links.clear()
    assert "None of these is installed" in apps.find()
