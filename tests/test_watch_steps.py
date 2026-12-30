"""Watching a job done by hand, with fakes: no real screen, mouse or keyboard."""

from __future__ import annotations

import sys
import threading
from types import SimpleNamespace

import pytest

from ultron.server import watch_steps as ws

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


class C:
    def __init__(self, name="", kind="Button", parent=None, kids=(), **more):
        self.Name, self.ControlTypeName = name, kind + "Control"
        self.parent, self.kids = parent, list(kids)
        self.__dict__.update(more)

    def GetParentControl(self):
        return self.parent

    def GetChildren(self):
        return self.kids


def thing(name="Save", kind="Button"):
    return {"app": "notepad", "window": "Note", "name": name, "kind": kind}


def box(text="", id=1, name="Search", kind="Edit", secret=False):
    return {**thing(name, kind), "id": id, "text": text, "secret": secret}


def click(s, t, x=10, y=10, what=None, button="left"):
    s.down(button, t, x, y, what or thing())
    s.up(button, x, y)


def said(s):
    return [x["step"] for x in s.steps]


def test_naming():
    assert ws._named(C("  Save \n as ")) == ("Save as", "Button")
    assert ws._named(C("", "Image", C("", "Group", C("Play", "ListItem")))) == (
        "Play",
        "ListItem",
    )
    page = C("Whole page", "Document")
    assert ws._named(C("", "Group", page, [C("Hello"), C("there")])) == (
        "Hello there",
        "Group",
    )
    assert ws._named(C("", "Group", page)) == ("(no name)", "Group")
    assert len(ws._named(C("x" * 200))[0]) == 70


def test_clicks_double_right():
    s = ws.Steps()
    click(s, 1.0)
    click(s, 1.3, 13, 10, thing("New screen"))
    click(s, 3.0)
    click(s, 3.2, 40, 10)
    click(s, 5.0, button="right")
    assert said(s) == [
        "double-clicked “Save” [Button]", "clicked “Save” [Button]",
        "clicked “Save” [Button]", "right-clicked “Save” [Button]",
    ]  # fmt: skip
    assert s.steps[0] == {
        "app": "notepad",
        "window": "Note",
        "step": "double-clicked “Save” [Button]",
        "t": 1.0,
    }


def test_drag():
    s = ws.Steps()
    s.down("left", 1, 10, 10, thing("A"))
    assert s.dragged("left", 100, 10)
    s.up("left", 100, 10, thing("B"))
    s.down("left", 2, 10, 10, thing("A"))
    s.up("left", 100, 10, None)  # dropped on a window that may not be watched
    assert said(s) == ["dragged “A” onto “B”"]


def test_typed_comes_before_what_ended_it():
    s = ws.Steps()
    s.focus(1, box("old"))
    s.focus(2, box("hel"))
    s.reread(2.1, box("hello"))
    s.key("enter", 2.1, thing())
    s.focus(2.5, box("result"))  # what the app made of it isn't typing
    s.focus(3, box("bye"))
    click(s, 4)
    assert said(s) == [
        "typed “hello” into “Search”", "pressed enter",
        "typed “bye” into “Search”", "clicked “Save” [Button]",
    ]  # fmt: skip


def test_sending_that_empties_the_box_keeps_the_text():
    s = ws.Steps()
    s.focus(1, box())
    s.focus(2, box("hello"))
    s.reread(2.1, box(""))
    s.key("enter", 2.1, thing())
    assert said(s)[0] == "typed “hello” into “Search”"


def test_document_only_the_added_part():
    s = ws.Steps()
    s.focus(1, box("one three", kind="Document"))
    s.focus(2, box("one two three", kind="Document"))
    s.key("ctrl+s", 3, thing())
    s.focus(4, box("one two three four", kind="Document"))
    s.focus(5, None)
    assert said(s) == [
        "typed “two” into “Search”",
        "pressed ctrl+s",
        "typed “four” into “Search”",
    ]


def test_password_is_never_stored():
    s = ws.Steps()
    s.focus(1, box(secret=True, name="Key"))
    s.focus(2, box("hunter2", name="Key"))  # "show password"
    s.focus(3, box("other", id=2))
    assert said(s) == ["typed a password into “Key” (left out)"]
    assert "hunter2" not in repr(vars(s))


