"""pc_state runs only the queries written in the file and never makes up an answer."""

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from ultron.server import pc_state, ultron_brain


@pytest.fixture
def windows(monkeypatch):
    """A pretend PowerShell that remembers what it was asked."""
    asked = []

    def run(command, **kw):
        asked.append(command[-1])
        out = "Drive=C; FreeGB=12\r\n\r\nDrive=D; Label=me@example.com\r\n"
        return SimpleNamespace(stdout=out, stderr="", returncode=0)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(sys, "platform", "win32")
    return asked


def _ask(**args):
    return pc_state.run("pc_state", args, "")


def test_it_answers_with_what_windows_said(windows):
    got = _ask(topics=["disks"])
    assert "Drive=C; FreeGB=12" in got["data"]["disks"]
    assert "example.com" not in got["data"]["disks"]
    assert "Get-Volume" in windows[0]


def test_what_the_model_writes_is_never_run(windows):
    got = _ask(topics=["disks; Remove-Item C:\\"], find="$(calc)")
    assert got.startswith("No such topic") and not windows
    got = _ask(topics=["disks"], find="$(calc)")
    assert "calc" not in windows[0]
    assert got["data"]["disks"] == "(no line with '$(calc)')"


def test_find_keeps_the_whole_record(windows):
    got = _ask(topics=["disks"], find="drive=c")
    assert got["data"]["disks"] == "Drive=C; FreeGB=12"


def test_a_long_list_says_that_it_was_cut():
    lines = [f"Status=Running; Name=service {n}" for n in range(200)]
    got = pc_state._fit(lines, 900)
    kept = got.splitlines()
    assert len(got) < 950 and kept[:-1] == lines[: len(kept) - 1]
    assert kept[-1] == f"(cut: {200 - len(kept) + 1} more lines; use find)"


@pytest.mark.skipif(sys.platform != "win32", reason="needs PowerShell")
def test_failing_is_not_the_same_as_finding_nothing(monkeypatch):
    broken = ["Get-NoSuchThing", "Get-Item HKCU:\\ | Select-Object Name"]
    monkeypatch.setitem(pc_state._TOPICS, "disks", broken)
    monkeypatch.setitem(pc_state._TOPICS, "screen", ["Get-Alias | Where-Object { 0 }"])
    assert pc_state._read("disks") == [
        "(could not be read)",
        "Name=HKEY_CURRENT_USER",
    ]
    assert pc_state._read("screen") == ["(Windows lists nothing here)"]


def test_every_query_only_reads():
    first = [q.split()[0] for qs in pc_state._TOPICS.values() for q in qs]
    assert all(word.startswith("Get-") for word in first)


def test_a_question_windows_does_not_answer(windows, monkeypatch):
    def slow(*a, **k):
        raise subprocess.TimeoutExpired("powershell", 25)

    monkeypatch.setattr(subprocess, "run", slow)
    assert "could not be read" in _ask(topics=["general"])["data"]["general"]


def test_other_systems_say_so(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("ran"))
    assert _ask(topics=["disks"]) == "That works on Windows only so far."


@pytest.mark.skipif(sys.platform != "win32", reason="the brain loads Windows parts")
def test_the_brain_offers_it_and_marks_the_answer_untrusted(windows):
    names = [t["function"]["name"] for t in ultron_brain._all_tools()]
    assert "pc_state" in names
    said = ultron_brain._run_tool("t", "pc_state", {"topics": ["disks"]}, "")
    assert "Drive=C; FreeGB=12" in said and "Windows" in said
    assert json.dumps("untrusted")[1:-1] in said.lower()
