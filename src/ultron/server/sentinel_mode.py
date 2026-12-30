"""Ultron's look: the orb, or the humanoid 3D hologram (Sentinel mode).

The choice is saved here; the Ultron window reads it and draws the hologram in place of
the orb. The desktop app reports its voice state so the hologram also reacts to
wake-word conversations.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from ultron.core.paths import get_config_dir

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "sentinel_mode",
            "description": (
                "Switch Ultron's look between the humanoid 3D hologram (Sentinel "
                "mode; also called humanoid, human version, hologram, avatar) and "
                "the usual orb. on=true shows the humanoid, on=false the orb."
            ),
            "parameters": {
                "type": "object",
                "properties": {"on": {"type": "boolean"}},
            },
        },
    },
]
NAMES = {t["function"]["name"] for t in TOOLS}

_FILE = get_config_dir() / "ultron-look.json"
_presence = {"state": "idle", "at": 0.0}


def look() -> str:
    try:
        return json.loads(_FILE.read_text())["look"]
    except Exception:
        return "orb"


def set_look(value: str) -> None:
    _FILE.parent.mkdir(parents=True, exist_ok=True)
    _FILE.write_text(json.dumps({"look": value}))


_ACCENT_FILE = get_config_dir() / "ultron-accent.json"


def accent() -> str:
    """The Ultron window's theme colour ("#rrggbb"), or "" before one is known."""
    try:
        color = json.loads(_ACCENT_FILE.read_text())["color"]
        return color if re.fullmatch(r"#[0-9a-f]{6}", color) else ""
    except Exception:
        return ""


def set_accent(color: str) -> bool:
    color = color.strip().lower()
    if not re.fullmatch(r"#[0-9a-f]{6}", color):
        return False
    _ACCENT_FILE.parent.mkdir(parents=True, exist_ok=True)
    _ACCENT_FILE.write_text(json.dumps({"color": color}))
    return True


_ORB_FILE = get_config_dir() / "ultron-orb.json"


def orb() -> dict[str, Any]:
    """The floating orb's settings: shown (None: never chosen here), its name, and the
    name's size in percent."""
    saved: dict[str, Any] = {}
    try:
        saved = json.loads(_ORB_FILE.read_text())
    except Exception:
        pass
    out = {"show": None, "label": True, "label_size": 100}
    return {**out, **{k: v for k, v in saved.items() if k in out}}


def set_orb(**changes: Any) -> dict[str, Any]:
    new = {**orb(), **{k: v for k, v in changes.items() if v is not None}}
    _ORB_FILE.parent.mkdir(parents=True, exist_ok=True)
    _ORB_FILE.write_text(json.dumps(new))
    return new


def set_presence(state: str) -> None:
    _presence.update(state=state, at=time.time())


def last_presence() -> dict[str, Any]:
    """The desktop app's last report and how old it is. Stale is not news: a state from
    ten minutes ago says nothing about the microphone now, so the age comes with it."""
    return {
        "state": _presence["state"],
        "at": _presence["at"],
        "age": time.time() - _presence["at"],
    }


def presence() -> dict[str, Any]:
    # A desktop app that stopped reporting is treated as idle.
    fresh = time.time() - _presence["at"] < 120
    return {"state": _presence["state"] if fresh else "idle", "look": look()}


def run(name: str, args: dict[str, Any], said: str) -> str:
    on = args.get("on") is not False
    set_look("humanoid" if on else "orb")
    return "Switching to my humanoid form." if on else "Back to the orb."
