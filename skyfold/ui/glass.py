"""The Sky family's drawn glass (D13): Skyshot's src/glass.rs for Qt.

Before a surface shows, the screen under it is taken (a snapshot in memory, never saved), shrunk to a
quarter, blurred (radius = the shorter side / 7, kept 5..22, in the quarter-size image), calmed on a
large surface (its colours pulled towards their average, so a bright window behind is a hint, not a
cloud) and tinted with the theme's glass colour: denser over a bright backdrop (Light: over a dark one),
nearly black in OLED. The numbers are sky-tokens.json's glass.drawn.

Windows 11 rounds the frameless window's corners and draws its shadow and edge (flyout.round_corners),
so the glass fills the whole window. Without a snapshot (capture not possible, transparency effects off)
the window paints its solid surface, as before.

Skyshot blurs with three box passes in its own code. Here Qt's blur (C++) does the work: a Gaussian of the
same spread (three box passes of radius r spread as much as a Gaussian of sigma = sqrt(r(r + 1)); Qt's
blur radius R spreads about 0.45 R).
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QGraphicsBlurEffect, QGraphicsPixmapItem, QGraphicsScene

from .tokens import GLASS, OLED, TOKENS

OLED_BG = OLED["bg"].lower()  # (OLED Stealth has the same black)

DRAWN = {k: v for k, v in TOKENS["glass"]["drawn"].items() if not k.startswith("$")}
DOWN = DRAWN["downscale"]
QT_BLUR_PER_SIGMA = 1 / 0.45  # Qt's blur radius for a Gaussian of sigma 1 (measured)

# How dense the tint starts, by surface. A window's is per theme (glass.drawn.window_tint_alpha): with one
# value for all, Light turned grey over a dark desktop and Dark washed out over a bright one. A note starts
# at 150 (and calms as if a fifth larger).
WINDOW_TINT = None
NOTE_TINT = 150
NOTE_CALM_SCALE = 0.8


def box_radius(w: int, h: int) -> int:
    """Skyshot's blur radius in the quarter-size image of w x h (device) pixels: shorter side / 7, 5..22."""
    bw, bh = -(-w // DOWN), -(-h // DOWN)
    return max(5, min(22, min(bw, bh) // 7))


def keep(w: float, h: float) -> float:
    """How much of the backdrop a surface of w x h design units keeps (the rest is its average colour):
    all of it up to 192 units, down to 22 % at 480."""
    return max(DRAWN["calm_min_keep"], min(1.0, 1.0 - (min(w, h) - DRAWN["calm_from"]) / DRAWN["calm_span"]))


def kind_of(c: dict[str, str]) -> str:
    """Which glass a palette has: light, dark, stealth (a neutral grey tint) or oled (black glass,
    also OLED Stealth)."""
    if c.get("bg", "").lower() == OLED_BG:
        return "oled"
    if "glass_tint" in c:
        return "stealth"
    return "dark" if QColor(c["bg"]).lightness() < 128 else "light"


def tint_alpha(kind: str, lum: int, base: int | None = WINDOW_TINT) -> int:
    """How dense the tint is over a backdrop of average brightness lum (0..255): denser over a bright one
    (Light: over a dark one), never above 240; OLED 238..248. base: where a surface other than a window
    starts (a note: 150)."""
    if kind == "oled":
        lo, hi = DRAWN["oled_tint_alpha"]
        return lo + (hi - lo) * lum // 255
    if kind == "light" and DRAWN["tint_light_inverted"]:
        lum = 255 - lum
    start, top = DRAWN["window_tint_alpha"][kind]
    start = start if base is None else base
    return min(DRAWN["tint_alpha_cap"], start + (top - start) * lum // 255)


def _rgba(text: str) -> QColor:
    r, g, b, a = (int(x) for x in text.strip()[5:-1].split(","))
    return QColor(r, g, b, a)


def _blur(img: QImage, radius: int) -> QImage:
    """img blurred like three box passes of `radius` each way, its edges extended (not darkened)."""
    sigma = math.sqrt(radius * (radius + 1))
    pad = int(math.ceil(3 * sigma)) + 1
    w, h = img.width(), img.height()
    big = QImage(w + 2 * pad, h + 2 * pad, QImage.Format_ARGB32_Premultiplied)
    p = QPainter(big)
    p.setRenderHint(QPainter.SmoothPixmapTransform, False)
    p.drawImage(QRect(pad, pad, w, h), img)
    # the edges stretched outwards (Skyshot clamps at the edge the same way)
    p.drawImage(QRect(0, pad, pad, h), img, QRect(0, 0, 1, h))
    p.drawImage(QRect(pad + w, pad, pad, h), img, QRect(w - 1, 0, 1, h))
    p.drawImage(QRect(pad, 0, w, pad), img, QRect(0, 0, w, 1))
    p.drawImage(QRect(pad, pad + h, w, pad), img, QRect(0, h - 1, w, 1))
    for x, y, cx, cy in ((0, 0, 0, 0), (pad + w, 0, w - 1, 0), (0, pad + h, 0, h - 1), (pad + w, pad + h, w - 1, h - 1)):
        p.fillRect(QRect(x, y, pad, pad), img.pixelColor(cx, cy))
    p.end()
    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(QPixmap.fromImage(big))
    effect = QGraphicsBlurEffect()
    effect.setBlurHints(QGraphicsBlurEffect.QualityHint)
    effect.setBlurRadius(sigma * QT_BLUR_PER_SIGMA)
    item.setGraphicsEffect(effect)
    scene.addItem(item)
    scene.setSceneRect(QRectF(big.rect()))
    out = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.black)
    p = QPainter(out)
    scene.render(p, QRectF(0, 0, w, h), QRectF(pad, pad, w, h))
    p.end()
    return out


def backdrop(shot: QImage) -> QImage:
    """Skyshot's backdrop(): the shot at a quarter size, blurred."""
    w, h = shot.width(), shot.height()
    small = shot.scaled(max(1, -(-w // DOWN)), max(1, -(-h // DOWN)), Qt.IgnoreAspectRatio,
                        Qt.SmoothTransformation).convertToFormat(QImage.Format_ARGB32_Premultiplied)
    return _blur(small, box_radius(w, h))


def average(img: QImage) -> QColor:
    """The average colour of an image."""
    one = img.scaled(1, 1, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    c = one.pixelColor(0, 0)
    c.setAlpha(255)
    return c


def compose(shot: QImage, size_units: tuple[float, float], kind: str, scale: float = 1.0,
            base: int | None = WINDOW_TINT) -> QImage:
    """The glass for a surface: the shot (device pixels) blurred, calmed and tinted, at the shot's size.
    size_units: the surface in design units (for the calming); scale: device pixels per unit."""
    bd = backdrop(shot)
    if kind == "stealth" and DRAWN["stealth_neutral_backdrop"]:  # (a theme without colour takes none from behind)
        bd = bd.convertToFormat(QImage.Format_Grayscale8).convertToFormat(QImage.Format_ARGB32_Premultiplied)
    if kind == "light":  # (a white theme takes a hint of the colour behind it: over a blue desktop it turned blue)
        grey = bd.convertToFormat(QImage.Format_Grayscale8)
        p = QPainter(bd)
        p.setOpacity(1.0 - DRAWN["light_backdrop_colour"])
        p.drawImage(0, 0, grey)
        p.end()
    out = QImage(shot.size(), QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.black)
    p = QPainter(out)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.drawImage(QRectF(out.rect()), bd, QRectF(bd.rect()))  # (bilinear, as Skyshot's pattern)
    avg = average(bd)
    k = keep(*size_units)
    if k < 1.0:
        calm = QColor(avg)
        calm.setAlphaF(1.0 - k)
        p.fillRect(out.rect(), calm)
    lum = (avg.red() + 2 * avg.green() + avg.blue()) // 4
    tint = _rgba(GLASS[kind]["tint"])
    tint.setAlpha(tint_alpha(kind, lum, base))
    p.fillRect(out.rect(), tint)
    p.end()
    out.setDevicePixelRatio(scale)
    return out


def supported() -> bool:
    """Whether glass may be drawn besides backdrop.glass_supported() (Windows 11 with "Transparency
    effects" on): not in a remote session, where a snapshot is slow and the picture poor."""
    import sys

    if sys.platform != "win32":
        return True
    try:
        import ctypes

        return not ctypes.windll.user32.GetSystemMetrics(0x1000)  # SM_REMOTESESSION
    except Exception:  # noqa: BLE001
        return True


class Glass:
    """The drawn glass of one window. take() before the window shows (and after it moved for good);
    paint() in its paintEvent. The snapshot is the whole screen the window opens on, so the window may
    still grow or slide (a note gliding in) without a new one."""

    def __init__(self, base: int | None = WINDOW_TINT, calm_scale: float = 1.0) -> None:
        self.base, self.calm_scale = base, calm_scale  # (a note: NOTE_TINT and NOTE_CALM_SCALE, as Skyshot's)
        self._shot: QImage | None = None
        self._origin = QPoint()  # the snapshot's top left, in global (logical) coordinates
        self._dpr = 1.0
        self._cache: tuple[tuple, QImage] | None = None

    def take(self, where: QRect) -> bool:
        """Take the screen under where (global, logical). False: no snapshot (paint the solid surface)."""
        self._cache = None
        self._shot = None
        screen = QGuiApplication.screenAt(where.center()) or QGuiApplication.primaryScreen()
        if screen is None:
            return False
        geo = screen.geometry()
        try:
            pm = screen.grabWindow(0, 0, 0, geo.width(), geo.height())
        except Exception:  # noqa: BLE001 - no snapshot: the solid surface
            return False
        if pm.isNull():
            return False
        self._shot = pm.toImage()
        self._origin = geo.topLeft()
        self._dpr = pm.devicePixelRatio() or screen.devicePixelRatio() or 1.0
        return True

    def covers(self, where: QRect) -> bool:
        """The snapshot is of the screen where is on."""
        screen = QGuiApplication.screenAt(where.center())
        return self._shot is not None and screen is not None and screen.geometry().topLeft() == self._origin

    def forget(self) -> None:
        """Drop the snapshot (the window was hidden: nothing of the screen is kept)."""
        self._shot = None
        self._cache = None

    @property
    def ready(self) -> bool:
        return self._shot is not None

    def image(self, rect: QRect, kind: str) -> QImage | None:
        """The glass for a window at rect (global, logical), or None without a snapshot."""
        if self._shot is None or rect.isEmpty():
            return None
        key = (rect.x(), rect.y(), rect.width(), rect.height(), kind)
        if self._cache and self._cache[0] == key:
            return self._cache[1]
        d = self._dpr
        local = rect.translated(-self._origin)
        src = QRect(round(local.x() * d), round(local.y() * d), round(rect.width() * d), round(rect.height() * d))
        if src.intersected(self._shot.rect()) != src:
            return None  # (partly off the snapshot's screen: the solid surface, never a stretched picture)
        size = (rect.width() / self.calm_scale, rect.height() / self.calm_scale)
        img = compose(self._shot.copy(src), size, kind, d, self.base)
        self._cache = (key, img)
        return img

    def paint(self, p: QPainter, widget, palette: dict[str, str], tallest: int = 0) -> bool:
        """Fill the widget with its glass; False if there is none (the caller paints the solid surface).
        tallest: how tall the window can become (as far as the screen goes). Its glass is then made once
        for that height, so it neither changes nor is computed again while the window grows or shrinks."""
        where = QRect(widget.mapToGlobal(QPoint(0, 0)), widget.size())
        whole = QRect(where)
        if tallest and self._shot is not None:
            below = self._origin.y() + round(self._shot.height() / self._dpr) - where.y()
            whole.setHeight(max(where.height(), min(tallest, below)))
        img = self.image(whole, kind_of(palette))
        if img is None:
            return False
        p.save()
        p.setCompositionMode(QPainter.CompositionMode_Source)
        part = QRectF(0, 0, img.width(), img.height() * where.height() / whole.height())
        p.drawImage(QRectF(widget.rect()), img, part)
        p.restore()
        return True
