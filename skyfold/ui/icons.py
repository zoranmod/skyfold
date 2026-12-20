"""Icons drawn in code, so the app ships without image files and stays crisp at any DPI."""

from __future__ import annotations

import re

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPainterPathStroker, QPen, \
    QPixmap, QPolygonF

from . import tokens as D

STATE_COLORS = {
    "idle": D.INK['ok'],
    "syncing": D.INK['active'],
    "paused": D.INK['warning'],
    "offline": D.INK['neutral'],
    "note": D.INK['neutral'],  # idle, but the pass ended for a reason (stopped, uploads waiting): neutral, not green
    "error": D.INK['error'],
    "auth": D.INK['error'],
    "setup": D.INK['warning'],
    "attention": D.INK['warning'],  # all synced, but a large deletion waits for the user's OK
}



LOGO_MONO = False  # Stealth: the logo in the family's mono grey (set by theme.stylesheet)
TRAY_STYLE = "colour"  # the tray icon: "colour" (the logo, blue) or "mono" (white / black by the taskbar)

# The Skyfold glyph, the sync cloud (sky-design logos/skyfold.svg, D6/D15): a cloud with two arrows cut
# out in opposite directions, on a 64-unit grid. Filled even-odd, so the arrows are holes.
LOGO_PATH = ("M17.5 52C8.9 52 3 46.3 3 38.5C3 31.8 7.6 26.3 14 25C16 16.3 23 11 31.6 11C40.5 11 48 16.7 50.4 25"
             "C57.1 26.1 61.5 31.4 61.5 38.2C61.5 46.4 55.4 52 47.1 52Z M15 31L27 21V27H42L36 32H15Z "
             "M49 37L37 47V41H22L28 36H49Z")
LOGO_GRID = 64.0


def svg_path(d: str) -> QPainterPath:
    """An SVG path's d (absolute M, L, H, V, C and Z only, as the family's logo masters use) as a
    QPainterPath with the even-odd fill rule."""
    path = QPainterPath()
    path.setFillRule(Qt.OddEvenFill)
    tokens = re.findall(r"[MLHVCZ]|-?\d*\.?\d+", d)
    i, cmd, x, y = 0, "", 0.0, 0.0

    def num() -> float:
        nonlocal i
        i += 1
        return float(tokens[i - 1])

    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
            if cmd == "Z":
                path.closeSubpath()
                continue
        if cmd == "M":
            x, y = num(), num()
            path.moveTo(x, y)
            cmd = "L"  # (more pairs after an M are lines)
        elif cmd == "L":
            x, y = num(), num()
            path.lineTo(x, y)
        elif cmd == "H":
            x = num()
            path.lineTo(x, y)
        elif cmd == "V":
            y = num()
            path.lineTo(x, y)
        elif cmd == "C":
            c1 = QPointF(num(), num())
            c2 = QPointF(num(), num())
            x, y = num(), num()
            path.cubicTo(c1, c2, QPointF(x, y))
        else:
            raise ValueError(f"unsupported path command {cmd!r}")
    return path


_LOGO = svg_path(LOGO_PATH)


def draw_glyph(p: QPainter, size: float, brush) -> None:
    """The sync cloud filling a size × size square (64-unit grid scaled), in a brush or colour."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / LOGO_GRID, size / LOGO_GRID)
    p.setPen(Qt.NoPen)
    p.setBrush(brush)
    p.drawPath(_LOGO)
    p.restore()


def draw_logo(p: QPainter, size: float) -> None:
    """The app logo: the bare sync cloud with Skyfold's gradient, no tile (the mono grey in Stealth)."""
    from .tokens import LOGO_GRADIENT, LOGO_MONO_COLOUR

    if LOGO_MONO:
        draw_glyph(p, size, QColor(LOGO_MONO_COLOUR))
        return
    k = size / LOGO_GRID
    grad = QLinearGradient(8 * k, 56 * k, 56 * k, 8 * k)  # bottom left to top right, as in the master SVG
    for stop, colour in LOGO_GRADIENT:
        grad.setColorAt(stop, QColor(colour))
    draw_glyph(p, size, grad)


def app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        draw_logo(p, size)
        p.end()
        icon.addPixmap(pm)
    return icon


def taskbar_is_light() -> bool:
    """Windows keeps the taskbar theme separately from the app theme."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "SystemUsesLightTheme")[0] == 1
    except (OSError, ImportError):
        return False


# The app's states as the tray badge's (D10 B). "note" (idle, but the pass ended for a reason: stopped,
# uploads waiting) shows as paused; "idle" has no badge.
TRAY_BADGE = {"syncing": "busy", "paused": "paused", "note": "paused", "offline": "offline", "error": "error",
              "auth": "error", "setup": "attention", "attention": "attention"}


def badge_rect(size: int) -> QRect:
    """The badge's square, 40 % of the icon in its bottom-right corner, on whole pixels."""
    from .tokens import TRAY_STATE

    d = max(5, round(size * TRAY_STATE["size_of_icon"]))
    return QRect(size - d, size - d, d, d)


