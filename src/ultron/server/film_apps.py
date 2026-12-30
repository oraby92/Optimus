"""Play a film or series by name in Disney+ or Prime Video (screen_task does the steps).

The site has to be installed as an app of its own from Chrome or another Chromium
browser, and signed in. Nothing here knows the pages: only how to tell the app's window
and whether something really plays in it.
"""

from __future__ import annotations

import ctypes
import re
import time
from collections.abc import Sequence
from typing import Any

_APPS = {  # key: (name, what its window's title looks like)
    "disney": ("Disney+", re.compile(r"\bDisney\+$")),
    "prime": ("Prime Video", re.compile(r"^Prime Video\b")),
}
# A tab in an ordinary browser window ends in the browser's name instead.
_TAB = re.compile(r"(Google Chrome|Microsoft\W+Edge|Brave|Opera|Vivaldi)$")
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "play_film",
            "description": "Find a film or series by name in Disney+ or Prime Video "
            "and play it. It opens the app, searches, picks the title and presses play "
            "by itself; it refuses buttons for buying or renting. When the user names "
            "no app, leave 'app' out: it finds out which one has it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app": {"type": "string", "enum": list(_APPS)},
                    "title": {
                        "type": "string",
                        "description": "The title, with its number if it has one",
                    },
                },
                "required": ["title"],
            },
        },
    }
]
NAMES = {t["function"]["name"] for t in TOOLS}

_GOAL = """Play "{title}"{also} in this app. The title may have been misheard: work \
out which film or series is meant. Search for it unless it is on screen; if the app \
doesn't have it, or only for rent or sale, fail and say which. A number in the title \
means that part of the series, not another one. Don't settle for a trailer or a \
different title. \
If a profile must be chosen, take the first one; if that asks for a PIN or a password, \
fail and say so. If it can go on where it was left, choose that. As soon as this very \
title plays, answer done with only its name as the app writes it."""


def _hwnd(app: str) -> int:
    """The app's own window, never a tab about it in the browser."""
    from ultron.server import desktop_control as d
    from ultron.server import screen_task

    for hwnd in d._windows(d._BROWSERS):
        title = screen_task._title(hwnd)
        if _APPS[app][1].search(title) and not _TAB.search(title):
            return hwnd
    return 0


def _close(hwnd: int) -> None:
    ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
    time.sleep(2)


def _open(app: str) -> int:
    from ultron.server import desktop_control as d
    from ultron.server import pc_control

    if not _hwnd(app):
        pc_control.run("open_app", {"name": _APPS[app][0]}, "")
        end = time.monotonic() + 15
        while time.monotonic() < end and not _hwnd(app) and not d.HALT():
            time.sleep(0.4)
    return _hwnd(app)


def play(app: str, title: str, names: Sequence[str] = ()) -> tuple[bool, str]:
    """(it plays, what to tell the user). *names*: what else the title is called."""
    from ultron.server import desktop_control as d
    from ultron.server import media_sessions, screen_task

    name = _APPS[app][0]
    # An older film in it: its player covers the page and its sound would pass for ours.
    old = _hwnd(app)
    if old and (screen_task.sounding(old) or media_sessions.players(name)):
        _close(old)
    if not _open(app):
        return False, (
            f"I couldn't open {name}. Install it as an app from your browser's menu "
            "and sign in first."
        )
    also = f" (also called: {'; '.join(names)})" if names else ""
    ok, text = screen_task.work(
        lambda: _hwnd(app),
        _GOAL.format(title=title, also=also),
        name.lower(),
        lambda: screen_task.sounding(_hwnd(app)) or media_sessions.film_on(name),
    )
    if d.HALT():  # the last click may have started it after all
        media_sessions.pause(name)
        return False, "Stopped."
    if ok:
        return True, f"Playing in {name}: {text or title}."
    return False, f"“{title}” didn't start in {name}: {text}"


def run(name: str, args: dict[str, Any], said: str) -> Any:
    from ultron.server import film_finder, screen_jobs

    app = str(args.get("app") or "").lower()
    title = " ".join(str(args.get("title") or "").split())[:120]
    if not title or (app and app not in _APPS):
        return f"Say which title, and in which app if you know: {', '.join(_APPS)}."
    if not app:
        return {"final": screen_jobs.run(lambda: film_finder.play(title))}
    return {"final": screen_jobs.run(lambda: play(app, title)[1])}
