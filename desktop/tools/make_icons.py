"""Draws the desktop app's pictures: the two menu-bar icons and the 1024 px source of the app icon.

    python3 desktop/tools/make_icons.py OUT_DIR

The menu-bar icons are black on transparent (macOS tints them to suit the menu bar). The app icon is turned into the
.icns/.ico/.png set with: npx @tauri-apps/cli icon OUT_DIR/app-icon.png
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

SCALE = 8  # draw big, shrink for smooth edges


def phone(draw: ImageDraw.ImageDraw, box, width, fill):
    x0, y0, x1, y1 = box
    draw.rounded_rectangle(box, radius=(x1 - x0) * 0.22, outline=fill, width=width)
    cy = y1 - (y1 - y0) * 0.12
    cx = (x0 + x1) / 2
    draw.line([(cx - (x1 - x0) * 0.14, cy), (cx + (x1 - x0) * 0.14, cy)], fill=fill, width=width)


def tray(path: Path, crossed: bool):
    size = 44 * SCALE
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    phone(d, (12 * SCALE, 5 * SCALE, 32 * SCALE, 39 * SCALE), 3 * SCALE, (0, 0, 0, 255))
    if crossed:
        # a gap in the outline along the slash, then the slash
        d.line([(6 * SCALE, 40 * SCALE), (38 * SCALE, 4 * SCALE)], fill=(0, 0, 0, 0), width=8 * SCALE)
        d.line([(6 * SCALE, 40 * SCALE), (38 * SCALE, 4 * SCALE)], fill=(0, 0, 0, 255), width=3 * SCALE)
    img.resize((44, 44), Image.LANCZOS).save(path)


def app_icon(path: Path):
    size = 1024
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # a rounded square, deep teal to dark blue
    base = Image.new("RGBA", (size, size))
    bd = ImageDraw.Draw(base)
    for y in range(size):
        t = y / (size - 1)
        bd.line([(0, y), (size, y)], fill=(int(14 + 8 * t), int(116 - 60 * t), int(144 - 50 * t), 255))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((60, 60, size - 60, size - 60), radius=210, fill=255)
    img.paste(base, (0, 0), mask)
    d = ImageDraw.Draw(img)
    # three phones in a row, the middle one lit
    for i, (x, lit) in enumerate([(210, False), (418, True), (626, False)]):
        box = (x, 260, x + 188, 764)
        d.rounded_rectangle(box, radius=40, fill=(255, 255, 255, 255 if lit else 120))
        d.rounded_rectangle((x + 16, 292, x + 172, 700), radius=24, fill=(8, 52, 74, 255))
        if lit:
            d.ellipse((x + 62, 468, x + 126, 532), fill=(74, 222, 128, 255))
    img.save(path)


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    tray(out / "tray-running.png", crossed=False)
    tray(out / "tray-down.png", crossed=True)
    app_icon(out / "app-icon.png")
    print("wrote", ", ".join(sorted(p.name for p in out.iterdir())))
