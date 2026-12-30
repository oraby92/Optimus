"""Play something by name in the installed Spotify app (Windows). No mouse, no API key.

Pages are opened with Spotify's own ``spotify:`` links and buttons are pressed through
UI Automation. What the buttons are called is read from the app's own language files,
so this doesn't depend on the language Spotify is in. Whether it plays is asked from
Windows, never assumed.
"""

from __future__ import annotations

import contextlib
import functools
import json
import re
import subprocess
import sys
import threading
import time
import unicodedata
import zipfile
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import quote

KINDS = ("song", "artist", "album", "playlist")
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "play_on_spotify",
            "description": "Play a song, artist, album or playlist by its name in the "
            "Spotify app on this PC (it is opened if needed). For 'play X', 'play the "
            "album X', 'play my X playlist'. Albums and playlists are looked for in "
            "the user's own library first. To pause, resume or skip use media_control.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Only the name itself, or a genre or mood",
                    },
                    "kind": {
                        "type": "string",
                        "enum": list(KINDS),
                        "description": "What it is; song when unsure",
                    },
                    "by": {
                        "type": "string",
                        "description": "The artist, if the user said one",
                    },
                },
                "required": ["name"],
            },
        },
    }
]
NAMES = {t["function"]["name"] for t in TOOLS}

_BUTTON, _LIST_ITEM, _EDIT, _COMBO = 50000, 50007, 50004, 50003  # UI Automation types


class _El(NamedTuple):
    name: str
    x: int
    y: int
    item: Any


# -- what the app calls its buttons -------------------------------------------------

_BACK, _NEXT = "playback-control.skip-back", "playback-control.skip-forward"
_PLAY, _PAUSE = "playback-control.play", "playback-control.pause"
_PLAY_ALSO = "play"  # the page's big button; in some languages another word
_PLAY_IT, _PLAY_BY = "playlist.a11y.play", "tracklist.a11y.play"  # "Play {0} by {1}"
_ARTIST = "card.tag.artist"
_LIB = "web-player.your-library-x."
_LIB_OPEN, _LIB_CLEAR = _LIB + "open-your-library", _LIB + "clear_filters"
_LIB_SEARCH = _LIB + "text-filter.generic-placeholder"
_LIB_BOX = _LIB + "text-filter.additional-aria-label"
_TABS = {k: f"search.title.{k}s" for k in KINDS[1:]}
_LIB_TABS = {k: f"shared.library.filter.{k}" for k in ("album", "playlist")}
_KEYS = {_BACK, _NEXT, _PLAY, _PAUSE, _PLAY_ALSO, _PLAY_IT, _PLAY_BY, _ARTIST}
_KEYS |= {_LIB_OPEN, _LIB_CLEAR, _LIB_SEARCH, _LIB_BOX}
_KEYS |= {*_TABS.values(), *_LIB_TABS.values()}

Words = dict[str, list[str]]  # key -> the texts it can have


@functools.lru_cache(maxsize=2)
def _languages(app: Path, _changed: float) -> list[dict[str, str]]:
    """The button texts of every language in Spotify's own files; only read."""
    out = []
    with zipfile.ZipFile(app) as files:
        for name in files.namelist():
            if re.fullmatch(r"i18n/[a-zA-Z][\w-]*\.json", name):
                texts = json.loads(files.read(name))
                out.append(
                    {k: texts[k] for k in _KEYS if isinstance(texts.get(k), str)}
                )
    return out


def words_of(languages: list[dict[str, str]], shown: set[str]) -> Words | None:
    """The language the player's own buttons are in. Close relatives (the kinds of
    Spanish) can share them, so all that fit equally well are taken together."""

    def fit(texts: dict[str, str]) -> int:
        return len({texts.get(k) for k in (_BACK, _NEXT, _PLAY, _PAUSE)} & shown)

    most = max(map(fit, languages), default=0)
    if most < 2:
        return None
    best = [texts for texts in languages if fit(texts) == most]
    return {k: list(dict.fromkeys(t[k] for t in best if k in t)) for k in _KEYS}


