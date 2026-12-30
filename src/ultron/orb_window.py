"""The floating orb's picture and movement, and a truly see-through window for it.

Tk can only hide one exact colour, so the orb's soft glow was mixed with near-black and
showed as a dark disc. Windows' layered windows take a see-through value per pixel.
"""

from __future__ import annotations

import ctypes
import math
import sys
from ctypes import wintypes
from typing import Any

ORB_ROOM = 1.5  # the picture's size next to the orb's: room to grow and stretch


def glow(frame: Any) -> Any:
    """An orb frame as pure light: what was dark becomes see-through, not black."""
    import numpy as np
    from PIL import Image

    px = np.asarray(frame.convert("RGBA"), dtype=np.float32) / 255
    peak = px[..., :3].max(axis=2)
    light = (
        peak * px[..., 3]
    ) ** 0.8  # a little fuller, so it holds on a bright wallpaper
    colour = px[..., :3] / np.maximum(peak, 1e-3)[..., None]
    out = np.dstack((colour, light))
    return Image.fromarray((out.clip(0, 1) * 255).round().astype("uint8"), "RGBA")


def name_tag(px: int, colour: str) -> Any:
    """ "ULTRON" with a thin soft shadow, so it reads on any wallpaper."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    try:
        font = ImageFont.truetype("segoeuib.ttf", px)
    except OSError:
        font = ImageFont.load_default(px)
    x0, y0, x1, y1 = font.getbbox("ULTRON")
    pad = max(3, px // 6)
    size, at = (x1 - x0 + 2 * pad, y1 - y0 + 2 * pad), (pad - x0, pad - y0)
    shadow = Image.new("RGBA", size)
    ImageDraw.Draw(shadow).text(at, "ULTRON", font=font, fill=(0, 0, 0, 170))
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(1, px / 16)))
    text = Image.new("RGBA", size)
    ImageDraw.Draw(text).text(at, "ULTRON", font=font, fill=colour)
    return Image.alpha_composite(shadow, text)


def compose(frame: Any, tag: Any, motion: Motion | None = None) -> tuple[Any, int, int]:
    """The whole picture, and where the orb's centre is in it."""
    from PIL import Image

    orb = frame.width
    room = round(orb * ORB_ROOM)
    width = max(room, tag.width if tag else 0)
    cx, cy = width // 2, room // 2
    # The name sits just under the orb, inside the room kept for the animation.
    top = cy + orb // 2
    height = max(room, top + tag.height if tag else 0)
    out = Image.new("RGBA", (width, height))
    corner = (cx - orb // 2, cy - orb // 2)
    if motion is not None and not motion.still:
        big = Image.new("RGBA", (room, room))
        big.paste(frame, ((room - orb) // 2, (room - orb) // 2))
        c = room / 2
        a, b, d, e = motion.shape()
        big = big.transform(
            big.size,
            Image.Transform.AFFINE,
            (a, b, c - a * c - b * c, d, e, c - d * c - e * c),
            Image.Resampling.BILINEAR,
        )
        frame, corner = big, (cx - room // 2, 0)
    out.alpha_composite(frame, (max(0, corner[0]), max(0, corner[1])))
    if tag:
        out.alpha_composite(tag, ((width - tag.width) // 2, top))
    return out, cx, cy


class Motion:
    """The orb being carried: it trails the pointer like a drop, stretches the way it
    flies, grows a little while held and settles with a small bounce."""

    def __init__(self, x: float, y: float) -> None:
        self.x, self.y = float(x), float(y)
        self.tx, self.ty = self.x, self.y
        self.vx = self.vy = 0.0
        self.scale, self.vs = 1.0, 0.0
        self.held = False

    @property
    def still(self) -> bool:
        return (
            not self.held
            and math.hypot(self.vx, self.vy) < 8
            and math.hypot(self.tx - self.x, self.ty - self.y) < 0.6
            and abs(self.scale - 1) < 0.004
            and abs(self.vs) < 0.05
        )

    def step(self, dt: float) -> None:
        left = min(dt, 0.1)
        while left > 1e-6:  # small steps: a slow frame must not make the spring blow up
            h = min(left, 0.005)
            left -= h
            k, c = (420.0, 26.0) if self.held else (260.0, 17.0)
            self.vx += (k * (self.tx - self.x) - c * self.vx) * h
            self.vy += (k * (self.ty - self.y) - c * self.vy) * h
            self.x += self.vx * h
            self.y += self.vy * h
            self.vs += (
                300.0 * ((1.14 if self.held else 1.0) - self.scale) - 15.0 * self.vs
            ) * h
            self.scale += self.vs * h
        if self.still:
            self.x, self.y, self.vx, self.vy = self.tx, self.ty, 0.0, 0.0
            self.scale, self.vs = 1.0, 0.0

    def shape(self) -> tuple[float, float, float, float]:
        """The picture transform (output to input): grown, and stretched along the way
        it moves while thinning across it, so it keeps its volume."""
        speed = math.hypot(self.vx, self.vy)
        pull = 1 + min(0.22, speed / 6000)
        turn = math.atan2(self.vy, self.vx) if speed > 1 else 0.0
        along, across = 1 / (self.scale * pull), pull / self.scale
        cos, sin = math.cos(turn), math.sin(turn)
        return (
            along * cos * cos + across * sin * sin,
            (along - across) * cos * sin,
            (along - across) * cos * sin,
            along * sin * sin + across * cos * cos,
        )


def animations_on() -> bool:
    """Windows' "Animation effects" switch: off means the orb simply follows."""
    if sys.platform != "win32":
        return True
    on = wintypes.BOOL(True)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)
    return bool(on.value)


class _Blend(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ubyte) for n in ("op", "flags", "alpha", "format")]


class _Header(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("width", wintypes.LONG),
        ("height", wintypes.LONG),
        ("planes", wintypes.WORD),
        ("bits", wintypes.WORD),
        ("compression", wintypes.DWORD),
        ("image", wintypes.DWORD),
        ("xppm", wintypes.LONG),
        ("yppm", wintypes.LONG),
        ("used", wintypes.DWORD),
        ("important", wintypes.DWORD),
    ]


def _api() -> tuple[Any, Any]:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    handle = wintypes.HANDLE
    user32.GetAncestor.argtypes, user32.GetAncestor.restype = (
        [handle, wintypes.UINT],
        handle,
    )
    user32.GetDC.argtypes, user32.GetDC.restype = [handle], handle
    user32.ReleaseDC.argtypes = [handle, handle]
    user32.GetWindowLongW.argtypes = [handle, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [handle, ctypes.c_int, ctypes.c_long]
    user32.UpdateLayeredWindow.argtypes = [
        handle, handle, ctypes.c_void_p, ctypes.c_void_p, handle, ctypes.c_void_p,
        wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
    ]  # fmt: skip
    gdi32.CreateCompatibleDC.argtypes, gdi32.CreateCompatibleDC.restype = (
        [handle],
        handle,
    )
    gdi32.CreateDIBSection.argtypes = [
        handle, ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, handle, wintypes.DWORD,
    ]  # fmt: skip
    gdi32.CreateDIBSection.restype = handle
    gdi32.SelectObject.argtypes, gdi32.SelectObject.restype = [handle, handle], handle
    gdi32.DeleteObject.argtypes = [handle]
    gdi32.DeleteDC.argtypes = [handle]
    return user32, gdi32


def show(widget_id: int, image: Any, x: int, y: int, alpha: float) -> bool:
    """Put *image* on screen at (x, y) as the window's whole content, each pixel as
    see-through as it says."""
    import numpy as np

    user32, gdi32 = _api()
    hwnd = user32.GetAncestor(widget_id, 2)
    style = user32.GetWindowLongW(hwnd, -20)
    if not style & 0x80000:  # WS_EX_LAYERED; Tk drops it when it touches the window
        user32.SetWindowLongW(hwnd, -20, style | 0x80000)
    px = np.asarray(image, dtype=np.uint16)
    a = px[..., 3:4]
    bgra = np.dstack((px[..., 2::-1] * a // 255, a)).astype("uint8").tobytes()
    w, h = image.size
    head = _Header(ctypes.sizeof(_Header), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    screen = user32.GetDC(None)
    dc = gdi32.CreateCompatibleDC(screen)
    bits = ctypes.c_void_p()
    bitmap = gdi32.CreateDIBSection(
        dc, ctypes.byref(head), 0, ctypes.byref(bits), None, 0
    )
    try:
        if not bitmap:
            return False
        ctypes.memmove(bits, bgra, len(bgra))
        old = gdi32.SelectObject(dc, bitmap)
        ok = user32.UpdateLayeredWindow(
            hwnd,
            screen,
            ctypes.byref(wintypes.POINT(x, y)),
            ctypes.byref(wintypes.SIZE(w, h)),
            dc,
            ctypes.byref(wintypes.POINT(0, 0)),
            0,
            ctypes.byref(_Blend(0, 0, round(255 * alpha), 1)),
            2,
        )
        gdi32.SelectObject(dc, old)
        return bool(ok)
    finally:
        if bitmap:
            gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(dc)
        user32.ReleaseDC(None, screen)
