"""Watch the user do a job by hand and note the steps by meaning, not by coordinates.

"Show me once and I learn it": what was clicked (by name), what ended up in which box
and a few named keys. Nothing hooks the keyboard, and a letter is only looked at while
Ctrl is held: typed text is the value of the box when it is left. Passwords and boxes
labelled as codes or card numbers are never read, and the windows screen_safety closes
are not watched at all.
"""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import wintypes
from typing import Any

from ultron.server import screen_safety as safety

logger = logging.getLogger(__name__)

MAX_SECONDS = 600
_TICK, _STILL, _REREAD, _FOCUS = 0.01, 0.06, 0.5, 0.25
_NONAME = "(no name)"
LONGEST = 200  # letters typed into one box that can be learned
_READ = 20000  # letters read of a document; a change behind them would be missed
_BUTTONS = {"left": 0x01, "right": 0x02}
_KEYS = {"enter": 0x0D, "esc": 0x1B, "delete": 0x2E, "f2": 0x71, "f5": 0x74}
# Read only while ctrl is held.
_SHORTCUTS = {c.lower(): ord(c) for c in "ACVXZYSNOPFTW"}


def _short(text: Any, n: int) -> str:
    return " ".join(str(text or "").split())[:n]


def _named(c: Any) -> tuple[str, str]:
    """The name and kind of what was clicked: its own, a parent's, else its text."""
    first, at = c, c
    for up in range(5):
        kind = at.ControlTypeName.removesuffix("Control")
        if up and kind in ("Document", "Window"):
            break  # the page itself, not the thing on it
        if name := _short(at.Name, 70):
            return name, kind
        if (at := at.GetParentControl()) is None:
            break
    inside = " ".join(
        filter(None, (_short(k.Name, 70) for k in first.GetChildren()[:8]))
    )
    return _short(inside, 70) or _NONAME, first.ControlTypeName.removesuffix("Control")


def _added(old: str, new: str) -> str:
    """The part of a text that wasn't there before."""
    a, most = 0, min(len(old), len(new))
    while a < most and old[a] == new[a]:
        a += 1
    b = 0
    while b < most - a and old[-1 - b] == new[-1 - b]:
        b += 1
    end = len(new) - b
    # "one [two ]three" also fits as "one t[wo t]hree": prefer the start of a word.
    while a and end > a and not new[a - 1].isspace() and new[a - 1] == new[end - 1]:
        a, end = a - 1, end - 1
    return new[a:end]


class Steps:
    """Turns raw observations into steps; no screen in here. A "thing" is
    {app, window, name, kind}, a "box" adds {id, secret, text}; None = not for us."""

    def __init__(self) -> None:
        self.steps: list[dict] = []
        self.box: dict | None = None
        self._down: dict[str, tuple] = {}
        self._last: tuple | None = None  # the click a second one would make double
        self._secrets: set = set()

    def _add(self, at: dict, step: str, t: float) -> dict:
        made = {
            "app": at["app"],
            "window": at["window"][:80],
            "step": step,
            "t": round(t, 1),
        }
        self.steps.append(made)
        return made

    def down(self, button: str, t: float, x: int, y: int, thing: dict | None) -> None:
        self.flush(t)
        self._down[button] = (t, x, y, thing)

    def dragged(self, button: str, x: int, y: int) -> bool:
        was = self._down.get(button)
        return bool(was) and (x - was[1]) ** 2 + (y - was[2]) ** 2 > 25**2

    def up(self, button: str, x: int, y: int, onto: dict | None = None) -> None:
        """`onto` is only needed when dragged()."""
        drag = self.dragged(button, x, y)
        t, x0, y0, thing = self._down.pop(button, (0, 0, 0, None))
        last, self._last = self._last, None
        if thing is None or (drag and onto is None):
            return
        if drag:
            self._add(thing, f"dragged “{thing['name']}” onto “{onto['name']}”", t)
            return
        what = f"“{thing['name']}” [{thing['kind']}]"
        if button == "right":
            self._add(thing, f"right-clicked {what}", t)
            return
        if last and self.steps and self.steps[-1] is last[3] and t - last[0] <= 0.5:
            if abs(x0 - last[1]) <= 6 and abs(y0 - last[2]) <= 6:
                # The first click may have changed the screen: its name is right.
                last[3]["step"] = "double-" + last[3]["step"]
                return
        self._last = (t, x0, y0, self._add(thing, f"clicked {what}", t))

    def key(self, name: str, t: float, at: dict | None) -> None:
        if name == "delete" and self.box:
            return  # editing: the box's text tells it
        self.flush(t, keep=name != "enter")
        if at is not None:
            self._add(at, f"pressed {name}", t)

    def focus(self, t: float, box: dict | None) -> None:
        """What has the focus now, read every now and then; None = not a text box."""
        if box and (box["secret"] or box["id"] in self._secrets):
            # "Show password" makes it an ordinary box: once secret, always secret.
            self._secrets.add(box["id"])
            box = {**box, "secret": True, "text": ""}
        old = self.box
        if old and box and old["id"] == box["id"]:
            if box["secret"]:
                self.box = {**box, "start": "", "seen": old["seen"] + 1, "t": t}
            else:
                when = old["t"] if box["text"] == old["text"] else t
                self.box = {**box, "start": old["start"], "seen": 2, "t": when}
            return
        self.flush(t)
        self.box = {**box, "start": box["text"], "seen": 1, "t": t} if box else None

    def reread(self, t: float, box: dict | None) -> None:
        """The box once more, right before something ends the typing."""
        if box and self.box and box["id"] == self.box["id"]:
            # An empty box now was emptied by sending it: keep what it held.
            if box["text"] or box["secret"] or not self.box["text"]:
                self.focus(t, box)

    def flush(self, t: float, keep: bool = False) -> None:
        """Note what was typed. The box starts afresh, unless `keep` or a document:
        there the next words follow at once and would be taken for old text."""
        box, self.box = self.box, None
        if not box:
            return
        into = f"“{box['name']}”"
        if box["secret"]:
            if box["seen"] > 1:  # only passing through isn't typing
                self._add(box, f"typed a password into {into} (left out)", box["t"])
            return
        new = box["text"]
        if len(new) >= _READ and box["seen"] > 1:  # what follows can't be seen
            self._add(box, f"were in {into}, too long a text to follow", box["t"])
        elif new != box["start"]:
            long = box["kind"] == "Document" or len(new) > LONGEST
            said = _added(box["start"], new) if long else new
            said = said.strip()
            if len(said) > LONGEST:
                note = f"typed more than {LONGEST} letters into {into}"
                self._add(box, note, box["t"])
            elif said:
                self._add(box, f"typed “{said}” into {into}", box["t"])
            elif not new:
                self._add(box, f"emptied {into}", box["t"])
        if keep or box["kind"] == "Document":
            self.box = {**box, "start": new}


