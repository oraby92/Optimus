"""Tabs and pages of the user's own Chrome window, without the mouse or a picture.

Windows UI Automation gives the open tabs and the page's text directly. Nothing here
depends on Chrome's language: its own tabs are known by their view class, not by words.
Each step is checked in the window afterwards, so "closed" means the tab is gone.

Safety: titles and page text are untrusted data. Closing a tab waits for the user's
"yes", like Ctrl+W in desktop_control. A window's last tab is never closed here: that
would close the window. A page with a password field isn't read.
"""

from __future__ import annotations

import re
import sys
import time
import unicodedata
from typing import Any, Callable, NamedTuple

_KEYS = {"back": "alt+left", "forward": "alt+right", "reload": "ctrl+r"}
_ACTIONS = [
    "list",
    "switch",
    "new",
    "close",
    "reopen",
    *_KEYS,
    "read",
    "find",
]

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "chrome_tabs",
            "description": (
                "Tabs and the page in the user's OWN Chrome window. list: the open "
                "tabs and which one shows. switch / close: the tab named in value "
                "(words of its title, its number from list, 'next' or 'previous'; "
                "empty = the one that shows). To close a page or video in Chrome use "
                "close, never a click on the tab. new: an empty tab. reopen: the tab "
                "closed last. back, forward, reload: the page that shows. read: the "
                "page's text, to answer a question about it or sum it up. find: go to "
                "the words in value on the page. To open a site use open_website; to "
                "scroll, click or type use the desktop tools with app 'Chrome'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": _ACTIONS},
                    "value": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    }
]
NAMES = {t["function"]["name"] for t in TOOLS}

_READ_MAX = 7000  # characters of a page given to the brain
_NO_FOCUS = "NOT done: Windows wouldn't let me bring Chrome to the front."
_SECRET = "NOT done: there is a password field on this page, so I leave it alone."
_NO_CHROME = (
    "I see no open Chrome window with tabs. If Chrome is closed or minimised, "
    "open_app Chrome brings it up."
)


class Tab(NamedTuple):
    id: tuple[int, ...]  # Windows' own id of the tab: stays when it moves or is renamed
    title: str
    showing: bool
    element: Any = None


def _plain(text: str) -> str:
    """For comparing: no case, accents or punctuation ("ı": the Turkish dotless i)."""
    text = unicodedata.normalize("NFKD", text.casefold().replace("ı", "i"))
    kept = (c for c in text if not unicodedata.combining(c))
    return " ".join(
        "".join(
            c if c.isalnum() or unicodedata.category(c)[0] == "M" else " " for c in kept
        ).split()
    )


def fitting(tabs: list[Tab], want: str) -> list[int]:
    """The tabs that fit *want* best: at least half of its words are in the title."""
    if not tabs:
        return []
    showing = next((i for i, t in enumerate(tabs) if t.showing), 0)
    word = _plain(want)
    if not word:
        return [showing]
    if word in ("next", "previous"):
        return [(showing + (1 if word == "next" else -1)) % len(tabs)]
    if word.isdigit() and 1 <= int(word) <= len(tabs):
        return [int(word) - 1]
    words = word.split()
    score = [sum(w in _plain(t.title) for w in words) for t in tabs]
    best = max(score)
    if not best or best * 2 < len(words):
        return []
    return [i for i, s in enumerate(score) if s == best]


def _same_page(a: str, b: str) -> bool:
    """One title, but for a "(3)" counter in front or a note Chrome puts behind it
    (" - Audio playing", in Chrome's language)."""
    a, b = (re.sub(r"^\(\d+\+?\) ", "", t) for t in (a, b))
    return a == b or a.startswith(b + " - ") or b.startswith(a + " - ")


# -- the window --------------------------------------------------------------------


def _client() -> Any:
    from uiautomation import uiautomation as U

    return U._AutomationClient.instance()


def _all(root: Any, prop: int, value: Any) -> list[Any]:
    """Everything under *root* with this UI Automation property."""
    iu = _client().IUIAutomation
    found = root.FindAll(4, iu.CreatePropertyCondition(prop, value))
    return [found.GetElement(i) for i in range(found.Length)]


