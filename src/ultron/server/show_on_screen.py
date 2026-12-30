""" "Where is it?": a ring around the thing on the screen. Nothing is ever pressed.

Names Windows knows and written words are found on this PC. Only when neither helps
does the vision model look, and never at a window with a password field in it.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

SECONDS = 9
MOST = 4  # rings at once
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "show_on_screen",
            "description": "Show the user where something is on the PC's screen: puts "
            "a red ring around it for some seconds and presses nothing. For 'where is "
            "the …?', 'show me the … button', 'which one do I press?'. It must be "
            "visible in the open window.",
            "parameters": {
                "type": "object",
                "properties": {
                    "what": {
                        "type": "string",
                        "description": "The words written on it, or what it looks like",
                    },
                    "app": {
                        "type": "string",
                        "description": "App name; empty = the active window",
                    },
                },
                "required": ["what"],
            },
        },
    }
]
NAMES = {t["function"]["name"] for t in TOOLS}

Box = tuple[int, int, int, int]  # middle x, middle y, width, height on the desktop


def _ring(boxes: list[Box], text: str) -> bool:
    """Draw in a process of its own: tkinter wants a main thread to itself. False when
    that process is gone again at once, so nothing is on the screen."""
    exe = Path(sys.executable).with_name("pythonw.exe")
    job = json.dumps({"boxes": boxes, "text": text[:80], "seconds": SECONDS})
    try:
        drawing = subprocess.Popen(
            [
                str(exe if exe.exists() else sys.executable),
                str(Path(__file__).with_name("screen_ring.py")),
                job,
            ],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        drawing.wait(1.5)
    except subprocess.TimeoutExpired:
        return True  # still drawing
    except OSError:
        pass
    return False


def _find(win: Any, what: str) -> list[Box] | str:
    """Every place it is, or why the window wasn't looked at."""
    from ultron.server import desktop_control as d
    from ultron.server import screen_text

    items = d._snapshot(win, fresh=True)
    # A name is matched like a line of written words: "the Save button" is "Save".
    named = [
        e
        for e in items
        if e.type != "Heading" and screen_text.find([[[e.name, 0, 0, 0, 0]]], what)
    ]
    if named:
        return [(e.x, e.y, e.w, e.h) for e in named]
    lines, left, top = d._read(win)
    if lines is None:  # it could hold a password field that nobody can see
        return (
            f"I found nothing named “{what}” and couldn't read the words in the window "
            "either, so I won't send a picture of it."
        )
    if hits := screen_text.find(lines, what):
        return [(left + x, top + y, 110, 30) for x, y, _line in hits]
    if any(e.password for e in items) or screen_text.asks_for_secret(lines):
        return (
            "A password field is on screen, so I won't send a picture of it to find "
            f"“{what}”."
        )
    at = d._locate(win, what)
    if at is None:
        return []
    item = next((e for e in items if (e.x, e.y) == at), None)
    return [(*at, item.w, item.h) if item else (*at, 60, 60)]


def run(name: str, args: dict[str, Any], said: str) -> Any:
    import uiautomation as auto

    from ultron.server import desktop_control as d

    what = str(args.get("what") or "").strip()[:120]
    if not what:
        return "Say what to show."
    app = str(args.get("app") or "")
    with auto.UIAutomationInitializerInThread():
        win = d._window(app)
        if win is None:
            return f"I can't see a window for {app}. Is it open?"
        if not d.focus(win.NativeWindowHandle):
            return f"Windows wouldn't let me focus {win.Name}."
        found = _find(win, what)
        title = (win.Name or "")[:60]
    if isinstance(found, str):
        return found
    if not found:
        return (
            f"I looked but couldn't see “{what}” in {title}. If it is on another page, "
            "that page must be opened first."
        )
    if not _ring(found[:MOST], what):
        return f"I found “{what}” in {title}, but couldn't draw the ring around it."
    if len(found) > MOST:
        return f"“{what}” is there {len(found)} times; the first {MOST} are ringed now."
    if len(found) > 1:
        return f"“{what}” is there {len(found)} times, each with a red ring now."
    return f"“{what}” has a red ring around it now."
