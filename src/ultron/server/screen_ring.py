"""Rings and a label on top of the screen for some seconds; clicks go through them.

Runs as its own process, started by show_on_screen.py:
python screen_ring.py '{"boxes": [[x, y, w, h], ...], "text": "...", "seconds": 9}'
"""

from __future__ import annotations

import ctypes
import json
import sys

CLEAR = "#010203"  # this colour is see-through
LABEL_W = 700

Area = tuple[int, int, int, int]  # left, top, width, height


def oval(
    box: tuple[int, int, int, int], area: Area, grow: int = 0
) -> tuple[float, float, float, float]:
    """The ring around *box* (middle and size) in the canvas that covers *area*."""
    x, y, w, h = box[0] - area[0], box[1] - area[1], box[2], box[3]
    rx, ry = max(w / 2, 34) + 16 + grow, max(h / 2, 24) + 14 + grow
    return x - rx, y - ry, x + rx, y + ry


def label_at(box: tuple[int, int, int, int], area: Area) -> tuple[float, float]:
    """The middle of the label: under the ring, above it at the bottom of the screen."""
    x, y, half = box[0] - area[0], box[1] - area[1], max(box[3] / 2, 24)
    below = y + half + 62
    side = min(LABEL_W, area[2]) / 2
    return (
        min(max(x, side), area[2] - side),
        below if below < area[3] - 60 else y - half - 60,
    )


def main() -> None:
    import tkinter as tk

    job = json.loads(sys.argv[1])
    user32 = ctypes.windll.user32
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # the same pixels as UI Automation
    # All monitors together; the first one can be right of or below another.
    area: Area = tuple(user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
    root = tk.Tk()
    root.withdraw()
    root.overrideredirect(True)
    root.geometry(f"{area[2]}x{area[3]}+{area[0]}+{area[1]}")
    root.attributes("-topmost", True, "-transparentcolor", CLEAR)
    canvas = tk.Canvas(root, bg=CLEAR, highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    root.update_idletasks()
    hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
    style = user32.GetWindowLongW(hwnd, -20)
    # layered, clicks go through, no taskbar button, never takes the keyboard
    user32.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20 | 0x80 | 0x8000000)
    root.deiconify()
    beats = max(2, int(job["seconds"] * 2))

    def beat(n: int) -> None:
        if n >= beats:
            root.destroy()
            return
        canvas.delete("all")
        for box in job["boxes"]:
            ring = oval(box, area, grow=10 if n % 2 else 0)
            canvas.create_oval(*ring, outline="#101010", width=13)
            canvas.create_oval(*ring, outline="#ff3b30", width=7)
        text = canvas.create_text(
            *label_at(job["boxes"][0], area),
            text=job["text"],
            fill="white",
            font=("Segoe UI", 20, "bold"),
            width=LABEL_W,
        )
        left, top, right, bottom = canvas.bbox(text)
        canvas.create_rectangle(
            left - 14, top - 8, right + 14, bottom + 8, fill="#c62828", outline=""
        )
        canvas.tag_raise(text)
        root.after(500, beat, n + 1)

    beat(0)
    root.mainloop()


if __name__ == "__main__":
    main()
