"""The volume tool reads and sets what Windows really has, and never guesses."""

import subprocess
import sys

import pytest

from ultron.server import assistant_tools as tools

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows volume")


@pytest.fixture
def speakers(monkeypatch):
    from ultron.server import volume

    now = {"level": 34, "muted": True}

    def put(level=None, muted=None):
        if level is not None:
            now["level"] = max(0, min(level, 100))
        if muted is not None:
            now["muted"] = muted
        return now["level"], now["muted"]

    monkeypatch.setattr(volume, "put", put)
    monkeypatch.setattr(volume, "get", put)
    monkeypatch.setattr(tools, "_tap", lambda *a: pytest.fail("a key was pressed"))
    return now


def _do(action, **args):
    return tools.run("media_control", {"action": action, **args}, "")


def test_the_volume_is_read_and_set_without_key_taps(speakers):
    assert _do("get_volume") == "Volume is 34% now, muted."
    assert _do("volume_up") == "Volume is 44% now."  # turning it up also unmutes
    assert _do("set_volume", level=250) == "Volume is 100% now."
    assert _do("mute") == _do("mute") == "Volume is 100% now, muted."  # no toggle
    assert _do("unmute") == "Volume is 100% now."


def test_without_a_sound_device_the_keys_do_it_and_nothing_is_made_up(monkeypatch):
    from ultron.server import volume

    def none(*args, **kwargs):
        raise OSError("no sound device")

    tapped = []
    monkeypatch.setattr(volume, "get", none)
    monkeypatch.setattr(tools, "_tap", lambda *a: tapped.append(a))
    assert "can't read" in _do("get_volume")
    assert "changed nothing" in _do("unmute") and not tapped
    assert _do("set_volume", level=40) == "Volume set to about 40%."
    assert tapped


def test_unmute_is_not_sent_as_mute():
    from ultron.server.ultron_brain import _INSTANT

    def action(said):
        hits = (made(m) for rx, made in _INSTANT if (m := rx.fullmatch(said)))
        return next(hits)[1]["action"]

    assert (action("mute"), action("unmute the sound")) == ("mute", "unmute")


def test_a_volume_command_leaves_its_thread_in_the_mode_screen_jobs_need():
    """Asked for before any screen job, so nothing else has set the COM mode yet."""
    code = """
import ctypes, threading

def job():
    from ultron.server import volume  # loaded by the command itself, on its own thread
    try:
        volume.get()
    except OSError:
        pass  # no sound device: the thread is set up all the same
    kind, more = ctypes.c_int(-1), ctypes.c_int()
    ctypes.windll.ole32.CoGetApartmentType(ctypes.byref(kind), ctypes.byref(more))
    print("MTA" if kind.value == 1 else f"other {kind.value}")

t = threading.Thread(target=job)
t.start()
t.join()
"""
    ran = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120
    )
    assert ran.stdout.strip() == "MTA", ran.stderr
