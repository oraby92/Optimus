"""Pause, resume or restart everything that plays, whichever app it is in.

Windows keeps a list of all players (web videos, films in installed web apps,
Spotify ...). The media key reaches only one of them, and starts it if it was paused.
"""

from __future__ import annotations

import logging
import re
import subprocess
import sys
import time
from pathlib import Path

_LOG = logging.getLogger(__name__)
_SCRIPT = Path(__file__).with_name("media_sessions.ps1")
_FAILED = (OSError, ValueError, subprocess.TimeoutExpired)
_NOTHING = "Nothing is playing."
_NO_ANSWER = "I couldn't reach the players, so I don't know whether anything stopped."
_paused: list[str] = []  # what pause_all() stopped, for resume()


def available() -> bool:
    return sys.platform == "win32"


def _ask(*args: str) -> list[tuple[str, str, str]]:
    """(app id, Playing/Paused/..., the script's answer) for every player."""
    done = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass"]
        + ["-File", str(_SCRIPT), *args],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if done.returncode:
        raise OSError(done.stderr[-200:])
    rows = [line.rsplit("|", 2) for line in done.stdout.splitlines()]
    return [(r[0], r[1], r[2].strip()) for r in rows if len(r) == 3]


def _label(app: str) -> str:
    """'SpotifyAB.SpotifyMusic_x!Spotify' -> 'SpotifyMusic'."""
    return re.split(r"[_!]", app.removesuffix(".exe"))[0].strip(".").split(".")[-1]


def _names(apps: list[str]) -> str:
    return ", ".join(dict.fromkeys(_label(a) for a in apps))


def pause_all() -> str:
    """Pause every player, then look again: only what really stopped is reported."""
    try:
        was = [app for app, state, _ in _ask("-Pause") if state == "Playing"]
        if not was:
            return _NOTHING
        time.sleep(1)
        still = [app for app, state, _ in _ask() if state == "Playing"]
    except _FAILED as exc:
        _LOG.warning("Players could not be read: %s", exc)
        return _NO_ANSWER
    stopped = [app for app in was if app not in still]
    _paused[:] = dict.fromkeys([*_paused, *stopped])
    said = [f"Paused: {_names(stopped)}."] if stopped else []
    if still:
        said.append(f"Still playing: {_names(still)}.")
    return " ".join(said)


def resume() -> str:
    """Go on with what pause_all() stopped, and nothing else."""
    if not _paused:
        return "There is nothing that I paused."
    try:
        rows = _ask("-Resume", ";".join(_paused))
    except _FAILED as exc:
        _LOG.warning("Players could not be resumed: %s", exc)
        rows = []
    went = [app for app, _, ok in rows if ok == "True"]
    if not went:
        return "I couldn't resume it."
    left = [app for app in _paused if app not in went]
    _paused[:] = left
    said = f"Playing again: {_names(went)}."
    return f"{said} Still paused: {_names(left)}." if left else said


def _positions() -> list[tuple[str, str, int]]:
    """(app id, state, second it is at or -1 when unknown) for every player."""
    return [
        (app, state, int(at.partition(";")[0])) for app, state, at in _ask("-Where")
    ]


def restart() -> str:
    """Take what plays back to its beginning, and look whether it went there."""
    try:
        found = _positions()
        on = [app for app, state, _ in found if state == "Playing"]
        on = on or [app for app, _, _ in found if app in _paused]
        if not on:
            return _NOTHING
        if len(on) > 1:
            return f"Which one? Playing now: {_names(on)}."
        before = next(at for app, _, at in found if app == on[0])
        took = any(
            app == on[0] and ok == "True" for app, _, ok in _ask("-Restart", on[0])
        )
        for _ in range(5 if took else 0):  # a film needs a moment to load its beginning
            time.sleep(1)
            now = next((at for app, _, at in _positions() if app == on[0]), -1)
            if 0 <= now < min(30, before + 1):
                return f"Started from the beginning: {_names(on)}."
        if took and before < 0:
            return (
                f"I asked {_names(on)} to start over, but it doesn't say where it is."
            )
    except _FAILED as exc:
        _LOG.warning("Player could not be restarted: %s", exc)
        return "I couldn't take it back to the beginning."
    return f"{_names(on)} didn't go back to the beginning."
