"""Draws the Microsoft Store package's icons from Skyfold's logo (skyfold/ui/icons.draw_logo, colours
from sky-tokens.json): no new art, the same sync cloud as Skyfold.exe's icon.

python packaging/msix/make-icons.py   (from the repository's root; writes packaging/msix/Assets)

The app-list icon (Square44x44Logo) and the Store logo fill their square like the .ico does; the
Start tiles (Square150x150, Wide310x150) carry the logo at 60 % of the tile's height in the middle,
as Windows' own tiles do. Each in the scales Windows asks for (100, 200, 400 %), and the app-list
icon also in the exact sizes the taskbar and Explorer use (targetsize), plated and unplated.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402

from skyfold.ui.icons import draw_logo  # noqa: E402

app = QGuiApplication(sys.argv)
OUT = Path(__file__).resolve().parent / "Assets"
TILE_LOGO = 0.6  # the logo's share of a tile's height


def canvas(w: int, h: int, logo: int) -> QImage:
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.translate((w - logo) / 2, (h - logo) / 2)
    draw_logo(p, logo)
    p.end()
    return img


def save(img: QImage, name: str) -> None:
    if not img.save(str(OUT / name)):
        raise SystemExit(f"could not write {name}")


OUT.mkdir(exist_ok=True)
for old in OUT.glob("*.png"):
    old.unlink()
for scale in (100, 200, 400):
    k = scale / 100
    save(canvas(round(44 * k), round(44 * k), round(44 * k)), f"Square44x44Logo.scale-{scale}.png")
    save(canvas(round(50 * k), round(50 * k), round(50 * k)), f"StoreLogo.scale-{scale}.png")
    tile = round(150 * k * TILE_LOGO)
    save(canvas(round(150 * k), round(150 * k), tile), f"Square150x150Logo.scale-{scale}.png")
    save(canvas(round(310 * k), round(150 * k), tile), f"Wide310x150Logo.scale-{scale}.png")
for size in (16, 24, 32, 48, 256):
    img = canvas(size, size, size)
    for form in ("", "_altform-unplated", "_altform-lightunplated"):
        save(img, f"Square44x44Logo.targetsize-{size}{form}.png")
print(f"{len(list(OUT.glob('*.png')))} icons in {OUT.relative_to(ROOT)}")
