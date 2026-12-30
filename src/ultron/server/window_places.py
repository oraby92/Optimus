"""Put open windows where the user wants them: side by side, on a half, in a corner,
over the whole screen or out of the way. Windows only; the mouse isn't touched.

Idea after Benson's window arranger (MIT, github.com/kenveroworks/benson).
"""

from __future__ import annotations

import ctypes
import sys
import time
from typing import Any

PLACES = {
    "left": "on the left",
    "right": "on the right",
    "top": "at the top",
    "bottom": "at the bottom",
    "top_left": "in the top left corner",
    "top_right": "in the top right corner",
    "bottom_left": "in the bottom left corner",
    "bottom_right": "in the bottom right corner",
    "full": "over the whole screen",
    "down": "minimised",
}
MOST = 4  # windows at once
_NEAR = 25  # pixels an edge may be off: terminals round to whole characters
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "arrange_windows",
            "description": "Move open windows on the user's screen: 'put Chrome and "
            "Spotify side by side' (left and right), 'move this to the top right', "
            "'maximise it' (full), 'minimise it' (down). One entry for each window the "
            "user named. It opens and closes nothing.",
            "parameters": {
                "type": "object",
                "properties": {
                    "windows": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "app": {
                                    "type": "string",
                                    "description": "App name; empty = the active one",
                                },
                                "place": {"type": "string", "enum": list(PLACES)},
                            },
                            "required": ["place"],
                        },
                    }
                },
                "required": ["windows"],
            },
        },
    }
]
NAMES = {t["function"]["name"] for t in TOOLS}

Box = tuple[int, int, int, int]  # left, top, right, bottom


def spot(place: str, area: Box) -> Box:
    """Where that place is in *area*, the screen without the taskbar."""
    left, top, right, bottom = area
    mid_x, mid_y = (left + right) // 2, (top + bottom) // 2
    return (
        mid_x if "right" in place else left,
        mid_y if "bottom" in place else top,
        mid_x if "left" in place else right,
        mid_y if "top" in place else bottom,
    )


def _box(rect: Any) -> Box:
    return rect.left, rect.top, rect.right, rect.bottom


def _area(hwnd: int) -> Box:
    """The free part of the monitor the window is on."""
    from ctypes import wintypes as w

    class Monitor(ctypes.Structure):
        _fields_ = [
            ("cbSize", w.DWORD),
            ("rcMonitor", w.RECT),
            ("rcWork", w.RECT),
            ("dwFlags", w.DWORD),
        ]

    user32 = ctypes.windll.user32
    user32.MonitorFromWindow.restype = ctypes.c_void_p
    info = Monitor(cbSize=ctypes.sizeof(Monitor))
    handle = user32.MonitorFromWindow(w.HWND(hwnd), 2)  # the nearest one
    user32.GetMonitorInfoW(ctypes.c_void_p(handle), ctypes.byref(info))
    return _box(info.rcWork)


def _seen(hwnd: int) -> Box:
    """The part of it one sees: Windows counts an invisible border to a window too."""
    from ctypes import wintypes as w

    rect = w.RECT()
    ctypes.windll.dwmapi.DwmGetWindowAttribute(
        w.HWND(hwnd), 9, ctypes.byref(rect), ctypes.sizeof(rect)
    )
    return _box(rect)


def _put(hwnd: int, place: str) -> bool:
    """Move it, then look whether it is there."""
    from ctypes import wintypes as w

    user32, window = ctypes.windll.user32, w.HWND(hwnd)
    # Real pixels on every monitor, whatever its scaling; only this thread counts so.
    user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    if place in ("down", "full"):
        user32.ShowWindow(window, 6 if place == "down" else 3)
        time.sleep(0.3)
        there = user32.IsIconic if place == "down" else user32.IsZoomed
        return bool(there(window))
    user32.ShowWindow(window, 9)  # a maximised one can't be moved
    time.sleep(0.25)
    want = now = spot(place, _area(hwnd))
    for _ in range(2):  # some apps put themselves back once
        rect = w.RECT()
        user32.GetWindowRect(window, ctypes.byref(rect))
        border = [a - b for a, b in zip(_box(rect), _seen(hwnd))]
        left, top, right, bottom = (a + b for a, b in zip(want, border))
        # 0x14: neither its place in the pile nor the active window changes.
        user32.SetWindowPos(window, None, left, top, right - left, bottom - top, 0x14)
        time.sleep(0.3)
        now = _seen(hwnd)
        if all(abs(a - b) < _NEAR for a, b in zip(now, want)):
            return True
    # An app may refuse to get that small. At its side of the screen is good enough.
    return abs(now[0] - want[0]) < _NEAR and abs(now[1] - want[1]) < _NEAR


def _find(app: str) -> int:
    """The app's window, 0 when it has none."""
    from ultron.server import desktop_control as d

    return (d.app_window(app) if app else d._front()) or 0


def run(name: str, args: dict[str, Any], said: str) -> str:
    if sys.platform != "win32":
        return "Arranging windows works on Windows only so far."
    from ultron.server import desktop_control as d

    rows = [
        r
        for r in args.get("windows") or []
        if isinstance(r, dict) and r.get("place") in PLACES
    ][:MOST]
    if not rows:
        return "Nothing was moved: say which window goes where."
    told: list[str] = []
    placed: dict[int, str] = {}
    for row in rows:
        app = str(row.get("app") or "").strip()
        app = "" if app.lower() == "active" else app
        label, hwnd = app or "The active window", _find(app)
        if not hwnd:
            told.append(f"{label} has no open window")
        elif hwnd in placed:
            told.append(f"{label} is a window that was placed already")
        elif _put(hwnd, row["place"]):
            placed[hwnd] = row["place"]
            told.append(f"{label} is {PLACES[row['place']]}")
        else:
            told.append(f"{label} didn't go where it should")
    for hwnd in reversed(placed):  # the first one named ends up active
        if placed[hwnd] != "down":
            d.focus(hwnd)
    return ". ".join(told) + "."