def _plays_what(label: str, words: Words) -> list[tuple[str, str]]:
    """(name, artist) a play button is for; both readings of "Play Stand by Me"."""
    out = []
    for text in words[_PLAY_BY] + words[_PLAY_IT]:
        pattern = re.escape(text).replace(r"\{0\}", "(?P<name>.+)", 1)
        pattern = pattern.replace(r"\{1\}", "(?P<by>.+)", 1)
        if "(?P<name>" in pattern and (hit := re.fullmatch(pattern, label)):
            out.append((hit["name"], hit.groupdict().get("by") or ""))
    return out


# -- names --------------------------------------------------------------------------


def _fold(text: str) -> str:
    """Without case, accents and punctuation: "Beyoncé" is "beyonce"."""
    plain = unicodedata.normalize("NFKD", text.casefold()).replace("ı", "i")
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return " ".join(re.sub(r"[\W_]+", " ", plain).split())


def _has(text: str, wanted: str) -> bool:
    return set(_fold(wanted).split()) <= set(_fold(text).split())


def _closest(hits: list[tuple[str, _El]], wanted: str) -> _El | None:
    """The one of exactly that name, else the shortest with all its words."""
    ranked = [
        (_fold(name) != _fold(wanted), len(name), i)
        for i, (name, _el) in enumerate(hits)
        if _has(name, wanted)
    ]
    return hits[min(ranked)[2]][1] if ranked and _fold(wanted) else None


def card(buttons: list[_El], words: Words, kind: str, name: str, by: str) -> _El | None:
    """The play button of the found artist, album or playlist that is called so. Its
    card stands right before it: "Abbey Road 1969 • The Beatles", "Queen Artist"."""
    hits = []
    for shown, plays in zip(buttons, buttons[1:]):
        for title, of in _plays_what(plays.name, words):
            if not shown.name.startswith(title + " "):
                continue
            rest = shown.name[len(title) + 1 :]
            is_a = (
                "artist"
                if rest in words[_ARTIST]
                else "album"
                if re.match(r"\d{4} • ", rest)
                else "playlist"
            )
            if is_a == "playlist" and of:
                continue  # a song's row
            if is_a == kind and _has(rest, by):
                hits.append((title, plays))
    return _closest(hits, name)


def best(buttons: list[_El], words: Words, left: int = 0) -> _El | None:
    """The search page's top result, else the first thing in its list."""
    page = [b for b in buttons if b.x >= left]
    rows = [b for b in page if _plays_what(b.name, words)]
    if not rows:
        return None
    play = words[_PLAY] + words[_PLAY_ALSO]
    return next((b for b in page if b.name in play and b.y < rows[0].y), rows[0])


# -- the window ---------------------------------------------------------------------


def _hwnd() -> int:
    """The app's own window, not a folder or a browser tab that is called Spotify."""
    import ctypes

    import psutil

    from ultron.server import desktop_control as d

    for hwnd in [*d._windows({"spotify"}), d.app_window("spotify")]:
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        with contextlib.suppress(psutil.Error):
            if hwnd and psutil.Process(pid.value).name().lower() == "spotify.exe":
                return hwnd
    return 0


def _files(hwnd: int) -> list[dict[str, str]]:
    import ctypes

    import psutil

    pid = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        app = Path(psutil.Process(pid.value).exe()).parent / "Apps" / "xpui.spa"
        return _languages(app, app.stat().st_mtime)
    except (OSError, ValueError, zipfile.BadZipFile, psutil.Error):
        return []


def _find(hwnd: int, kind: int = _BUTTON) -> list[_El]:
    """Everything of one type at once: reading the whole window takes far longer."""
    from _ctypes import COMError

    from uiautomation import uiautomation as U

    iu = U._AutomationClient.instance().IUIAutomation
    out = []
    try:  # the page may change while it is read; whoever asks looks again
        found = iu.ElementFromHandle(hwnd).FindAll(
            4, iu.CreatePropertyCondition(30003, kind)
        )
        for i in range(found.Length):
            item = found.GetElement(i)
            box = item.CurrentBoundingRectangle
            if item.CurrentName and box.right > box.left:
                out.append(_El(item.CurrentName, box.left, box.top, item))
    except (OSError, COMError):
        pass
    return out


