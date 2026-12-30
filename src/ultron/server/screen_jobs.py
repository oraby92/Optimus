"""One job at a time has the mouse, and "stop" really ends it.

A job that works on the screen by itself takes seconds to minutes. It shares Pilot's
lock (two would fight over the mouse) and Pilot's Esc twice. A "stop" in the chat ends
it too, and so does hanging up on the reply, which is what "stop" does in the HUD.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable

STOP_WORDS = re.compile(
    r"\W*((hey|ok|okay|tamam|please|lütfen|ultron)\W+)*"
    r"(stop|cancel|abort|enough|dur|durdur|bırak|iptal( et)?|vazgeç|yeter)"
    r"(\W+(it|that|now|please|lütfen|artık|ultron))*\W*",
    re.I,
)
_STOP = threading.Event()
_running: list = []  # the job's Esc watcher, while one runs


def running() -> bool:
    return bool(_running)


def stop() -> None:
    """End the job: from here on it sends no more clicks or keys."""
    _STOP.set()


def press(combo: str) -> None:
    """desktop_control.press, but an Esc of our own doesn't count as the user's."""
    import time

    from ultron.server import desktop_control as d

    if "esc" in combo.lower():
        for watcher in _running:
            watcher.quiet_until = time.time() + 0.5
    d.press(combo)


def run(work: Callable[[], str]) -> str:
    """Do *work* with the mouse to itself. All real input asks desktop_control.HALT."""
    from ultron.server import desktop_control as d
    from ultron.server import pilot_mode

    if not pilot_mode._RUN.acquire(blocking=False):
        return "I'm still working on the screen. Say stop or press Esc twice first."
    try:
        _STOP.clear()
        watcher = pilot_mode._Stop()
        _running.append(watcher)
        d.HALT = lambda: _STOP.is_set() or bool(watcher.why)
        try:
            got = work()
            return (watcher.why or "Stopped.") if d.HALT() else got
        finally:
            d.HALT = lambda: False
            _running.clear()
            watcher.close()
    finally:
        pilot_mode._RUN.release()
