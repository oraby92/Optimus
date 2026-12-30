"""An app that exists only in a test: pages of items, and what a click on one opens."""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace as NS

import pytest

from tests.clock_fakes import own_clock


class FakeApp:
    """Stands in for the screen, the mouse and the keyboard of screen_task."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, start: str = "home") -> None:
        from ultron.server import desktop_control as d
        from ultron.server import screen_safety, screen_task

        self.el = d._El
        self.page = start
        self.pages: dict[str, list] = {}  # page -> its items
        self.opens: dict[str, str] = {}  # item or key -> the page it leads to
        self.names: dict[str, str] = {}  # page -> the window's title, else its name
        self.shows: dict[str, list[str]] = {}  # page -> text that can't be pressed
        self.focused: tuple[str, str] | None = None  # (name, kind) with the keyboard
        self.held: dict[str, str | None] = {}  # text in a box; None: unreadable
        self.did: list = []  # real input, in order
        self.halt = False
        self.now = [0.0]
        self.win = NS(NativeWindowHandle=1, ClassName="App", Name="")

        clock = own_clock(
            monkeypatch,
            screen_task,
            sleep=lambda s: self.now.__setitem__(0, self.now[0] + s),
            monotonic=lambda: self.now[0],
        )
        self.clock = clock
        for name, fake in {
            "_win": lambda h: self.win,
            "_look": lambda h, settle: list(self.items()),
            "_uncovered": list,
            "_on_top": lambda e: True,
            "_under": lambda x, y: [
                e.name for e in self.items() if (e.x, e.y) == (x, y)
            ],
            "_written": lambda h: self.shows.get(self.page, []),
            "_title": lambda h: self.names.get(self.page, self.page),
            "_focus": lambda h: str(self.focused),
            "_nudge": lambda h: None,
            "_last_touch": lambda: 1,
            "sounding": lambda h: False,
            "_all_text": lambda h: self.shows.get(self.page, []),
        }.items():
            monkeypatch.setattr(screen_task, name, fake)
        monkeypatch.setattr("uiautomation.GetFocusedControl", self._focused)
        monkeypatch.setattr(screen_safety, "closed", lambda w: False)
        monkeypatch.setattr(screen_safety, "process", lambda h: "app")
        monkeypatch.setattr(d, "_snapshot", lambda *a, **k: self.items())
        monkeypatch.setattr(d, "_front", lambda: 1)
        monkeypatch.setattr(d, "focus", lambda h: True)
        monkeypatch.setattr(d, "HALT", lambda: self.halt)
        monkeypatch.setattr(d, "click_at", self._click)
        monkeypatch.setattr(d, "press", self._press)
        monkeypatch.setattr(d, "type_text", self._typed)

    def _focused(self) -> NS:
        name, kind = self.focused or ("", "Pane")
        held = self.held.get(name, "")

        def pattern(_which: int) -> NS | None:
            return None if held is None else NS(Value=held)

        return NS(
            Name=name,
            ControlTypeName=kind + "Control",
            IsPassword=False,
            GetPattern=pattern,
        )

    def _typed(self, text: str) -> None:
        self.did.append(f"type {text}")
        if self.focused:
            self.held[self.focused[0]] = text

    def items(self) -> list:
        return self.pages.get(self.page, [])

    def add(self, page: str, *names: str, kind: str = "Button") -> None:
        there = self.pages.setdefault(page, [])
        for name in names:
            y = 100 + 40 * len(there)
            there.append(self.el(name, kind, 300, y, False, 80, 30))

    def _click(self, x: int, y: int, **how: bool) -> None:
        item = next(e for e in self.items() if (e.x, e.y) == (x, y))
        self.did.append(f"click {item.name}")
        self.focused = (item.name, item.type) if item.type == "Edit" else None
        self.page = self.opens.get(item.name, self.page)

    def _press(self, combo: str) -> None:
        self.did.append(combo)
        self.page = self.opens.get(combo, self.page)

    def answers(self, monkeypatch: pytest.MonkeyPatch, *replies: str) -> list[str]:
        """The AI says these, one after another; returns what it was asked."""
        from ultron.server import screen_task

        left, asked = list(replies), []
        monkeypatch.setattr(
            screen_task, "ask", lambda p: asked.append(p) or left.pop(0)
        )
        return asked

    def job(self, goal: str = "goal", check: Callable[[], bool] | None = None):
        from ultron.server import screen_task

        return screen_task.work(lambda: 1, goal, "app", check)