def _press(el: _El) -> None:
    from uiautomation import uiautomation as U

    from ultron.server import desktop_control as d

    if d.HALT():  # Pilot's stop switch
        raise OSError("stopped")
    uia = U._AutomationClient.instance().UIAutomationCore
    pattern = el.item.GetCurrentPattern(10000)
    pattern.QueryInterface(uia.IUIAutomationInvokePattern).Invoke()


def _write(box: _El, text: str) -> None:
    from uiautomation import uiautomation as U

    uia = U._AutomationClient.instance().UIAutomationCore
    pattern = box.item.GetCurrentPattern(10002)
    pattern.QueryInterface(uia.IUIAutomationValuePattern).SetValue(text)


def _page(link: str) -> None:
    from ultron.core.utils import open_path

    # A thread of its own: opening a link changes how the calling one may use COM.
    threading.Thread(target=open_path, args=(f"spotify:{link}",), daemon=True).start()


def _wait_for(look: Any, seconds: float) -> Any:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if hit := look():
            return hit
        time.sleep(0.4)
    return None


# -- what plays, asked from Windows -------------------------------------------------

_NOW = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$n = 'Windows.Media.Control.GlobalSystemMediaTransportControlsSession'
$of = ', Windows.Media.Control, ContentType=WindowsRuntime'
$M = [type]($n + 'Manager' + $of)
$P = [type]($n + 'MediaProperties' + $of)
$as = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Get-Result($op, $type) {
  $t = $as.MakeGenericMethod($type).Invoke($null, @($op))
  if ($t.Wait(4000)) { $t.Result } }
foreach ($s in (Get-Result ($M::RequestAsync()) $M).GetSessions()) {
  if ($s.SourceAppUserModelId -notlike '*spotify*') { continue }
  $p = Get-Result ($s.TryGetMediaPropertiesAsync()) $P
  @{ playing = [string]$s.GetPlaybackInfo().PlaybackStatus -eq 'Playing'
     song = (@($p.Artist, $p.Title) | Where-Object { $_ }) -join ' - '
  } | ConvertTo-Json -Compress
  break }
"""


def _now() -> tuple[bool, str]:
    """(does Spotify play, "artist - song"). Nothing is started or stopped."""
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-Command", _NOW],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        said = json.loads(done.stdout) if done.stdout.strip() else {}
        return bool(said.get("playing")), str(said.get("song") or "")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False, ""


# -- finding and starting it --------------------------------------------------------


def _library_box(hwnd: int, words: Words) -> _El | None:
    boxes = _find(hwnd, _EDIT) + _find(hwnd, _COMBO)
    return next((b for b in boxes if any(t in b.name for t in words[_LIB_BOX])), None)


def _right_of(box: _El | None) -> int:
    return box.item.CurrentBoundingRectangle.right if box else 0


def _in_library(hwnd: int, words: Words, kind: str, name: str) -> bool:
    """An album or playlist in the user's own library, by the library's own search."""

    def press(key: str, of: int = _BUTTON) -> None:
        # The search page has tabs of the same names; the library is left of them.
        hits = [b for b in _find(hwnd, of) if b.name in words[key]]
        if hits:
            _press(min(hits, key=lambda b: b.x))
            time.sleep(1)

    press(_LIB_OPEN)
    press(_LIB_CLEAR, _LIST_ITEM)  # "only downloads" would hide the rest
    if not _library_box(hwnd, words):
        press(_LIB_SEARCH)
    if not (box := _library_box(hwnd, words)):
        return False
    right = _right_of(box)
    tabs = [t for t in _find(hwnd, _LIST_ITEM) if t.name in words[_LIB_TABS[kind]]]
    if any(t.x < right for t in tabs):  # an artist can be called like the album
        press(_LIB_TABS[kind], _LIST_ITEM)
    try:
        for text in dict.fromkeys((name, name.split()[0])):
            _write(box, text)
            time.sleep(1)
            rows = [
                (title, b)
                for b in _find(hwnd)
                if b.x < right
                for title, _by in _plays_what(b.name, words)
            ]
            if hit := _closest(rows, name):
                _press(hit)
                return True
        return False
    finally:  # leave the library as it was: all of it to be seen
        with contextlib.suppress(Exception):
            _write(box, "")
            press(_LIB_CLEAR, _LIST_ITEM)


def _in_catalogue(hwnd: int, words: Words, kind: str, name: str, by: str) -> bool:
    """Spotify's search, only one kind of result, and the one of that name."""

    def tab() -> _El | None:
        left = _right_of(_library_box(hwnd, words))
        tabs = [b for b in _find(hwnd, _LIST_ITEM) if b.name in words[_TABS[kind]]]
        return max((b for b in tabs if b.x >= left), key=lambda b: b.x, default=None)

    # With the artist's name Spotify sometimes leaves the album itself out.
    for text in dict.fromkeys((f"{by} {name}".strip(), name)):
        _page("search:" + quote(text, safe=""))
        time.sleep(1.2)
        for _ in range(3):  # pressed while the page is being drawn, a tab does nothing
            if not (hit := _wait_for(tab, 6)):
                return False
            _press(hit)
            if hit := _wait_for(lambda: card(_find(hwnd), words, kind, name, by), 2):
                _press(hit)
                return True
    return False