def test_long_text_is_not_cut_short():
    s = ws.Steps()
    for id, text in ((1, "x" * 200), (2, "x" * 201)):
        s.focus(1, box(id=id))
        s.focus(2, box(text, id=id))
        s.focus(3, None)
    assert said(s)[0] == f"typed “{'x' * 200}” into “Search”"
    assert said(s)[1] == "typed more than 200 letters into “Search”"
    book = box("x" * ws._READ, id=3, kind="Document")  # changed further down, maybe
    s.focus(1, book)
    s.focus(2, book)
    s.focus(3, None)
    assert "too long a text to follow" in said(s)[2]


@pytest.mark.parametrize(
    "label",
    ["Verification code", "One-time code", "Security code", "Doğrulama kodu"]
    + ["Güvenlik kodu", "Credit card", "Kart no", "IBAN", "SSN", "TC Kimlik No"]
    + ["API key", "Recovery phrase", "TC", "PIN", "Şifre", "ŞİFRE", "Password"],
)
def test_labels_that_are_secret(label):
    assert ws.safety.SECRET.search(label.replace("İ", "i"))
    for free in ("Name", "Search", "Postcode", "Shopping", "Etc", "Kartal", "Tcl"):
        assert not ws.safety.SECRET.search(free)


@pytest.fixture
def watcher(monkeypatch):
    import uiautomation as auto

    w = ws._Watcher()  # its thread is not started
    w.u32 = SimpleNamespace(GetForegroundWindow=lambda: 7, WindowFromPoint=lambda p: 7,
                            GetAncestor=lambda h, k: 7)  # fmt: skip
    monkeypatch.setattr(auto, "ControlFromHandle", lambda h: C("Secret", "Window"))
    monkeypatch.setattr(auto, "ControlFromPoint", lambda x, y: C("OK"))
    monkeypatch.setattr(ws.safety, "process", lambda h: "app")
    monkeypatch.setattr(ws.safety, "closed", lambda win: False)
    return w


@windows_only
def test_forbidden_window_is_skipped(watcher, monkeypatch):
    monkeypatch.setattr(ws.safety, "closed", lambda win: True)
    assert watcher.thing(1, 1) is None
    assert watcher.read(C("Name", "Edit")) is None  # not even IsPassword was asked
    s = ws.Steps()
    s.down("left", 1, 1, 1, None)
    s.up("left", 1, 1)
    s.key("enter", 2, None)
    assert s.steps == []


@windows_only
def test_reading_a_box(watcher):
    class Value:
        IsReadOnly, Value = False, "text"

    def boom(_):
        raise AssertionError("a password was read")

    edit = C(
        "Name",
        "Edit",
        IsPassword=False,
        GetPattern=lambda p: Value,
        GetRuntimeId=lambda: [1],
    )
    assert watcher.read(edit)["text"] == "text"
    edit.GetPattern = boom
    for edit.Name in ("PIN", "Card number", "Parola"):  # by its label alone
        assert watcher.read(edit)["secret"]
    edit.IsPassword, edit.Name = True, "Name"
    assert watcher.read(edit)["secret"] and watcher.read(edit)["text"] == ""
    assert watcher.thing(1, 1) == {
        "app": "app",
        "window": "Secret",
        "name": "OK",
        "kind": "Button",
    }


def _keyboard(watcher, monkeypatch, state):
    watcher.u32.GetAsyncKeyState = lambda vk: state.get(vk, 0)
    watcher.keys(1.0)
    return said(watcher.steps)


@windows_only
def test_letters_count_only_with_ctrl(watcher, monkeypatch):
    s, down = 0x53, -0x8000
    assert _keyboard(watcher, monkeypatch, {s: down}) == []
    assert (
        _keyboard(watcher, monkeypatch, {s: down, 0x11: down, 0x12: down}) == []
    )  # AltGr
    assert (
        _keyboard(watcher, monkeypatch, {s: 1, 0x11: down}) == []
    )  # written before ctrl
    assert _keyboard(watcher, monkeypatch, {s: down, 0x11: down}) == ["pressed ctrl+s"]
    assert _keyboard(watcher, monkeypatch, {s: down, 0x11: down}) == [
        "pressed ctrl+s"
    ]  # held


@windows_only
def test_stop_flushes(monkeypatch):
    def run(self):
        self.steps.focus(1, box())
        self.steps.focus(2, box("hello"))
        ready.set()
        self.ending.wait(5)

    ready = threading.Event()
    monkeypatch.setattr(ws._Watcher, "run", run)
    assert ws.stop() == []
    ws.start()
    assert ready.wait(5) and ws.recording()
    first = ws._current
    ws.start()
    assert ws._current is first
    assert [x["step"] for x in ws.stop()] == ["typed “hello” into “Search”"]
    assert not ws.recording() and ws.stop() == []
