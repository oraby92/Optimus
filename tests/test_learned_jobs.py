"""One showing by hand becomes a job Ultron can do. No real screen, input or AI."""

from __future__ import annotations

import sys

import pytest

from ultron.server import learned_jobs, watch_steps

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")

if sys.platform == "win32":
    from tests.screen_fakes import FakeApp
    from ultron.server import screen_jobs, screen_task


def step(text, window="Note", app="notepad"):
    return {"app": app, "window": window, "step": text, "t": 1.0}


SHOWN = [
    step("clicked “New” [Button]"),
    step("typed “milk” into “Text”"),
    step("pressed ctrl+s"),
]


def call(action, name="", now="", said=""):
    args = {"action": action, "name": name, "now": now}
    got = learned_jobs.run("learned_job", args, said)
    return got["final"] if isinstance(got, dict) else got


@pytest.fixture
def seen(monkeypatch, tmp_path):
    """What the watcher will have seen."""
    steps = list(SHOWN)
    monkeypatch.setattr(learned_jobs, "_file", lambda: tmp_path / "learned.json")
    monkeypatch.setattr(watch_steps, "start", lambda: None)
    monkeypatch.setattr(watch_steps, "stop", lambda: list(steps))
    learned_jobs._showing.clear()
    yield steps
    learned_jobs._showing.clear()


@pytest.fixture
def note(seen, monkeypatch):
    """An app with a button, a text and nothing else."""
    app = FakeApp(monkeypatch)
    app.add("home", "New")
    app.add("note", "New")
    app.add("note", "Text", kind="Edit")
    app.opens = {"New": "note"}
    app.shows = {"note": ["saved"]}
    app.handed = []
    monkeypatch.setattr(learned_jobs, "_opened", lambda step: 1)
    monkeypatch.setattr(screen_jobs, "run", lambda work: work())
    monkeypatch.setattr(
        screen_task, "work", lambda w, goal: app.handed.append(goal) or (True, "Ok.")
    )
    learned_jobs._save({"shopping": seen})
    return app


def test_shown_once_then_known(seen):
    assert "I'm watching" in call("watch", "shopping")
    assert "3 steps" in call("finish")
    tool = learned_jobs.TOOLS[0]["function"]
    assert "Learned: shopping." in tool["description"]
    assert call("finish") == "I wasn't watching anything."
    assert "forgot" in call("forget", "Shopping") and "nothing yet" in call("list")


def test_a_name_that_is_taken_does_not_replace_the_old_job(seen):
    for _ in range(3):
        call("watch", "Shopping")
        said = call("finish")
        seen.append(step("pressed enter"))
    assert "“Shopping 3”" in said and "kept that one too" in said
    assert [len(s) for s in learned_jobs._jobs().values()] == [3, 4, 5]


def test_a_filled_box_is_handed_over_not_overwritten(note, monkeypatch):
    note.held = {"Text": "eggs"}
    note.answers(monkeypatch)
    assert call("do", "shopping") == "Ok." and "already holds text" in note.handed[0]
    assert note.did == ["click New", "click Text"]


def test_cancel_and_an_empty_showing_keep_nothing(seen):
    call("watch", "shopping")
    assert "kept nothing" in call("cancel")
    seen.clear()
    call("watch", "shopping")
    assert "learned nothing" in call("finish") and learned_jobs._jobs() == {}


@pytest.mark.parametrize(
    "text",
    [
        "clicked “Buy now” [Button]",
        "clicked “Delete” [Button]",
        "clicked “(no name)” [Pane]",
        "typed a password into “Key” (left out)",
        "dragged “A” onto “B”",
        "typed more than 200 letters into “Text”",
        "pressed delete",
        "pressed ctrl+a",
        "pressed ctrl+w",
    ],
)
def test_what_it_may_not_or_cannot_repeat_is_not_learned(seen, text):
    seen.append(step(text))
    call("watch", "job")
    assert "I can't repeat this one" in call("finish") and learned_jobs._jobs() == {}


def test_the_same_again_without_asking_an_ai(note, monkeypatch):
    note.answers(monkeypatch)
    assert call("do", "Shopping") == "Did all 3 steps of “shopping”. It shows: saved"
    assert note.did == ["click New", "click Text", "type milk", "ctrl+s"]


def test_another_text_this_time(note, monkeypatch):
    note.answers(monkeypatch, "A | bread")
    call("do", "shopping", now="bread", said="shopping note with bread")
    assert "type bread" in note.did and "type milk" not in note.did


def test_a_text_the_ai_made_up_is_not_typed(note, monkeypatch):
    note.answers(monkeypatch, "A | vodka")
    assert call("do", "shopping", now="bread") == "Ok."
    assert note.did == [] and "bread" in note.handed[0]


def test_a_different_screen_is_handed_over_from_there(note, monkeypatch):
    note.opens = {}  # New opens nothing: the text box never comes
    note.answers(monkeypatch)
    assert call("do", "shopping") == "Ok." and note.did == ["click New"]
    goal = note.handed[0]
    assert "Done so far: clicked “New”" in goal and "“Text” is there 0 times" in goal


def test_a_button_forbidden_since_stays_unpressed(note, monkeypatch):
    note.add("home", "Send")
    learned_jobs._save({"mail": [step("clicked “Send” [Button]")]})
    call("do", "mail")
    assert note.did == []


def test_no_typing_beside_a_password(note, monkeypatch):
    note.pages["note"].append(note.el("Pass", "Edit", 5, 5, True))
    call("do", "shopping")
    assert note.did == ["click New", "click Text"] and "password" in note.handed[0]


def test_stop_between_two_steps(note, monkeypatch):
    def opened(s):
        note.halt = bool(note.did)
        return 1

    monkeypatch.setattr(learned_jobs, "_opened", opened)
    assert call("do", "shopping") == "Stopped." and note.did == ["click New"]


def test_a_user_at_the_mouse_keeps_it(note, monkeypatch):
    monkeypatch.setattr(screen_task, "_user_busy", lambda touch: None)
    assert "You are using the PC" in call("do", "shopping") and note.did == []


def test_unknown_job_and_still_watching(note, monkeypatch):
    assert "haven't learned" in call("do", "laundry")
    monkeypatch.setattr(watch_steps, "recording", lambda: True)
    assert "still watching" in call("do", "shopping") and note.did == []


def test_a_window_that_is_closed_to_it_is_not_used(seen, monkeypatch):
    from types import SimpleNamespace as NS

    from ultron.server import desktop_control, screen_safety

    win = NS(NativeWindowHandle=5)
    monkeypatch.setattr(desktop_control, "_window", lambda name: win)
    monkeypatch.setattr(screen_safety, "closed", lambda w: False)
    assert learned_jobs._window(SHOWN[0]) == 5
    monkeypatch.setattr(screen_safety, "closed", lambda w: True)
    assert learned_jobs._window(SHOWN[0]) == 0


def test_a_broken_file_is_no_jobs(seen):
    learned_jobs._file().write_text("{", encoding="utf-8")
    assert learned_jobs._jobs() == {}