def _top_result(hwnd: int, words: Words, text: str) -> bool:
    old = {b[:3] for b in _find(hwnd)}
    _page("search:" + quote(text, safe=""))
    asked = time.monotonic()

    def look() -> _El | None:
        # The last search's page stays for a moment; the same search changes nothing.
        now = _find(hwnd)
        if {b[:3] for b in now} == old and time.monotonic() - asked < 3:
            return None
        # What could be played before the search is the library's, not a result.
        new = [b for b in now if b[:3] not in old or not _plays_what(b.name, words)]
        left = _right_of(_library_box(hwnd, words))
        return best(new, words, left) or best(now, words, left)

    if not _wait_for(look, 12):
        return False
    time.sleep(0.6)  # the list may still be filling
    if not (hit := look()):
        return False
    _press(hit)
    return True


def _open() -> tuple[int, str]:
    """The window, or why there is none."""
    from ultron.server import desktop_control as d
    from ultron.server import pc_control

    if not (hwnd := _hwnd()):
        said = pc_control.run("open_app", {"name": "Spotify"}, "open Spotify")
        if not (hwnd := _wait_for(_hwnd, 20)):
            return 0, f"{said} I see no Spotify window."
    d.focus(hwnd)  # a hidden window draws no buttons
    return hwnd, ""


def play(kind: str, name: str, by: str) -> Any:
    from _ctypes import COMError

    import uiautomation as auto

    was_on, before = _now()
    asked = f"{name} {by}".strip()
    try:
        with auto.UIAutomationInitializerInThread():
            hwnd, why = _open()
            if not hwnd:
                return why
            files = _files(hwnd)
            words = files and _wait_for(
                lambda: words_of(files, {b.name for b in _find(hwnd)}), 15
            )
            if not words:
                return (
                    "Spotify is open, but I don't recognise its buttons, so I pressed "
                    "nothing. Is it signed in?"
                )
            named = kind != "song" and (
                (kind in _LIB_TABS and _in_library(hwnd, words, kind, name))
                or _in_catalogue(hwnd, words, kind, name, by)
            )
            if not named and not _top_result(hwnd, words, asked):
                return f"I found nothing to play for “{asked}” in Spotify."
    except (OSError, COMError):
        return "Spotify's page changed or I was stopped, so I can't say that it plays."

    def started() -> str | None:
        on, song = _now()
        # The old song going on is no sign that the new one was started.
        new = song != before or not was_on or _has(song, asked)
        return song or "a song without a name" if on and new else None

    song = _wait_for(started, 10)
    if not song:
        return (
            f"I pressed play for “{asked}” in Spotify, but haven't seen it start: "
            "don't say that it plays."
        )
    data = {"now_playing": song, "asked_for": asked}
    if kind != "song" and not named:
        data["note"] = f"no {kind} of that name found; this is Spotify's top result"
    return {"untrusted": "Spotify", "data": data}


def run(name: str, args: dict[str, Any], said: str) -> Any:
    if sys.platform != "win32":
        return "Playing by name in the Spotify app works on Windows only."
    what, by = (" ".join(str(args.get(k) or "").split())[:120] for k in ("name", "by"))
    if not _fold(what):
        return "Say what to play."
    kind = str(args.get("kind") or "song").lower()
    return play(kind if kind in KINDS else "song", what, by)
