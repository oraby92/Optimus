"""Apps from the Start menu, Microsoft Store ones too."""

from __future__ import annotations

import subprocess
import threading
import time
from types import SimpleNamespace

import pytest

from ultron.server import pc_control
from ultron.server import ultron_brain as b


@pytest.fixture
def listing(monkeypatch: pytest.MonkeyPatch):
    """A PC whose Start menu list takes until ``release`` is set."""
    release, runs = threading.Event(), []

    def run(cmd, **kw):
        runs.append(cmd)
        release.wait(5)
        return SimpleNamespace(stdout=b'[{"Name": "Spotify", "AppID": "Sp.x!Spotify"}]')

    monkeypatch.setattr(pc_control, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(pc_control.subprocess, "run", run)
    monkeypatch.setattr(
        pc_control, "_START_APPS", {"at": None, "apps": {}, "reading": None}
    )
    yield SimpleNamespace(release=release, runs=runs)
    release.set()
    if reading := pc_control._START_APPS["reading"]:
        reading.join(5)


def test_the_instant_path_never_waits_for_the_list(listing, monkeypatch) -> None:
    monkeypatch.setattr(pc_control, "_start_menu_shortcuts", dict)
    monkeypatch.setattr(b, "_run_tool", lambda conv, name, args, said: "Opened it.")
    start = time.monotonic()
    assert b._instant("t", "open wikipedia") is None
    assert b._instant("t", "open spotify") is None  # not read yet: the AI's turn
    assert time.monotonic() - start < 1
    listing.release.set()
    pc_control._START_APPS["reading"].join(5)
    assert b._instant("t", "open spotify") == "Opened it."
    assert b._instant("t", "open wikipedia") is None
    assert len(listing.runs) == 1


def test_an_old_list_serves_while_a_new_one_is_read(listing) -> None:
    listing.release.set()
    assert "spotify" in pc_control._start_apps()
    listing.release.clear()
    pc_control._START_APPS["at"] -= 601
    assert "spotify" in pc_control._start_apps()  # waiting is for the first list only
    assert len(listing.runs) == 2


def test_a_store_app_opens_by_its_exact_id(listing, monkeypatch) -> None:
    listing.release.set()
    started: list[list[str]] = []
    monkeypatch.setattr(subprocess, "Popen", started.append)
    monkeypatch.setattr(pc_control, "_wait_window", lambda key, seconds: True)
    assert pc_control._open_start_app("spotify") == "Opened Spotify."
    assert started == [["explorer.exe", "shell:AppsFolder\\Sp.x!Spotify"]]
    assert pc_control._open_start_app("spot") is None  # half a word is a guess
    monkeypatch.setattr(pc_control, "_wait_window", lambda key, seconds: False)
    assert "can't see its window" in pc_control._open_start_app("spotify")
