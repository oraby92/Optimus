"""Fast, offline voice-navigation shortcuts for hands-free Windows control.

Matches short, anchored voice commands (e.g. "scroll down", "next tab",
"switch window", "copy", "volume up") so simple PC navigation can execute
locally in milliseconds without a cloud LLM round-trip.
"""

from __future__ import annotations

import ctypes
import re
import sys
from dataclasses import dataclass

_KEYEVENTF_KEYUP = 0x0002
_MOUSEEVENTF_WHEEL = 0x0800
_WHEEL_DELTA = 120

# Windows virtual-key codes
_VK = {
    "alt": 0x12,
    "ctrl": 0x11,
    "shift": 0x10,
    "win": 0x5B,
    "tab": 0x09,
    "enter": 0x0D,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "pgup": 0x21,
    "pgdn": 0x22,
    "home": 0x24,
    "end": 0x23,
    "f4": 0x73,
    "f5": 0x74,
    "a": 0x41,
    "c": 0x43,
    "d": 0x44,
    "f": 0x46,
    "s": 0x53,
    "t": 0x54,
    "v": 0x56,
    "w": 0x57,
    "x": 0x58,
    "y": 0x59,
    "z": 0x5A,
    "vol_mute": 0xAD,
    "vol_down": 0xAE,
    "vol_up": 0xAF,
    "media_next": 0xB0,
    "media_prev": 0xB1,
    "media_play_pause": 0xB3,
}


@dataclass(frozen=True)
class NavCommand:
    """Resolved local navigation command."""

    name: str
    keys: tuple[str, ...] = ()
    wheel: int = 0
    repeat: int = 1


_COMMANDS: tuple[tuple[str, NavCommand], ...] = (
    # Scrolling
    (r"scroll down", NavCommand("scroll_down", wheel=-5 * _WHEEL_DELTA)),
    (r"scroll up", NavCommand("scroll_up", wheel=5 * _WHEEL_DELTA)),
    (r"page down", NavCommand("page_down", ("pgdn",))),
    (r"page up", NavCommand("page_up", ("pgup",))),
    (r"(?:go to |scroll to )?(?:the )?top", NavCommand("top", ("ctrl", "home"))),
    (r"(?:go to |scroll to )?(?:the )?bottom", NavCommand("bottom", ("ctrl", "end"))),
    # Browser / tab navigation
    (r"next tab", NavCommand("next_tab", ("ctrl", "tab"))),
    (r"(?:previous|prev) tab", NavCommand("prev_tab", ("ctrl", "shift", "tab"))),
    (r"new tab", NavCommand("new_tab", ("ctrl", "t"))),
    (r"close tab", NavCommand("close_tab", ("ctrl", "w"))),
    (r"reopen tab", NavCommand("reopen_tab", ("ctrl", "shift", "t"))),
    (r"go back", NavCommand("back", ("alt", "left"))),
    (r"go forward", NavCommand("forward", ("alt", "right"))),
    (r"(?:refresh|reload)(?: page)?", NavCommand("refresh", ("f5",))),
    # Window management
    (r"(?:switch window|alt tab)", NavCommand("switch_window", ("alt", "tab"))),
    (r"minimize(?: window)?", NavCommand("minimize", ("win", "down"))),
    (r"maximize(?: window)?", NavCommand("maximize", ("win", "up"))),
    (r"close window", NavCommand("close_window", ("alt", "f4"))),
    (r"show desktop", NavCommand("show_desktop", ("win", "d"))),
    (r"task view", NavCommand("task_view", ("win", "tab"))),
    # Editing
    (r"copy(?: that| this)?", NavCommand("copy", ("ctrl", "c"))),
    (r"paste(?: that| it)?", NavCommand("paste", ("ctrl", "v"))),
    (r"cut(?: that| this)?", NavCommand("cut", ("ctrl", "x"))),
    (r"undo(?: that)?", NavCommand("undo", ("ctrl", "z"))),
    (r"redo(?: that)?", NavCommand("redo", ("ctrl", "y"))),
    (r"select all", NavCommand("select_all", ("ctrl", "a"))),
    (r"save(?: file)?", NavCommand("save", ("ctrl", "s"))),
    (r"(?:find|search on page)", NavCommand("find", ("ctrl", "f"))),
    # Media & volume
    (r"volume up", NavCommand("volume_up", ("vol_up",), repeat=3)),
    (r"volume down", NavCommand("volume_down", ("vol_down",), repeat=3)),
    (r"(?:mute|unmute)(?: audio| sound| volume)?", NavCommand("mute", ("vol_mute",))),
    (r"(?:play|pause|play pause)", NavCommand("play_pause", ("media_play_pause",))),
    (r"next track", NavCommand("next_track", ("media_next",))),
    (r"(?:previous|prev) track", NavCommand("prev_track", ("media_prev",))),
)

_COMPILED = tuple(
    (re.compile(r"^\s*(?:please\s+)?" + pat + r"\s*[.!?]*\s*$", re.I), cmd)
    for pat, cmd in _COMMANDS
)


def match_nav_command(text: str) -> NavCommand | None:
    """Return a matching NavCommand for a short direct command, else None."""
    sample = (text or "").strip()
    if not sample or len(sample) > 40:
        return None
    for regex, cmd in _COMPILED:
        if regex.match(sample):
            return cmd
    return None


def execute_nav_command(cmd: NavCommand) -> bool:
    """Execute a NavCommand on Windows via user32. Returns False if unsupported."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    if cmd.wheel:
        user32.mouse_event(_MOUSEEVENTF_WHEEL, 0, 0, cmd.wheel, 0)
        return True
    vks = [_VK[k] for k in cmd.keys if k in _VK]
    if not vks:
        return False
    for _ in range(max(1, cmd.repeat)):
        for vk in vks:
            user32.keybd_event(vk, 0, 0, 0)
        for vk in reversed(vks):
            user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)
    return True
