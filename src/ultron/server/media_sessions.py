"""What plays on this PC, as Windows' own media controls know it (by PowerShell)."""

from __future__ import annotations

import functools
import re
import subprocess
from pathlib import Path
from typing import NamedTuple

_SCRIPT = Path(__file__).with_name("media_sessions.ps1")
FILM_S = 600  # shorter than this is a trailer


class Player(NamedTuple):
    app: str  # Windows' id of the app
    status: str  # Playing, Paused, ...
    length: int  # seconds


def _rows(*args: str) -> list[list[str]]:
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
            + [str(_SCRIPT), *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line.split("|") for line in (done.stdout or "").splitlines()]


@functools.lru_cache(maxsize=1)
def _names() -> dict[str, str]:
    """App id -> its name in the Start menu; a web app's id alone says nothing."""
    return {row[0]: "|".join(row[1:]) for row in _rows("-Names") if len(row) > 1}


def _is(app: str, name: str) -> bool:
    plain = re.sub(r"\W", "", name).lower()
    return plain in re.sub(r"\W", "", app).lower() or name in _names().get(app, "")


def players(name: str) -> list[Player]:
    """The players of the app with this name; [] when it has none."""
    found = [
        Player(row[0], row[1], int(row[2]))
        for row in _rows()
        if len(row) == 3 and row[2].isdigit()
    ]
    return [p for p in found if _is(p.app, name)]


def film_on(name: str) -> bool:
    """Does a whole film or episode play in this app? Also right in a silent scene."""
    return any(p.status == "Playing" and p.length > FILM_S for p in players(name))


def pause(name: str) -> None:
    for player in players(name):
        if player.status == "Playing":
            _rows("-Pause", player.app)