class _Watcher:
    """The thread's side: looks at the real mouse, keys and focus, tells Steps."""

    def __init__(self) -> None:
        self.steps = Steps()
        self.ending = threading.Event()
        self.began = time.monotonic()
        self.held: dict[str, bool] = {}
        self.control: Any = None  # the box being typed in
        self.hover: tuple | None = None  # (x, y, thing, when read)
        self.pos, self.moved, self.next_focus = (0, 0), 0.0, 0.0
        self.allowed: dict[tuple, tuple] = {}
        self.u32 = ctypes.WinDLL("user32")  # own copy: the types below stay ours
        self.u32.WindowFromPoint.argtypes = [wintypes.POINT]
        self.u32.WindowFromPoint.restype = wintypes.HWND
        self.u32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        self.u32.GetAncestor.restype = wintypes.HWND
        self.u32.GetForegroundWindow.restype = wintypes.HWND
        self.u32.GetAsyncKeyState.restype = ctypes.c_short
        self.thread = threading.Thread(target=self.run, name="watch-steps", daemon=True)

    def run(self) -> None:
        import uiautomation as auto

        # Pointer and UIA must speak the same pixels on a scaled screen (-4: monitor)
        self.u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        with auto.UIAutomationInitializerInThread():
            for name, vk in (_BUTTONS | _KEYS).items():
                self.held[name] = bool(self.u32.GetAsyncKeyState(vk) & 0x8000)
            while not self.ending.is_set() and self.now() < MAX_SECONDS:
                self._try(self.tick)
                time.sleep(_TICK)
            self._try(self.reread)
            self.control = None  # COM objects go before COM does
        self.ending.set()

    def _try(self, do: Any, *args: Any) -> Any:
        try:
            return do(*args)
        except Exception:  # noqa: BLE001 - windows vanish while they are read
            logger.debug("watch_steps: %s failed", do.__name__, exc_info=True)
            return None

    def now(self) -> float:
        return time.monotonic() - self.began

    def place(self, hwnd: int | None) -> dict | None:
        """App and title of a window, None when it may not be watched."""
        import uiautomation as auto

        win = auto.ControlFromHandle(hwnd) if hwnd else None
        if win is None:
            return None
        title, now = win.Name or "", self.now()
        known = self.allowed.get((hwnd, title))
        if known is None or now - known[0] > 1:
            known = (now, safety.closed(win), safety.process(hwnd))
            self.allowed[(hwnd, title)] = known
        if known[1]:
            return None
        if not title and (front := self.u32.GetForegroundWindow()) and front != hwnd:
            return self.place(front)  # a menu: it belongs to the window it came from
        return {"app": known[2], "window": _short(title, 80)}

    def thing(self, x: int, y: int) -> dict | None:
        import uiautomation as auto

        hwnd = self.u32.WindowFromPoint(wintypes.POINT(x, y))
        at = self.place(self.u32.GetAncestor(hwnd, 2) if hwnd else None)
        if at is None:
            return None
        found = self._try(lambda: _named(auto.ControlFromPoint(x, y)))
        name, kind = found or (_NONAME, "Unknown")
        return {**at, "name": name, "kind": kind}

    def read(self, c: Any) -> dict | None:
        """The text box `c` and what is in it, None when it isn't one or isn't ours."""
        import uiautomation as auto

        if c is None or (at := self.place(self.u32.GetForegroundWindow())) is None:
            return None
        kind, secret = c.ControlTypeName.removesuffix("Control"), bool(c.IsPassword)
        text, name = "", _short(c.Name, 70)
        secret = secret or bool(safety.SECRET.search(name.replace("İ", "i")))
        if not secret:
            if value := c.GetPattern(auto.PatternId.ValuePattern):
                if value.IsReadOnly:
                    return None  # a web page's "value" is its address
                text = value.Value or ""
            elif kind in ("Edit", "ComboBox", "Document"):
                if (body := c.GetPattern(auto.PatternId.TextPattern)) is None:
                    return None
                text = body.DocumentRange.GetText(_READ) or ""
            else:
                return None
        who = tuple(c.GetRuntimeId())
        at |= {"id": who, "name": name or _NONAME, "kind": kind}
        return {**at, "secret": secret, "text": text}

    def reread(self) -> None:
        if self.control is not None and self.steps.box:
            self.steps.reread(self.now(), self.read(self.control))

    def edge(self, name: str, vk: int) -> tuple[bool, bool]:
        """Went down, went up since the last look (both: a tap between two looks)."""
        state, was = self.u32.GetAsyncKeyState(vk), self.held.get(name, False)
        high = self.held[name] = bool(state & 0x8000)
        down = not was and (high or bool(state & 1))
        return down, not high and (was or down)

    def tick(self) -> None:
        import uiautomation as auto

        x, y = auto.GetCursorPos()
        now = self.now()
        for button, vk in _BUTTONS.items():
            down, up = self.edge(button, vk)
            if down:
                near = (
                    self.hover
                    and max(abs(x - self.hover[0]), abs(y - self.hover[1])) <= 4
                )
                thing = self.hover[2] if near else self._try(self.thing, x, y)
                self._try(self.reread)
                self.steps.down(button, now, x, y, thing)
            if up:
                onto = (
                    self._try(self.thing, x, y)
                    if self.steps.dragged(button, x, y)
                    else None
                )
                self.steps.up(button, x, y, onto)
                # The click may have changed the screen.
                self.hover, self.moved = None, now
        self.keys(now)
        if (x, y) != self.pos:
            self.pos, self.moved = (x, y), now
        elif now - self.moved >= _STILL and not (
            self.held["left"] or self.held["right"]
        ):
            if (
                not self.hover
                or self.hover[:2] != (x, y)
                or now - self.hover[3] > _REREAD
            ):
                self.hover = (x, y, self._try(self.thing, x, y), self.now())
        if now >= self.next_focus:
            self.next_focus = now + _FOCUS
            c = auto.GetFocusedControl()
            box = self._try(self.read, c)
            self.steps.focus(now, box)
            self.control = c if box else None

    def keys(self, now: float) -> None:
        down = [k for k, vk in _KEYS.items() if self.edge(k, vk)[0]]
        ctrl, shift, alt = (
            self.u32.GetAsyncKeyState(v) & 0x8000 for v in (0x11, 0x10, 0x12)
        )
        if ctrl and not alt:  # AltGr is ctrl+alt: that is writing, not a shortcut
            fresh = not self.held.get("ctrl")
            for k, vk in _SHORTCUTS.items():
                hit = self.edge(k, vk)[0]
                # "Pressed since" may be a letter written before ctrl went down.
                if hit and (self.held[k] or not fresh):
                    down.append(k)
        else:
            for k in _SHORTCUTS:
                self.held.pop(k, None)
        self.held["ctrl"] = bool(ctrl and not alt)
        for k in down:
            self._try(self.reread)
            mods = ("ctrl+" if ctrl and not alt else "") + ("shift+" if shift else "")
            self.steps.key(
                mods + k, now, self._try(self.place, self.u32.GetForegroundWindow())
            )


_lock = threading.Lock()
_current: _Watcher | None = None


def recording() -> bool:
    w = _current
    return w is not None and w.thread.is_alive() and not w.ending.is_set()


def start() -> None:
    """Begin watching; what was noted before is forgotten."""
    global _current
    with _lock:
        if not recording():
            _current = _Watcher()
            _current.thread.start()


def stop() -> list[dict]:
    """End and hand over the steps, also those of a recording that ran out of time."""
    global _current
    with _lock:
        w, _current = _current, None
        if w is None:
            return []
        w.ending.set()
        w.thread.join(3)  # a hung window must not keep the caller waiting
        w.steps.flush(w.now())
        return list(w.steps.steps)