def _badge_shape(kind: str, r: QRectF) -> QPainterPath:
    """The outline the badge takes up (what the clear ring goes around)."""
    path = QPainterPath()
    if kind in ("busy", "offline"):
        path.addEllipse(r)
    elif kind == "attention":
        path.addPolygon(QPolygonF([QPointF(r.center().x(), r.top()), r.bottomRight(), r.bottomLeft()]))
        path.closeSubpath()
    else:  # paused, error
        path.addRect(r)
    return path


def draw_badge(p: QPainter, size: int, kind: str, colour: QColor, phase: int = 0) -> None:
    """One state's badge: busy = a 270° arc (turned by phase, 45° a step), paused = two bars, offline = a
    ring, error = a square, attention = a triangle, cut out of the mark with a ring of clear pixels."""
    from .tokens import TRAY_STATE

    br = badge_rect(size)
    r = QRectF(br)
    d = br.width()
    gap = max(1, round(size * 0.06))
    stroke = max(2, round(d * 0.25))  # (at least 2 px: a 1 px ring blurs away at 16 px)
    if TRAY_STATE.get("clear_ring", True):
        stroker = QPainterPathStroker()
        stroker.setWidth(2 * gap)
        stroker.setJoinStyle(Qt.MiterJoin)
        shape = _badge_shape(kind, r)
        p.save()
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(*D.QT["library_rgb"]["shadow"]))
        p.drawPath(shape.united(stroker.createStroke(shape)))
        p.restore()
    p.save()
    p.setRenderHint(QPainter.Antialiasing, kind in ("busy", "offline", "attention"))
    if kind in ("busy", "offline"):
        inner = r.adjusted(stroke / 2, stroke / 2, -stroke / 2, -stroke / 2)
        p.setPen(QPen(colour, stroke, Qt.SolidLine, Qt.RoundCap if kind == "busy" else Qt.FlatCap))
        p.setBrush(Qt.NoBrush)
        if kind == "busy":
            p.drawArc(inner, -(phase * 45) * 16, 270 * 16)
        else:
            p.drawEllipse(inner)
    elif kind == "paused":
        bar = max(1, round(d * 0.34))
        p.setPen(Qt.NoPen)
        p.setBrush(colour)
        p.drawRect(QRect(br.left(), br.top(), bar, d))
        p.drawRect(QRect(br.right() + 1 - bar, br.top(), bar, d))
    elif kind == "error":
        p.setPen(Qt.NoPen)
        p.setBrush(colour)
        p.drawRect(br)
    else:  # attention
        p.setPen(Qt.NoPen)
        p.setBrush(colour)
        p.drawPath(_badge_shape(kind, r))
    p.restore()


def tray_icon(state: str, phase: int = 0, light_taskbar: bool | None = None) -> QIcon:
    """The monochrome sync cloud, white on a dark taskbar and near-black on a light one, like Windows'
    own tray icons (Stealth: the family's mono grey on a dark taskbar). All well: just the mark.
    Anything else: a status badge in the corner, coloured by the taskbar (also in Stealth: it is the
    one place it keeps colour) and with a shape of its own, so colour is not the only cue."""
    from .tokens import LOGO_MONO_COLOUR, TRAY_STATE

    light = taskbar_is_light() if light_taskbar is None else light_taskbar
    # the owner's choice: the blue logo (Settings -> General -> Tray icon). Stealth's logo is a light grey,
    # lost on a light taskbar: there it is the near-black mark, as the "White or black" choice draws it.
    colour = TRAY_STYLE == "colour" and not (LOGO_MONO and light)
    if light:
        fg = TRAY_STATE["mark_on_light_taskbar"]
    else:
        fg = LOGO_MONO_COLOUR if LOGO_MONO else TRAY_STATE["mark_on_dark_taskbar"]
    kind = TRAY_BADGE.get(state)
    colours = TRAY_STATE["light" if light else "dark"]
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        if colour:
            draw_logo(p, size)  # (Stealth: the logo's mono grey)
        else:
            draw_glyph(p, size, QColor(fg))
        if kind:
            draw_badge(p, size, kind, QColor(colours[kind]), phase)
        p.end()
        icon.addPixmap(pm)
    return icon


def glyph(name: str, color: str, size: int = D.SIZE["icon_grid"]) -> QIcon:
    """Small line icons for buttons and activity rows (the 1.1 icon set, see svgicons)."""
    from . import svgicons

    if name in svgicons.ICONS:
        return svgicons.icon(name, color, size)
    pm = QPixmap(size * 2, size * 2)  # a name the set doesn't have: an empty icon of that size
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    return QIcon(pm)
