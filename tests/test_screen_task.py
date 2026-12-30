"""Whole jobs on a screen that isn't there: no real window, mouse, keyboard or AI."""

from __future__ import annotations

import sys
import threading
import time
from types import SimpleNamespace as NS

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")

if sys.platform == "win32":
    from tests.screen_fakes import FakeApp
    from ultron.server import desktop_control as d
    from ultron.server import screen_jobs, screen_safety, screen_task
    from ultron.server import ultron_brain as brain


@pytest.fixture(autouse=True)
def memory(tmp_path, monkeypatch):
    file = tmp_path / "screen_jobs.json"
    monkeypatch.setattr(screen_task, "_memory_file", lambda: file)
    return file


@pytest.fixture
def app(monkeypatch):
    return FakeApp(monkeypatch)


# -- the AI's answer


def test_the_last_line_counts():
    assert screen_task.parse("DO: click | 20")[:2] == ("click", 20)
    assert screen_task.parse("DO: search 8 | Shrek 2") == ("search", 8, "Shrek 2")
    assert screen_task.parse("I don't know") == ("wait", 0, "")


def test_only_sure_steps_are_taken_together():
    plan = screen_task.plan
    said = "It is empty.\nDO: click 3\nDO: click 4\n\nDO: click 9"
    assert plan(said) == [("click", 3, ""), ("click", 4, ""), ("click", 9, "")]
    assert plan("DO: click 3\nNo, wait.\nDO: click 4") == [("click", 4, "")]
    # a "done" said before the click was made proves nothing
    assert plan("DO: click 3\nDO: done | yes") == [("click", 3, "")]
    assert plan("DO: done | yes") == [("done", 0, "yes")]


def test_the_copied_name_beats_a_wrong_number():
    items = [NS(name=n) for n in ("One", "Two", "Five", "Edit", "Edit")]
    assert screen_task._meant(1, "five", items) == 3
    assert screen_task._meant(2, "Two", items) == 2
    assert screen_task._meant(5, "Edit", items) == 5  # two alike: the number decides
    assert screen_task._meant(1, "", items) == 1


