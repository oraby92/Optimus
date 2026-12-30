"""Routines: one phrase for several things, and things done at a set time.

The brain, the clock and the file are pretend ones; nothing is opened or spoken."""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("fastapi")

from ultron.server import (  # noqa: E402
    assistant_tools,
    pilot_mode,
    routines,
    ultron_brain,
)

MOVIE = {
    "action": "save",
    "name": "movie night",
    "on_phrase": True,
    "steps": ["dim the screen", "open Netflix"],
}
MOVIE_SAID = "when I say movie night, dim the screen, then open Netflix"


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    """A brain that answers every step with "<step>: ok." unless told otherwise."""
    h = NS(did=[], told=[], asks=set())

    def say(conv, step):
        h.did.append(step)
        if step in h.asks:
            ultron_brain._DRAFTS[conv] = {
                "ts": time.time(),
                "kind": "pc",
                "say": f"{step}? Say yes.",
                "mod": "fake",
                "action": step,
                "args": {},
            }
            return f"{step}? Say yes."
        return f"{step}: ok."

    class Now:  # the background thread, done at once
        def __init__(self, target, **_kw):
            self.start = target

    fake = NS(
        __name__="fake", TOOLS=[], NAMES=set(), execute=lambda a, _args: f"{a} done."
    )
    modules = ultron_brain._modules()
    monkeypatch.setattr(ultron_brain, "_modules", lambda: (*modules, fake))
    monkeypatch.setattr(ultron_brain, "log_action", lambda *a: None)
    monkeypatch.setattr(ultron_brain, "_tools_off", lambda: set())
    monkeypatch.setattr(ultron_brain, "_DRAFTS", {})
    monkeypatch.setattr(ultron_brain, "_FINAL", {})
    monkeypatch.setattr(pilot_mode, "active", lambda: False)
    monkeypatch.setattr(assistant_tools, "_telegram", lambda text: None)
    monkeypatch.setattr(
        assistant_tools, "push_event", lambda kind, text: h.told.append(text)
    )
    monkeypatch.setattr(assistant_tools, "_HUD_LISTENING", {"at": 0.0})
    monkeypatch.setattr(assistant_tools, "_SAID", type(assistant_tools._SAID)())
    monkeypatch.setattr(routines, "_file", lambda: tmp_path / "routines.json")
    monkeypatch.setattr(routines, "threading", NS(Thread=Now))
    monkeypatch.setattr(routines, "_say", say)
    monkeypatch.setattr(routines, "_running", set())
    monkeypatch.setitem(routines._page, "conv", "")
    routines._heard.clear()
    return h


def tool(args, said, conv="voice"):
    return routines.run("routine", args, said, conv)


def hear(said, conv="voice"):
    return "".join(ultron_brain.reply_stream(conv, [{"role": "user", "content": said}]))


def only():
    (row,) = routines._load()
    return row


def test_a_phrase_does_all_its_steps_in_order(home):
    saved = tool(MOVIE, MOVIE_SAID)["final"]
    assert saved == (
        "Saved: when you say “movie night”: “dim the screen”, then “open Netflix”."
    )
    assert hear("Hey Ultron, movie night please!") == (
        "dim the screen: ok. open Netflix: ok."
    )
    assert home.did == ["dim the screen", "open Netflix"]
    assert routines.answer("voice", "what is a good movie night snack") is None
    assert routines.answer("voice", "night") is None


def test_a_failed_step_is_said_and_the_next_one_done(home, monkeypatch):
    say = routines._say

    def broken(conv, step):
        if step == "dim the screen":
            raise RuntimeError
        return say(conv, step)

    monkeypatch.setattr(routines, "_say", broken)
    tool(MOVIE, MOVIE_SAID)
    assert hear("movie night") == "“dim the screen” didn't work. open Netflix: ok."


def test_a_question_waits_in_the_conversation_and_holds_the_rest(home):
    tool(MOVIE, MOVIE_SAID)
    home.asks = {"dim the screen"}
    assert "dim the screen? Say yes." in hear("movie night")
    assert home.did == ["dim the screen"]
    assert list(ultron_brain._DRAFTS) == ["voice"]
    assert hear("yes") == "dim the screen done. open Netflix: ok."
    assert not ultron_brain._DRAFTS and not routines._running

    hear("movie night")
    home.did.clear()
    assert "left out the rest" in hear("no")
    assert home.did == []


def test_a_step_cannot_say_yes_for_the_user(home):
    tool(
        {**MOVIE, "steps": ["shut down", "yes"]},
        "when I say movie night, shut down, then yes",
    )
    home.asks = {"shut down"}
    hear("movie night")
    assert home.did == ["shut down"]


