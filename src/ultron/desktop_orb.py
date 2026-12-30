"""Settings -> Desktop orb: how the desktop app's floating orb looks.

The HUD saves the choice on the PC (``desktop_orb.json`` in the config folder) and the
desktop app, a separate process, reads it. With no file, or anything invalid in it,
the orb looks exactly as it always has: the red orb at 96 px, "ULTRON" in red under
it, 90% opaque while idle.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ultron.core.paths import get_config_dir

NAME = "Ultron"  # the orb's label; it can follow Settings -> Name once that lands
DEFAULTS: dict[str, Any] = {
    "label": "on",  # on | off
    "label_style": "caps",  # caps = ULTRON, dotted = U·L·T·R·O·N, plain = Ultron
    "label_color": "original",  # original = the orb's red, accent, white, grey
    "tint": "original",  # original = the red orb, accent = the HUD's accent colour
    "size": "medium",  # small | medium | large
    "idle_opacity": 90,  # percent, while Ultron is idle
    "accent": "#ff2a1f",  # the HUD's accent colour, used by the "accent" choices
}
CHOICES: dict[str, tuple[str, ...]] = {
    "label": ("on", "off"),
    "label_style": ("caps", "dotted", "plain"),
    "label_color": ("original", "accent", "white", "grey"),
    "tint": ("original", "accent"),
    "size": ("small", "medium", "large"),
}
OPACITY = (30, 100)
SIZES = {"small": 72, "medium": 96, "large": 128}
LABEL_COLOURS = {"original": "#ff3b2e", "white": "#f5f5f5", "grey": "#a6a6a6"}
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def style_file() -> Path:
    return get_config_dir() / "desktop_orb.json"


def _valid(key: str, value: Any) -> bool:
    if key in CHOICES:
        return value in CHOICES[key]
    if key == "idle_opacity":
        return type(value) is int and OPACITY[0] <= value <= OPACITY[1]
    if key == "accent":
        return isinstance(value, str) and bool(_HEX.match(value))
    return False


def load_style() -> dict[str, Any]:
    """The saved look; anything missing or invalid is the default."""
    try:
        saved = json.loads(style_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    saved = saved if isinstance(saved, dict) else {}
    out = dict(DEFAULTS)
    for key in DEFAULTS:
        if _valid(key, saved.get(key)):
            out[key] = saved[key].lower() if key == "accent" else saved[key]
    return out


def save_style(patch: dict[str, Any]) -> dict[str, Any]:
    """Merge *patch* into the saved look. Raises ValueError naming the first bad key."""
    for key, value in patch.items():
        if key not in DEFAULTS or not _valid(key, value):
            raise ValueError(key)
    style = {**load_style(), **patch}
    style["accent"] = style["accent"].lower()
    path = style_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(style), encoding="utf-8")
    return load_style()


def label_text(style: dict[str, Any], name: str = NAME) -> str:
    if style["label"] == "off":
        return ""
    if style["label_style"] == "plain":
        return name
    if style["label_style"] == "dotted":
        return "\u00b7".join(name.upper().replace(" ", ""))
    return name.upper()


def label_colour(style: dict[str, Any]) -> str:
    if style["label_color"] == "accent":
        return style["accent"]
    return LABEL_COLOURS[style["label_color"]]


def orb_size(style: dict[str, Any]) -> int:
    """The orb's width at 96 DPI."""
    return SIZES[style["size"]]


def tint_of(style: dict[str, Any]) -> str | None:
    """The colour to recolour the orb to, or None for the original red."""
    return style["accent"] if style["tint"] == "accent" else None


def keep_on_screen(
    x: int, y: int, size: int, desktop: tuple[int, int, int, int]
) -> tuple[int, int]:
    """(x, y) moved so an orb `size` px wide stays inside the desktop (left, top,
    width, height), as when the desktop app starts. Also used after a resize."""
    vx, vy, vw, vh = desktop
    return min(max(vx, x), vx + vw - size), min(max(vy, y), vy + vh - size)