def test_a_hanging_answer_is_overtaken_by_a_second_question(monkeypatch):
    calls = []

    def chat(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            time.sleep(1)
        return {"content": f"answer {len(calls)}"}

    monkeypatch.setattr(brain, "_chat", chat)
    monkeypatch.setattr(screen_task, "_SLOW", 0.05)
    assert screen_task.ask("?") == "answer 2"


def test_no_ai_is_an_empty_answer_and_stop_ends_the_wait(monkeypatch):
    monkeypatch.setattr(screen_task, "_SLOW", 0.05)
    monkeypatch.setattr(brain, "_chat", lambda *a, **k: 1 / 0)
    assert screen_task.ask("?") == ""
    monkeypatch.setattr(brain, "_chat", lambda *a, **k: time.sleep(1) or {})
    monkeypatch.setattr(d, "HALT", lambda: True)
    began = time.monotonic()
    assert screen_task.ask("?") == "" and time.monotonic() - began < 0.5


# -- reading


def test_a_turning_banner_is_settled_and_a_filling_page_is_not():
    page = [f"film {i}" for i in range(20)]
    settled = screen_task._settled
    assert not settled(None, page)
    assert settled(page, page)
    assert settled(["Banner 1", *page], ["Banner 2", *page])
    assert not settled(page, [*page, "new film"])
    assert not settled(page, [f"result {i}" for i in range(20)])


def test_passwords_are_never_listed(monkeypatch):
    items = [
        d._El("Secret", "Edit", 5, 100, True),
        d._El("", "Edit", 5, 200, False),
        d._El("", "Button", 5, 300, False),
        d._El("OK", "Button", 5, 400, False),
        d._El("New tab", "Button", 5, 20, False),
    ]
    win = NS(ClassName="Chrome_WidgetWin_1", BoundingRectangle=NS(top=0))
    monkeypatch.setattr(screen_task, "_win", lambda h: win)
    monkeypatch.setattr(d, "_snapshot", lambda *a, **k: items)
    assert [e.name for e in screen_task._look(1, 0)] == [screen_task._NAMELESS, "OK"]


# -- a job


def test_a_job_goes_step_by_step_until_the_screen_shows_it(app, monkeypatch, memory):
    app.add("home", "System", "Sound")
    app.add("sound", "Mono audio")
    app.opens = {"Sound": "sound"}
    asked = app.answers(
        monkeypatch,
        "DO: click 2 | Sound",
        "DO: done | Sound settings are open.",
        "YES",
    )
    assert app.job("open the sound settings") == (True, "Sound settings are open.")
    assert app.did == ["click Sound"]
    assert "2. [Button] Sound" in asked[0] and "now there: Mono audio" in asked[1]

    app.page = "home"  # the next job in this app is told what worked
    asked = app.answers(monkeypatch, "DO: fail | no")
    app.job("mono audio on")
    assert "open the sound settings: clicked “Sound”" in asked[0]


def test_what_was_typed_is_not_remembered(memory):
    past = ["typed “my diary” into “Name” + Enter -> now there: x", "clicked “Y”"]
    screen_task._remember("app", "goal", past)
    screen_task._remember("app", "bad", ["click “Z”: not done, it costs money"])
    assert screen_task._hints("app") == "- goal: typed into “Name” + Enter; clicked “Y”"
    past = ["typed “buy milk” into “Text” -> now there: buy milk", "clicked “Milk”"]
    goal = "note milk, and tell “Zoe” 'see you' (the user's own words: note the milk)"
    screen_task._remember("app", goal, past)
    kept = memory.read_text(encoding="utf-8").casefold()
    assert not any(w in kept for w in ("diary", "milk", "zoe", "see you", "own words"))
    for n in range(9):
        screen_task._remember("app", f"goal {n}", ["clicked “Y”"])
    assert len(screen_task._memory()["app"]) == screen_task._JOBS


@pytest.mark.parametrize(
    "name",
    ["Buy now", "Öde", "Şimdi öde", "Şimdi al", "Hemen al", "Donate", "Bağış"]
    + ["Place bid", "Book now", "Start membership", "Get Premium", "Silin"]
    + ["Move to Bin", "Don't save", "Don’t save", "Kaydetme", "Discard changes"]
    + ["Overwrite", "Close account", "Forward", "Forward message", "İlet", "Call"]
    + ["Call Jo", "Video call", "Görüntülü ara", "Sign in", "Log in", "Login"]
    + ["Oturum aç", "Giriş yap", "Continue with Google", "Reddet ve sil"]
    + ["Buy now", "Rent HD $3.99", "Satın al", "₺49", "9.99 EUR", "Start free trial"]
    + [
        "Join Prime",
        "More ways to watch",
        "Delete",
        "Sil",
        "SİL",
        "Send",
        "Gönder",
        "Allow",
        "Shut down",
    ],
)
def test_what_costs_deletes_or_sends_is_never_pressed(app, monkeypatch, name):
    app.add("home", name)
    asked = app.answers(monkeypatch, "DO: click 1", "DO: fail | not allowed")
    assert app.job() == (False, "not allowed")
    assert app.did == [] and "not done" in asked[1]


@pytest.mark.parametrize(
    "name",
    ["Play", "Oynat", "Continue", "Current", "Country", "Fast forward"]
    + ["Forward 10 seconds", "Call of Duty", "Silver", "Bilet", "Kaydet", "Araba"],
)
def test_ordinary_names_are_free(name):
    assert screen_safety.refuse(name) == ""


@pytest.mark.parametrize("name", ["Yes", "OK", "Evet", "Tamam", "Yes, do it"])
def test_a_bare_yes_is_judged_by_what_the_window_says(app, name):
    def tap(*texts):
        app.shows = {"home": list(texts)}
        app.did.clear()
        return screen_task._act(1, "click", 1, name, app.items())

    app.add("home", name, "Cancel")
    assert "nothing here says" in tap()
    for grave in (
        "Do you want to delete this file?",
        "Bu dosya silinsin mi?",
        "This can't be undone, go on?",
        "You will be charged today",
        "Mesaj gönderilecek, emin misiniz?",
    ):
        assert "only the user" in tap(grave) and app.did == []
    assert "clicked" in tap("The sound was changed to stereo.")
    app.add("home", "Delete")
    assert "not done" in tap("The sound was changed to stereo.")


def test_ara_is_search_or_a_call_by_the_program(app, monkeypatch):
    app.add("home", "Ara")
    assert "clicked" in screen_task._act(1, "click", 1, "Ara", app.items())
    monkeypatch.setattr(screen_safety, "process", lambda h: "whatsapp")
    assert "a call" in screen_task._act(1, "click", 1, "Ara", app.items())


def test_what_lies_under_the_pointer_is_judged_too(app, monkeypatch):
    app.add("home", "More")
    monkeypatch.setattr(screen_task, "_under", lambda x, y: ["More", "Rent for $4"])
    app.answers(monkeypatch, "DO: click 1", "DO: fail | no")
    app.job()
    assert app.did == []


def test_closed_windows_are_left_alone(app, monkeypatch):
    app.add("home", "OK")
    app.answers(monkeypatch)
    monkeypatch.setattr(screen_safety, "closed", lambda w: True)
    assert app.job()[0] is False and app.did == []


@pytest.mark.parametrize(
    "exe, ours, shut",
    [
        ("systemsettings", False, False),
        ("chrome", False, False),
        ("powershell", False, True),
        ("explorer", False, True),
        ("wsl", False, True),
        ("bash", False, True),
        ("alacritty", False, True),
        ("wezterm-gui", False, True),
        ("putty", False, True),
        ("code", False, True),
        ("protonpass", False, True),
        ("proton pass", False, True),
        ("nordpass", False, True),
        ("enpass", False, True),
        ("", False, True),
        ("chrome", True, True),
    ],
)
def test_which_windows_are_closed(monkeypatch, exe, ours, shut):
    monkeypatch.setattr(screen_safety, "process", lambda h: exe)
    monkeypatch.setattr(d, "_ours", lambda h: ours)
    assert screen_safety.closed(NS(NativeWindowHandle=1)) is shut


# -- typing and keys


def test_search_opens_the_box_types_and_presses_enter(app, monkeypatch):
    app.add("home", "Search")
    app.add("box", "Search for titles", kind="Edit")
    app.opens = {"Search": "box"}
    assert "typed “Shrek”" in screen_task._act(1, "search", 1, "Shrek", app.items())
    assert app.did == [
        "click Search",
        "click Search for titles",
        "ctrl+a",
        "type Shrek",
        "enter",
    ]


def test_nothing_is_typed_without_a_box_or_beside_a_password(app):
    app.add("home", "Shrek", kind="Hyperlink")
    assert "typed nothing" in screen_task._act(1, "search", 1, "Shrek", app.items())
    app.focused = ("Name", "Edit")
    app.pages["home"].append(d._El("Pass", "Edit", 5, 5, True))
    assert "password" in screen_task._act(1, "type", 0, "Shrek", app.items())
    assert not any("type" in x for x in app.did)


def test_enter_is_not_pressed_where_it_could_send(app, monkeypatch):
    app.focused = ("Message", "Edit")
    did = screen_task._act(1, "search", 0, "hello", [])
    assert "Enter not pressed" in did and app.did == ["type hello"]


@pytest.mark.parametrize(
    "name, fine",
    [
        ("Search for titles", True),
        ("Address and search bar", True),
        ("Web address", True),
        ("Adres çubuğu", True),
        ("Film ara", True),
        ("Email address", False),
        ("E-posta adresi", False),
        ("Teslimat adresi", False),
        ("Delivery address", False),
        ("Address", False),
        ("Search or send a message", False),
        ("Find and replace", False),
        ("Name", False),
        ("", False),
    ],
)
@pytest.mark.parametrize("cls", ["App", "Chrome_WidgetWin_1"])
def test_enter_only_in_a_search_or_address_box(app, name, fine, cls):
    app.win.ClassName = cls
    app.focused = (name, "Edit")
    said = screen_task._act(1, "key", 0, "enter", [])
    assert (app.did == ["enter"]) is fine and ("not done" in said) is not fine


def test_enter_outside_a_box_needs_a_window_without_one(app):
    app.add("home", "Five", "Clear", "Equals")  # a calculator
    assert screen_task._act(1, "key", 0, "enter", []) == "pressed enter"
    app.add("home", "Delete")  # a dialog: Enter presses its button
    assert "not done" in screen_task._act(1, "key", 0, "enter", [])
    app.pages["home"].clear()
    app.add("home", "Message", kind="Edit")
    assert "could send" in screen_task._act(1, "key", 0, "enter", [])
    assert app.did == ["enter"]


@pytest.mark.parametrize("held", ["Jo", None])
def test_a_box_that_holds_text_or_cannot_be_read_is_left(app, held):
    app.focused, app.held = ("Name", "Edit"), {"Name": held}
    assert "not done" in screen_task._act(1, "type", 0, "Al", []) and app.did == []
    app.focused, app.held = ("Search", "Edit"), {"Search": held}
    screen_task._act(1, "type", 0, "Al", [])
    assert app.did == ["ctrl+a", "type Al"]


def test_a_note_is_added_to_not_overwritten(app):
    app.focused = ("Text", "Document")
    screen_task._act(1, "type", 0, "milk", [])
    assert app.did == ["ctrl+end", "type milk"]


@pytest.mark.parametrize("combo", ["delete", "alt+f4", "win+r", "ctrl+a", "x"])
def test_other_keys_are_not_allowed(app, combo):
    assert "not allowed" in screen_task._act(1, "key", 0, combo, [])
    assert app.did == []


def test_enter_on_a_button_is_a_click_on_it(app, monkeypatch):
    app.focused = ("Delete all", "Button")
    assert "not done" in screen_task._act(1, "key", 0, "enter", [])
    assert "not done" in screen_task._act(1, "key", 0, "space", [])
    app.focused = ("Play", "Button")
    assert screen_task._act(1, "key", 0, "enter", []) == "pressed enter"
    assert app.did == ["enter"]


def test_the_box_with_the_keyboard(monkeypatch):
    box = NS(ControlTypeName="EditControl", IsPassword=False, Name="Search")
    monkeypatch.setattr(d, "_front", lambda: 1)
    monkeypatch.setattr("uiautomation.GetFocusedControl", lambda: box)
    assert screen_task._box(1) == ("Search", "Edit")
    for name in ("PIN", "Card number", "Payment", "Verification code", "IBAN"):
        box.Name = name
        assert screen_task._box(1) is None
    box.Name, box.IsPassword = "Search", True
    assert screen_task._box(1) is None
    box.IsPassword = False
    monkeypatch.setattr(d, "_front", lambda: 2)  # another window came up
    assert screen_task._box(1) is None


# -- the user comes first


def test_the_users_hand_makes_it_wait_and_look_again(app, monkeypatch):
    app.add("home", "Play")
    touches = iter([1, 2])  # touched after the screen was read
    monkeypatch.setattr(screen_task, "_last_touch", lambda: next(touches, 2))
    asked = app.answers(monkeypatch, "DO: click 1", "DO: fail | changed my mind")
    app.job()
    assert app.did == [] and len(asked) == 2


def test_a_user_who_goes_on_keeps_the_mouse(app, monkeypatch):
    app.add("home", "Play")
    ticks = iter(range(10**6))
    monkeypatch.setattr(screen_task, "_last_touch", lambda: next(ticks))
    app.answers(monkeypatch, "DO: click 1")
    assert app.job() == (False, "You are using the PC, so I left it to you.")
    assert app.did == []


def test_a_row_of_steps_ends_when_something_new_comes_up(app, monkeypatch):
    app.add("home", "One", "Two", "Three")
    app.add("dialog", "One", "Two", "Three", "Are you sure?")
    app.opens = {"Two": "dialog"}
    row = "DO: click 1\nDO: click 2\nDO: click 3"
    app.answers(monkeypatch, row, "DO: fail | a question came up")
    app.job()
    assert app.did == ["click One", "click Two"]


def test_stop_while_the_ai_thinks(app, monkeypatch):
    app.add("home", "Play")

    def ask(prompt):
        app.halt = True
        return "DO: click 1"

    monkeypatch.setattr(screen_task, "ask", ask)
    assert app.job() == (False, "Stopped.") and app.did == []


# -- done?


def test_a_number_that_is_not_on_the_screen_is_not_believed(app, monkeypatch):
    app.add("home", "Equals")
    app.shows = {"home": ["Display is 888"]}
    done = "DO: done | 125 times 8 is 1000"
    asked = app.answers(monkeypatch, done, "DO: done | It shows 888")
    assert app.job("125 times 8") == (True, "It shows 888")
    assert "1000 is nowhere on the screen" in asked[1]


def test_a_number_in_a_browser_page_is_looked_for_too(app, monkeypatch):
    app.win.ClassName = "Chrome_WidgetWin_1"
    app.add("home", "Convert")
    monkeypatch.setattr(screen_task, "_written", lambda h: [])
    monkeypatch.setattr(screen_task, "_all_text", lambda h: ["That is 1.250 euros"])
    app.answers(monkeypatch, "DO: done | 999 euros", "DO: done | 1250 euros")
    assert app.job("how much is it") == (True, "1250 euros")


def test_a_claim_without_a_new_number_gets_a_second_look(app, monkeypatch):
    app.add("home", "Mono audio")
    asked = app.answers(
        monkeypatch,
        "DO: done | Volume is 40",
        "NO | it shows no volume",
        "DO: done | Volume is 40",
        "",  # no answer is no yes
        "DO: done | Volume is 40",
        "YES",
    )
    assert app.job("volume to 40") == (True, "Volume is 40")
    assert "it shows no volume" in asked[2] and "doesn't show it" in asked[4]


def test_nothing_private_in_the_log(app, monkeypatch, caplog):
    app.focused = ("Name", "Edit")
    app.add("home", "Name", kind="Edit")
    app.answers(monkeypatch, "DO: type 0 | Zeynep", "DO: fail | no")
    with caplog.at_level("INFO"):
        app.job("fill in Zeynep")
    assert "typed into" in caplog.text and "Zeynep" not in caplog.text


def test_done_needs_the_effect_and_the_right_title(app, monkeypatch):
    app.add("home", "Play")
    effect = [False, False, True, True, True, True]
    asked = app.answers(
        monkeypatch,
        "DO: done | Shrek",  # nothing plays yet
        "DO: done | Shrek",
        "OTHER | Shrek 2",
        "DO: done | Shrek",
        "SAME",
    )
    ok = app.job("play Shrek", check=lambda: effect.pop(0) if effect else True)
    assert ok == (True, "Shrek")
    assert "effect is not there yet" in asked[1] and "“Shrek 2”" in asked[3]


def test_three_wrong_dones_are_the_end(app, monkeypatch):
    app.add("home", "Play")
    app.answers(monkeypatch, *["DO: done | yes"] * 3)
    ok, text = app.job(check=lambda: False)
    assert not ok and "doesn't show it" in text


def test_a_page_lost_while_reading_is_read_again(monkeypatch):
    from comtypes import COMError

    calls = []

    def steps(window, goal, app, check, end, past):
        calls.append(list(past))
        past.append("clicked “Play”")
        if len(calls) < 3:
            raise COMError(-2147220991, "event", (None, None, None, 0, None))
        return True, "ok"

    monkeypatch.setattr(screen_task, "_steps", steps)
    monkeypatch.setattr(screen_task, "time", NS(sleep=lambda s: 0, monotonic=lambda: 0))
    assert screen_task.work(lambda: 1, "g") == (True, "ok")
    assert calls[2] == ["clicked “Play”"] * 2


def test_the_tool_opens_the_app_and_answers_the_user_itself(app, monkeypatch):
    from ultron.server import pc_control

    opened = []
    monkeypatch.setattr(d, "_window", lambda name: app.win if opened else None)
    monkeypatch.setattr(pc_control, "run", lambda n, a, s: opened.append(a["name"]))
    monkeypatch.setattr(screen_safety, "process", lambda h: "systemsettings")
    monkeypatch.setattr(screen_jobs, "run", lambda work: work())
    app.add("home", "Sound")
    app.add("sound", "Mono audio")
    app.opens = {"Sound": "sound"}
    app.answers(monkeypatch, "DO: click 1", "DO: done | It is open.", "YES")
    args = {"app": "Settings", "goal": "open sound"}
    assert screen_task.run("screen_task", args, "") == {"final": "It is open."}
    assert opened == ["Settings"] and "systemsettings" in screen_task._memory()
    assert "Say what" in screen_task.run("screen_task", {}, "")


# -- one job at a time, and stop


@pytest.fixture
def esc(monkeypatch):
    from ultron.server import pilot_mode

    watcher = NS(why="", quiet_until=0.0, close=lambda: None)
    monkeypatch.setattr(pilot_mode, "_Stop", lambda: watcher)
    monkeypatch.setattr(d, "HALT", lambda: False)
    return watcher


def _until_halt():
    end = time.monotonic() + 5
    while not d.HALT() and time.monotonic() < end:
        time.sleep(0.01)
    return "finished"


def _busy(out):
    job = threading.Thread(target=lambda: out.append(screen_jobs.run(_until_halt)))
    job.start()
    while not screen_jobs.running():
        time.sleep(0.01)
    return job


def test_stop_ends_the_job_and_the_next_one_runs(esc):
    out = []
    job = _busy(out)
    assert "still working" in screen_jobs.run(lambda: "second")
    said = list(brain.reply_events("t", [{"role": "user", "content": "Stop it!"}]))
    job.join(3)
    assert said == ["Stopping."] and out == ["Stopped."]
    assert not screen_jobs.running() and not d.HALT()
    assert screen_jobs.run(lambda: "third") == "third"


def test_hanging_up_on_the_reply_ends_the_job(esc):
    import asyncio

    out, sent = [], []

    def reply():
        out.append(screen_jobs.run(_until_halt))
        yield out[0]

    async def receive():
        while not screen_jobs.running():
            await asyncio.sleep(0.01)
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "asgi": {"spec_version": "2.3"}}
    asyncio.run(brain._ReplyStream(reply())(scope, receive, send))
    assert out == ["Stopped."]


def test_esc_twice_ends_it_but_its_own_esc_does_not(esc, monkeypatch):
    out, keys = [], []
    monkeypatch.setattr(d, "press", keys.append)
    job = _busy(out)
    screen_jobs.press("esc")
    assert keys == ["esc"] and esc.quiet_until > time.time()
    esc.why = "You pressed Esc twice, so I stopped."
    job.join(3)
    assert out == [esc.why]


def test_an_error_frees_the_mouse(esc):
    with pytest.raises(ZeroDivisionError):
        screen_jobs.run(lambda: 1 / 0)
    assert screen_jobs.run(lambda: "ok") == "ok"


@pytest.mark.parametrize(
    "said",
    ["stop", "Ultron, stop!", "please cancel that", "dur", "hey ultron stop"]
    + ["okay stop", "Tamam, dur.", "yeter", "iptal et", "enough"],
)
def test_words_that_stop(said):
    assert screen_jobs.STOP_WORDS.fullmatch(said)
    assert not screen_jobs.STOP_WORDS.fullmatch(f"{said} the music at ten")