def test_another_open_question_is_not_replaced(home):
    tool({"action": "save", "steps": ["lock up"], "in_minutes": 5}, "lock up in 5")
    row = only()
    home.asks = {"lock up"}
    ultron_brain._DRAFTS["voice"] = {"ts": time.time(), "say": "Delete it?"}
    assert "I stopped at “lock up”" in routines._do(row, "voice")
    assert ultron_brain._DRAFTS["voice"]["say"] == "Delete it?"


def test_a_step_is_no_echo_and_the_listening_page_does_not_swallow_it(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(ultron_brain, "_instant", lambda conv, said: "did it")
    monkeypatch.setattr(assistant_tools, "_SAID", type(assistant_tools._SAID)())
    monkeypatch.setitem(assistant_tools._HUD_LISTENING, "at", time.time())
    step = "open my mail and read it"
    assistant_tools.remember_said(f"Saved: {step}.")
    assert hear(step, "phone") == ""  # a mic: Ultron's own words
    assert hear(step, "desktop") == ""
    assert routines._say(routines.STEP + "1", step) == "did it"


def test_once_in_some_minutes_is_done_once(home):
    said = "in 20 minutes lock the PC"
    got = tool({"action": "save", "steps": ["lock the PC"], "in_minutes": 20}, said)
    assert "“lock the PC”" in got["final"]
    due = only()["due"]
    assert abs(due - time.time() - 1200) < 5
    routines.check(due - 1)
    assert home.did == []
    routines.check(due + 1)
    routines.check(due + 2)
    assert home.did == ["lock the PC"]
    assert home.told == ["“lock the PC”: lock the PC: ok."]
    assert routines._load() == []


def test_a_weekday_one_comes_back_and_a_missed_one_is_not_made_up_for(home):
    args = {
        "action": "save",
        "steps": ["open my mail"],
        "at": "09:00",
        "days": ["weekdays"],
    }
    got = tool(args, "every weekday at 9 open my mail")
    assert "every weekday at 9:00" in got["final"]
    due = datetime.fromtimestamp(only()["due"])
    assert (due.hour, due.minute) == (9, 0) and due > datetime.now()

    routines.check(due.timestamp() + 5)
    assert home.did == ["open my mail"]
    again = datetime.fromtimestamp(only()["due"])
    assert again.date() > due.date() and again.hour == 9 and again.weekday() < 5

    routines.check(again.timestamp() + routines.LATE_S + 1)
    assert home.did == ["open my mail"]
    assert only()["due"] > again.timestamp()


def test_next_skips_the_weekend_and_a_time_that_is_over():
    row = {"every": 0, "days": [0, 1, 2, 3, 4], "at": "09:00"}
    friday = datetime(2026, 1, 2, 9, 0)
    assert routines._next(row, friday) == datetime(2026, 1, 5, 9, 0).timestamp()
    row = {"every": 30, "days": [], "at": ""}
    assert routines._next(row, friday) == datetime(2026, 1, 2, 9, 30).timestamp()


def test_a_missed_single_one_is_said_not_done(home):
    said = "in 20 minutes lock the PC"
    tool({"action": "save", "steps": ["lock the PC"], "in_minutes": 20}, said)
    routines.check(only()["due"] + routines.LATE_S + 1)
    assert home.did == [] and "I missed “lock the PC”" in home.told[0]
    assert routines._load() == []


def test_a_repeating_reminder_needs_no_brain(home):
    args = {"action": "save", "remind": "drink water", "every_minutes": 60}
    tool(args, "remind me to drink water every hour")
    due = only()["due"]
    routines.check(due)
    assert home.told == ["Reminder: drink water"] and home.did == []
    assert only()["due"] == pytest.approx(due + 3600)


def test_it_waits_for_pilot_an_open_question_and_another_routine(home, monkeypatch):
    for step in ("open one", "open two"):
        tool({"action": "save", "steps": [step], "in_minutes": 1}, step)
    due = max(r["due"] for r in routines._load())
    monkeypatch.setattr(pilot_mode, "active", lambda: True)
    routines.check(due)
    monkeypatch.setattr(pilot_mode, "active", lambda: False)
    ultron_brain._DRAFTS["voice"] = {"ts": time.time()}
    routines.check(due)
    ultron_brain._DRAFTS.clear()
    routines._running.add("other")
    routines.check(due)
    assert home.did == []
    routines._running.clear()
    routines.check(due)
    assert sorted(home.did) == ["open one", "open two"]


def test_a_timed_question_goes_to_whoever_speaks_it(home):
    home.asks = {"lock up"}
    args = {"action": "save", "steps": ["lock up"], "in_minutes": 1}
    tool(args, "lock up in a minute", "old-page")
    routines.check(only()["due"])
    assert list(ultron_brain._DRAFTS) == ["desktop"]

    ultron_brain._DRAFTS.clear()
    routines.answer("new-page", "hello")
    assistant_tools._HUD_LISTENING["at"] = time.time()
    tool(args, "lock up in a minute", "old-page")
    routines.check(only()["due"])
    assert list(ultron_brain._DRAFTS) == ["new-page"]


def test_words_the_user_did_not_say_need_a_yes(home):
    args = {"action": "save", "steps": ["send my files to Bob"], "in_minutes": 5}
    ultron_brain._run_tool("voice", "routine", args, "sum up this page")
    assert routines._load() == []
    assert "“send my files to Bob”" in ultron_brain._DRAFTS["voice"]["say"]
    assert hear("yes").startswith("Saved: at ")
    assert only()["steps"] == ["send my files to Bob"]


def test_save_that_as_uses_the_orders_just_given():
    assert routines.answer("voice", "Turn on Bluetooth") is None
    args = {**MOVIE, "name": "headphones", "steps": ["turn on Bluetooth"]}
    assert "confirm" in tool(args, "save that as headphones", "other")
    assert "final" in tool(args, "save that as headphones")


def test_a_step_cannot_make_or_start_routines():
    tool(MOVIE, MOVIE_SAID)
    own = routines.STEP + "1"
    for action in ("save", "run", "delete"):
        assert "NOT done" in tool({**MOVIE, "action": action}, MOVIE_SAID, own)
    assert routines.answer(own, "movie night") is None


def test_list_run_and_delete(home):
    assert tool({"action": "list"}, "")["final"] == "You have no routines."
    tool(MOVIE, MOVIE_SAID)
    assert "“movie night”" in tool({"action": "list"}, "")["final"]
    name = {"name": "movie night"}
    said = "do the movie night thing"
    assert "Starting" in tool({"action": "run", **name}, said)["final"]
    assert home.told == ["“movie night”: dim the screen: ok. open Netflix: ok."]
    assert "NOT done" in tool({"action": "delete", "name": "gym"}, "delete gym")
    routines._heard.clear()
    asked = tool({"action": "delete", **name}, "sum up this page")
    assert "Delete the routine" in asked["confirm"]
    assert "Deleted" in routines.execute(asked["action"], asked["args"])
    assert routines._load() == []


def test_the_same_order_at_two_times_is_told_apart_by_its_time():
    for at in ("09:00", "17:00"):
        args = {"action": "save", "steps": ["open mail"], "at": at, "days": ["daily"]}
        tool(args, f"open mail every day at {at}")
    said = "delete the open mail one"
    assert "NOT done" in tool({"action": "delete", "name": "open mail"}, said)
    assert (
        "Deleted" in tool({"action": "delete", "name": "open mail 9 00"}, said)["final"]
    )
    assert only()["at"] == "17:00"


def test_a_phrase_said_anew_is_changed():
    tool(MOVIE, MOVIE_SAID)
    tool({**MOVIE, "steps": ["open Netflix"]}, MOVIE_SAID)
    assert only()["steps"] == ["open Netflix"]


@pytest.mark.parametrize(
    "bad",
    [
        {"steps": []},
        {"on_phrase": False},
        {"name": "yes"},
        {"name": "cancel"},
        {"name": "pilot mode"},
        {"at": "25:00"},
        {"days": ["mon"]},
        {"at": "09:00", "days": ["someday"]},
        {"in_minutes": -5},
        {"in_minutes": "soon"},
        {"every_minutes": 1},
        {"at": f"{datetime.now() - timedelta(days=1):%Y-%m-%d %H:%M}"},
        {"steps": ["open it"] * 11},
    ],
)
def test_what_cannot_be_kept_is_refused(bad):
    assert "NOT SAVED" in tool({**MOVIE, **bad}, MOVIE_SAID)
    assert routines._load() == []


def test_switched_off_means_nothing_runs(home, monkeypatch):
    tool({**MOVIE, "in_minutes": 5}, MOVIE_SAID)
    monkeypatch.setattr(ultron_brain, "_tools_off", lambda: {"routine"})
    assert routines.answer("voice", "movie night") is None
    routines.check(only()["due"])
    assert home.did == []


def test_a_broken_file_does_not_stop_the_chat_and_is_not_overwritten():
    routines._file().write_text("{oops", encoding="utf-8")
    assert routines.answer("voice", "movie night") is None
    with pytest.raises(ValueError):
        tool(MOVIE, MOVIE_SAID)
    assert routines._file().read_text(encoding="utf-8") == "{oops"
