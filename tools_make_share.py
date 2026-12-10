"""Draw the website's share image (site/assets/share.png, 1200 x 630) from the README screenshots.

    SKYFOLD_SHOT_GLASS=0 SKYFOLD_SHOT_ONLY=flyout-dark,settings-bookmarks python tools_screenshots.py <dir>
    python tools_make_share.py <dir>

(The windows without the painted wallpaper the README pictures have behind them.)

The logo, the name and the line under it sit in the centre square, because WhatsApp crops a centre
square; Settings shows at the left edge and the tray panel at the right, as on the website. Colours
come from the design tokens.
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QRadialGradient  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
for f in ("SegUIVar.ttf", "segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "segoeuil.ttf"):
    p = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / f
    if p.exists():
        QFontDatabase.addApplicationFont(str(p))

from skyfold.ui import icons, theme  # noqa: E402

SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "screenshots"
OUT = ROOT / "site" / "assets" / "share.png"
W, H = 1200, 630
c = theme.DARK


def font(size: int, weight=QFont.Normal, display: bool = True) -> QFont:
    f = QFont()
    f.setFamilies(["Segoe UI Variable Display" if display else "Segoe UI Variable Text", "Segoe UI"])
    f.setPixelSize(size)
    f.setWeight(weight)
    return f


img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
img.fill(QColor(c["bg"]))
p = QPainter(img)
p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)

# a soft glow of the accent behind the centre, fading into the window colour
glow = QRadialGradient(QPointF(W / 2, H * 0.42), W * 0.42)
accent = QColor(c["accent"])
accent.setAlpha(70)
glow.setColorAt(0.0, accent)
edge = QColor(c["bg"])
edge.setAlpha(0)
glow.setColorAt(1.0, edge)
p.fillRect(img.rect(), glow)

# Settings at the left edge and the tray panel at the right, partly off the picture, a little dimmed
settings = QImage(str(SHOTS / "settings-bookmarks.png"))
panel = QImage(str(SHOTS / "flyout-dark.png"))
p.setOpacity(0.55)
if not settings.isNull():
    p.drawImage(QPointF(-settings.width() + 250, (H - settings.height()) / 2 + 40), settings)
p.setOpacity(0.9)
if not panel.isNull():
    p.drawImage(QPointF(W - 270, 20), panel)
p.setOpacity(1.0)

# the logo (the bare sync cloud), the name and the line under it, in the centre square
size = 150
p.save()
p.translate(W / 2 - size / 2, 58)
icons.draw_logo(p, size)
p.restore()
p.setPen(QColor(c["text"]))
p.setFont(font(104, QFont.Bold))
p.drawText(QRectF(0, 205, W, 140), Qt.AlignHCenter | Qt.AlignVCenter, "Skyfold")
p.setPen(QColor(c["muted"]))
p.setFont(font(40, QFont.Light))
p.drawText(QRectF(0, 365, W, 110), Qt.AlignHCenter | Qt.AlignVCenter, "iCloud on Windows,\nin real folders.")
p.setPen(QColor(c["accent_fg"]))
p.setFont(font(26, QFont.DemiBold))
p.drawText(QRectF(0, 495, W, 50), Qt.AlignHCenter | Qt.AlignVCenter, "Free · open source")
p.end()
img.save(str(OUT))
print(OUT, img.width(), img.height())
