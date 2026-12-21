"""Render the app logo (the sync cloud, skyfold/ui/icons.draw_logo) to the exe's .ico.

`python tools_make_icon.py` writes skyfold.ico (16-256 px, the sizes DESIGN.md asks for).
`python tools_make_icon.py --docs` also redraws the README logo and the website's icons and favicon.
"""
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter

from skyfold.ui.icons import draw_logo
from skyfold.ui.tokens import ICON_SIZES

app = QGuiApplication(sys.argv)
from PIL import Image  # noqa: E402


def render(size: int) -> Image.Image:
    img = QImage(size, size, QImage.Format_RGBA8888)
    img.fill(Qt.transparent)
    p = QPainter(img)
    draw_logo(p, size)
    p.end()
    return Image.frombuffer("RGBA", (size, size), bytes(img.constBits()), "raw", "RGBA", 0, 1).copy()


ICO_SIZES = tuple(reversed(ICON_SIZES))
frames = [render(s) for s in ICO_SIZES]
frames[0].save("skyfold.ico", sizes=[(f.width, f.height) for f in frames], append_images=frames[1:])
print("icon ok")

if "--docs" in sys.argv:
    render(1024).save("docs/screenshots/logo.png")
    for size in (48, 96, 192, 512):
        render(size).save(f"site/assets/icon-{size}.png")
    fav = [render(s) for s in (48, 32, 16)]
    fav[0].save("site/favicon.ico", sizes=[(f.width, f.height) for f in fav], append_images=fav[1:])
    print("docs and site icons ok")
