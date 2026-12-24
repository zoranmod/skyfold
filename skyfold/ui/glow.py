"""Coloured icon tiles that glow softly under the pointer (the panel's services and its brand mark)."""

from __future__ import annotations

import sys

from PySide6.QtCore import QRect, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QStyle, QStyleOptionToolButton, QStylePainter, QToolButton, QWidget

from . import tokens as D
from .icons import glyph
from .theme import theme_kind


def animations_on() -> bool:
    """False when Windows is set to show no animations (Settings → Accessibility → Visual effects)."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        value = ctypes.c_int(1)
        spi_getclientareaanimation = 0x1042
        if ctypes.windll.user32.SystemParametersInfoW(spi_getclientareaanimation, 0, ctypes.byref(value), 0):
            return bool(value.value)
    except Exception:  # noqa: BLE001 - a missing API only means "animate as usual"
        pass
    return True


def paint_hover(p: QPainter, bounds: QRectF, colour: QColor, light: bool,
                surface: str, level: float = 1.0) -> None:
    """D21/D24. Keep service ink visible and the glow inside the icon slot."""
    if level <= 0:
        return
    hover = D.TOKENS["hover_tile"]
    spec = hover[D.QT["hover"][surface]]
    side = min(D.TOKENS["hover_tile"]["min_press"], bounds.width(), bounds.height())
    tile = QRectF(0, 0, side, side)
    tile.moveCenter(bounds.center())
    radius = D.QT["hover"]["service_radius"]
    path = QPainterPath()
    path.addRoundedRect(tile, radius, radius)
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    tint = QColor(colour)
    for width, alpha in spec["glow"]:
        tint.setAlpha(round(alpha * level))
        p.strokePath(path, QPen(tint, width))
    tint.setAlpha(round(spec["fill_alpha"] * level * (hover["fill_scale_light"] if light else 1)))
    p.fillPath(path, tint)
    tint.setAlpha(round(spec["edge_alpha"] * level))
    p.strokePath(path, QPen(tint, D.METRIC["hairline"]))
    p.restore()


class GlowTile(QWidget):
    """A glyph in the service colour, standing bare (Sky design D24); a rounded tile in a tint of that
    colour fades in only while it is lit (pointer over the row, or keyboard focus)."""

    def __init__(self, glyph_name: str, palette: dict[str, str], color: str, size: int = D.SIZE["caption_button_tile"],
                 icon: int = D.SPACE["l"], hover_self: bool = False) -> None:
        super().__init__()
        self.glyph_name = glyph_name
        self.icon_size = icon
        self.setFixedSize(size, size)
        if hover_self:  # glows under the pointer by itself (the brand mark)
            self.setAttribute(Qt.WA_Hover)
        else:
            self.setAttribute(Qt.WA_TransparentForMouseEvents)  # the row under it takes the clicks
        self._hover_self = hover_self
        self._level = 0.0
        self._hot = False
        # (no graphics effect: Qt renders an effect's widget into an image at whole pixels, which made
        # the tile and its icon soft and jagged at 125 % display scaling; hot only deepens the tint)
        self._anim = QVariantAnimation(self)
        self._anim.valueChanged.connect(self._set_level)
        self.set_palette(palette, color)

    def set_palette(self, palette: dict[str, str], color: str) -> None:
        self.c = palette
        self.color = QColor(color)
        self._light = theme_kind(palette) == "light"
        self._icon = glyph(self.glyph_name, color, self.icon_size)  # drawn at the screen's own pixel density
        self._set_level(self._level)
        self.update()

    def set_hot(self, hot: bool) -> None:
        if hot == self._hot:
            return
        self._hot = hot
        target = 1.0 if hot else 0.0
        self._anim.stop()
        if not animations_on() or not self.isVisible():
            self._set_level(target)
            return
        self._anim.setDuration(D.TOKENS["motion"]["hover_in_ms" if hot else "hover_out_ms"])
        self._anim.setStartValue(self._level)
        self._anim.setEndValue(target)
        self._anim.start()

    def enterEvent(self, e) -> None:  # noqa: N802 - Qt naming
        if self._hover_self:
            self.set_hot(True)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:  # noqa: N802 - Qt naming
        if self._hover_self:
            self.set_hot(False)
        super().leaveEvent(e)

    def _set_level(self, level) -> None:
        self._level = float(level)
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802 - Qt naming
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        paint_hover(p, QRectF(self.rect()), self.color, self._light, "service", self._level)
        x = (self.width() - self.icon_size) // 2
        y = (self.height() - self.icon_size) // 2
        self._icon.paint(p, QRect(x, y, self.icon_size, self.icon_size))
        p.end()


class HoverButton(QToolButton):
    """An icon button that lights up under the pointer (Sky design D21): the blue tile fades in over the
    button's own frame and the icon turns to the tile's ink. Drawn here, so a window's own style sheet
    (the panel's glass) can't take the effect away."""

    def __init__(self) -> None:
        super().__init__()
        self.glyph_name = ""
        self.c: dict[str, str] = {}
        self.ink = ""
        self._level = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.valueChanged.connect(self._set_level)

    def set_glyph(self, name: str, palette: dict[str, str], ink: str) -> None:
        self.glyph_name, self.c, self.ink = name, palette, ink
        self.setIcon(glyph(name, ink))
        self.update()

    def _set_level(self, level) -> None:
        self._level = float(level)
        self.update()

    def _light_up(self, on: bool) -> None:
        self._anim.stop()
        target = 1.0 if on and self.isEnabled() else 0.0
        if not animations_on() or not self.isVisible():
            self._set_level(target)
            return
        self._anim.setDuration(D.TOKENS["motion"]["hover_in_ms" if on else "hover_out_ms"])
        self._anim.setStartValue(self._level)
        self._anim.setEndValue(target)
        self._anim.start()

    def enterEvent(self, e) -> None:  # noqa: N802 - Qt naming
        self._light_up(True)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:  # noqa: N802 - Qt naming
        self._light_up(False)
        super().leaveEvent(e)

    def hideEvent(self, e) -> None:  # noqa: N802 - Qt naming - (no leave event comes when the panel closes)
        self._anim.stop()
        self._set_level(0.0)
        super().hideEvent(e)

    def paintEvent(self, _e) -> None:  # noqa: N802 - Qt naming
        p = QStylePainter(self)
        opt = QStyleOptionToolButton()
        self.initStyleOption(opt)
        opt.text = ""
        opt.icon = QIcon()
        p.drawComplexControl(QStyle.CC_ToolButton, opt)  # the frame and the focus ring from the style sheet
        if not self.glyph_name:
            return
        p.setRenderHint(QPainter.Antialiasing)
        level = self._level if self.isEnabled() else 0.0
        if level > 0:
            hover = D.TOKENS["hover_tile"]
            spec = hover["single"]
            path = QPainterPath()
            half = D.METRIC["hairline"] / 2
            path.addRoundedRect(QRectF(self.rect()).adjusted(half, half, -half, -half), D.RADIUS["card"], D.RADIUS["card"])
            tint = QColor(self.c["lit"])
            for width, alpha in spec["glow"]:
                tint.setAlpha(round(alpha * level))
                p.strokePath(path, QPen(tint, width))
            light = theme_kind(self.c) == "light"
            tint.setAlpha(round(spec["fill_alpha"] * level * (hover["fill_scale_light"] if light else 1)))
            p.fillPath(path, tint)
            edge = QColor(self.c["lit_edge"])
            edge.setAlpha(round(spec["edge_alpha"] * level))
            p.strokePath(path, QPen(edge, D.METRIC["hairline"]))
            if self.isDown():
                p.fillPath(path, QColor(*D.LAYER["black_26"]))
        ink = self.c["disabled"] if not self.isEnabled() else self.c["lit_ink"] if level > 0.5 else self.ink
        size = self.iconSize().width()
        x, y = (self.width() - size) // 2, (self.height() - size) // 2
        glyph(self.glyph_name, ink, size).paint(p, QRect(x, y, size, size))