class _Chrome:
    def __init__(self, hwnd: int) -> None:
        self.hwnd = hwnd
        self.root = _client().IUIAutomation.ElementFromHandle(hwnd)

    def page(self) -> Any:
        """The biggest document: the page itself, not a frame in it."""

        def size(item: Any) -> int:
            box = item.CurrentBoundingRectangle
            return (box.right - box.left) * (box.bottom - box.top)

        return max(_all(self.root, 30003, 50030), key=size, default=None)

    def tabs(self) -> list[Tab]:
        """Chrome's own tabs. A web page can have tabs too: those have the page's CSS
        class instead of Chrome's "Tab", and are not above the page."""
        page = self.page()
        edge = page.CurrentBoundingRectangle.top if page else sys.maxsize
        return [
            Tab(
                tuple(t.GetRuntimeId()),
                t.CurrentName or "(no title)",
                bool(t.GetCurrentPropertyValue(30079)),
                t,
            )
            for t in _all(self.root, 30003, 50019)
            if t.CurrentClassName == "Tab" and t.CurrentBoundingRectangle.top < edge
        ]

    def show(self, tab: Tab) -> None:
        pattern = tab.element.GetCurrentPattern(10010)
        core = _client().UIAutomationCore
        pattern.QueryInterface(core.IUIAutomationSelectionItemPattern).Select()

    def address(self) -> str:
        page = self.page()
        return str(page.GetCurrentPropertyValue(30045) or "") if page else ""

    def has_password(self) -> bool:
        return bool(_all(self.root, 30019, True))

    def text(self) -> str:
        end = time.monotonic() + 6
        while time.monotonic() < end:  # Chrome hands a page's text over a moment late
            try:
                pattern = self.page().GetCurrentPattern(10014)
                core = _client().UIAutomationCore
                page = pattern.QueryInterface(core.IUIAutomationTextPattern)
                text = page.DocumentRange.GetText(60000).replace("\ufffc", " ").strip()
                if text:
                    text = re.sub(r"[ \t]{2,}", " ", text)
                    return re.sub(r"[ \t]*\n\s*", "\n", text)
            except Exception:  # noqa: BLE001, S110 - not ready yet, or a page just left
                pass
            time.sleep(0.4)
        return ""

    def typing_in_chrome(self) -> bool:
        """The keyboard is in Chrome's own text box (the find bar), not the page's."""
        focused = _client().IUIAutomation.GetFocusedElement()
        page = self.page()
        return (
            focused.CurrentControlType == 50004
            and not focused.CurrentIsPassword
            and page is not None
            and not _all(page, 30008, True)
        )


def _window() -> _Chrome | None:
    """The user's Chrome window used last. One without tabs is an installed site."""
    from ultron.server import desktop_control as d

    for hwnd in d._windows({"chrome"}):
        chrome = _Chrome(hwnd)
        if chrome.tabs():
            return chrome
    return None


def _until(check: Callable[[], Any], seconds: float = 4) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        time.sleep(0.2)
        try:
            if check():
                return True
        except Exception:  # noqa: BLE001, S110 - the window is changing: look again
            pass
    return False


def _showing(chrome: _Chrome) -> Tab | None:
    return next((t for t in chrome.tabs() if t.showing), None)


def _bring_up(chrome: _Chrome, tab: Tab) -> bool:
    """Make *tab* the one that shows, and see that it does."""

    def shows() -> bool:
        now = _showing(chrome)
        return now is not None and now.id == tab.id

    if not shows():
        chrome.show(tab)
        return _until(shows)
    return True


# -- the tool ----------------------------------------------------------------------


def _short(title: str) -> str:
    return title if len(title) <= 70 else title[:69] + "…"


def _listed(tabs: list[Tab], which: list[int] | None = None) -> list[str]:
    return [
        f"{i + 1}. {_short(t.title)}"
        for i, t in enumerate(tabs)
        if which is None or i in which
    ]


def _seen(result: str, **data: Any) -> dict[str, Any]:
    """A result with titles in it: pages write those, so the brain gets them as data."""
    return {"untrusted": "Chrome", "data": {"result": result, **data}}


