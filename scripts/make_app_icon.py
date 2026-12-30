"""Make the see-through app icons (window, shortcut, installer) from the logo.

The logo sits on a black tile. Windows shows an icon's own shape, so the tile looked
like a black box on the desktop. This keeps only the orb: its light, on a deep red body
so it also reads on a bright wallpaper. The phone and PWA icons keep their tile: iOS and
Android cut their own shape and need a filled square.

    python scripts/make_app_icon.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
LOGO = ROOT / "frontend/public/pwa-512x512.png"
TAURI = ROOT / "frontend/src-tauri/icons"
SIZES = [16, 24, 32, 48, 64, 128, 256]
TILE = np.array([10, 4, 5], dtype=np.float32)
FILL = 0.94  # how much of the icon the orb takes


def orb(size: int = 1024) -> Image.Image:
    logo = Image.open(LOGO).convert("RGBA")
    px = np.asarray(logo, dtype=np.float32)
    light = np.clip(px[..., :3] * (px[..., 3:] / 255) - TILE, 0, None)
    # The orb's edge: the furthest bright beads from the middle.
    h, w = light.shape[:2]
    y, x = np.mgrid[0:h, 0:w]
    far = np.hypot(x - (w - 1) / 2, y - (h - 1) / 2)
    radius = float(np.percentile(far[light.max(axis=2) > 90], 99.5)) + 3
    r = far / radius
    body = np.stack([150 - 95 * r**1.6, 20 - 14 * r, 22 - 14 * r], axis=2)
    colour = np.clip(body + light * 1.15, 0, 255)
    alpha = np.clip((radius - far) / 2 + 0.5, 0, 1) * 255
    out = Image.fromarray(np.dstack((colour, alpha)).round().astype("uint8"), "RGBA")
    half = radius / FILL
    c = (w - 1) / 2 + 0.5
    box = (c - half, c - half, c + half, c + half)
    return out.transform(
        (size, size), Image.Transform.EXTENT, box, Image.Resampling.BICUBIC
    )


def main() -> None:
    art = orb()
    small = {s: art.resize((s, s), Image.Resampling.LANCZOS) for s in SIZES}
    for ico in (ROOT / "frontend/public/favicon.ico", TAURI / "icon.ico"):
        small[256].save(
            ico, sizes=[(s, s) for s in SIZES], append_images=list(small.values())
        )
    for name, s in (
        ("32x32", 32),
        ("128x128", 128),
        ("128x128@2x", 256),
        ("256x256", 256),
    ):
        small[s].save(TAURI / f"{name}.png")
    art.resize(Image.open(TAURI / "icon.png").size, Image.Resampling.LANCZOS).save(
        TAURI / "icon.png"
    )
    art.save(TAURI / "icon.icns")


if __name__ == "__main__":
    main()