def _do(action: str, value: str) -> Any:
    from ultron.server import desktop_control as d

    if action not in _ACTIONS:
        return "Unknown action."
    chrome = _window()
    if chrome is None:
        return _NO_CHROME
    tabs = chrome.tabs()
    now = next((t for t in tabs if t.showing), None)
    title = _short(now.title) if now else ""

    if action == "list":
        return _seen(f"{len(tabs)} open", showing=title, tabs=_listed(tabs))

    if action in ("switch", "close"):
        hits = fitting(tabs, value)
        if not hits:
            return _seen("NOT done: no tab fits these words.", tabs=_listed(tabs))
        if len({tabs[i].title for i in hits}) > 1:
            return _seen(
                "NOT done: more than one tab fits. Call again with the number of the "
                "right one, or ask the user. Chrome notes behind a title when it plays "
                "sound.",
                tabs=_listed(tabs, hits),
            )
        tab = next((tabs[i] for i in hits if tabs[i].showing), tabs[hits[0]])
        name = _short(tab.title)
        if action == "switch":
            if not _bring_up(chrome, tab):
                return _seen("NOT done: Chrome didn't switch to it.", tab=name)
            return (
                _seen("On this tab now.", tab=name)
                if d.focus(chrome.hwnd)
                else _NO_FOCUS
            )
        if len(tabs) == 1:
            return (
                "NOT done: it is the only tab, so closing it closes the window. If the "
                "user wants that, call close_app Chrome."
            )
        twins = (
            f" {len(hits)} open tabs have this name; this closes one."
            if len(hits) > 1
            else ""
        )
        return {
            "confirm": f"I'm about to close the tab “{name}” in Chrome.{twins} "
            "Say yes to close it, or cancel.",
            "action": "close",
            "args": {"window": chrome.hwnd, "tab": list(tab.id), "title": tab.title},
        }

    if action in ("new", "reopen"):
        if not d.focus(chrome.hwnd):
            return _NO_FOCUS
        d.press("ctrl+t" if action == "new" else "ctrl+shift+t")
        if not _until(lambda: len(chrome.tabs()) > len(tabs)):
            return "NOT done: no tab was added to this window."
        if action == "new":
            return "Opened a new tab."
        time.sleep(0.5)  # its title comes a moment later
        back = _showing(chrome)
        return _seen("Opened it again.", tab=_short(back.title) if back else "")

    if action == "read":
        if chrome.has_password():
            return _SECRET
        text = chrome.text()
        if not text:
            return "I couldn't get this page's text."
        return {
            "untrusted": "a web page",
            "data": {
                "title": title,
                "text": text[:_READ_MAX],
                "cut": len(text) > _READ_MAX,
            },
        }

    if action == "find":
        if not _plain(value):
            return "What should I find on the page?"
        if chrome.has_password():
            return _SECRET
        if _plain(value) not in _plain(chrome.text()):
            return (
                f"NOT found: “{value}” isn't written on this page. Try another word, "
                "or tell the user."
            )
        if not d.focus(chrome.hwnd):
            return _NO_FOCUS
        d.press("ctrl+f")
        # Some sites take Ctrl+F for themselves: never type into the page.
        if not _until(chrome.typing_in_chrome, 2):
            return (
                "It is on the page, but Chrome's find bar didn't open, so I typed "
                "nothing."
            )
        d.type_text(value)
        return f"“{value}” is on the page; I typed it in Chrome's find bar."

    if not d.focus(chrome.hwnd):
        return _NO_FOCUS
    before = (chrome.address(), now.title if now else "")
    d.press(_KEYS[action])
    if action == "reload":
        return "Pressed reload."

    def moved() -> bool:
        tab = _showing(chrome)
        return tab is not None and (chrome.address(), tab.title) != before

    if not _until(moved, 5):
        return _seen(f"Pressed {action}, but the page stayed the same.", page=title)
    tab = _showing(chrome)
    return _seen(f"Went {action}.", page=_short(tab.title) if tab else "")


def _close(args: dict[str, Any]) -> str:
    """Close the very tab the user said yes to."""
    from ultron.server import desktop_control as d

    changed = "Chrome's tabs changed since I asked, so I closed nothing. Ask me again."
    if args["window"] not in d._windows({"chrome"}):
        return changed
    chrome, wanted = _Chrome(args["window"]), tuple(args["tab"])
    tabs = chrome.tabs()
    tab = next((t for t in tabs if t.id == wanted), None)
    if tab is None or not _same_page(tab.title, args["title"]) or len(tabs) < 2:
        return changed
    name = _short(tab.title)
    if not _bring_up(chrome, tab) or not d.focus(chrome.hwnd):
        return f"I couldn't bring “{name}” to the front, so I closed nothing."
    tabs = chrome.tabs()  # the user may have switched or closed tabs meanwhile
    if len(tabs) < 2 or not any(t.showing and t.id == wanted for t in tabs):
        return changed
    d.press("ctrl+w")

    def gone() -> bool:
        left = chrome.tabs()
        return bool(left) and all(t.id != wanted for t in left)

    if not _until(gone):
        return f"“{name}” is NOT closed. The page may be asking whether to leave it."
    return f"Closed the tab “{name}”."


def run(name: str, args: dict[str, Any], said: str) -> Any:
    """Run the tool; closing a tab is only prepared here ({"confirm": ...})."""
    if sys.platform != "win32":
        return "Chrome's tabs can only be used on Windows for now."
    # desktop_control first: it sets the COM mode uiautomation starts with
    from ultron.server import desktop_control  # noqa: F401

    import uiautomation as auto  # isort: skip

    with auto.UIAutomationInitializerInThread():
        value = " ".join(str(args.get("value") or "").split())[:200]
        return _do(str(args.get("action", "")), value)


def execute(action: str, args: dict[str, Any]) -> str:
    """Run what the user said yes to."""
    if action != "close" or sys.platform != "win32":
        return f"Unknown Chrome action {action}"
    from ultron.server import desktop_control  # noqa: F401

    import uiautomation as auto  # isort: skip

    with auto.UIAutomationInitializerInThread():
        return _close(args)
