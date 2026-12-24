"""The card beside the panel's storage bar: what takes the iCloud storage, and what is free.

It opens while the pointer is on the bar and never takes the focus or a click. Solid, in the
panel's own shade a step nearer to the light, with Windows' rounded corners and shadow: a tooltip there
was too dark to read."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QRect, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter
from PySide6.QtWidgets import QWidget

from ..i18n import t
from . import tokens as D
from .glass import average, kind_of


def paint_parts(p: QPainter, r: QRectF, parts, total: int, c: dict[str, str]) -> None:
    """The bar: its track, then each part in its own colour, rounded, 2 px apart."""
    h = r.height()
    p.setPen(Qt.NoPen)
    track = QColor(c["text"])  # (see-through: it shows on any glass; the solid track vanished in Light)
    track.setAlphaF(D.COMPONENT["line_alpha"])
    p.setBrush(track)
    p.drawRoundedRect(r, h / 2, h / 2)
    x = r.left()
    for _label, n, key in parts:
        if not n or not total:
            continue
        seg = max(h, r.width() * n / total)
        p.setBrush(QColor(c[key]))
        p.drawRoundedRect(QRectF(x, r.top(), max(h, seg - D.SPACE["xxs"]), h), h / 2, h / 2)
        x += seg


class StorageCard(QWidget):
    def __init__(self, owner: QWidget) -> None:
        super().__init__(owner, Qt.ToolTip | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self.c: dict[str, str] = {}
        self.ground = QColor()
        self.used = self.total = 0
        self.parts: list[tuple[str, int, str]] = []
        self._fade = QVariantAnimation(self)
        self._fade.setDuration(D.TOKENS["motion"]["switch_ms"])
        self._fade.setEasingCurve(QEasingCurve.OutCubic)
        self._fade.valueChanged.connect(lambda v: self.setWindowOpacity(float(v)))

    def set(self, used: int, total: int, parts, palette: dict[str, str]) -> None:
        self.used, self.total, self.c = used, total, palette
        self.parts = [part for part in parts if part[1]]
        self.update()

    def _ground(self, bar: QWidget) -> QColor:
        """The panel's glass under the bar, lifted: the card belongs to the panel over any desktop."""
        top, plain = bar.window(), QColor(self.c["surface"])
        glass = getattr(top, "_glass", None)
        if not getattr(top, "glass", False) or glass is None or not glass.ready:
            return plain
        img = glass.image(QRect(top.pos(), top.size()), kind_of(self.c))
        if img is None:
            return plain
        under = average(img)
        lift = D.COMPONENT["card_lift"]["light" if plain.lightness() > 128 else "dark"]
        return QColor(*(round(v + (255 - v) * lift) for v in (under.red(), under.green(), under.blue())))

    def lines(self) -> list[tuple[str, int, str]]:
        """(name, bytes, colour key) as the card lists them; what is free comes last, without a colour."""
        return [*self.parts, (t("Free"), max(0, self.total - self.used), "")]

    def _height(self) -> int:
        return (2 * D.SPACE["l"] + D.SPACE["xxl"] + D.SPACE["s"] + D.SPACE["m"]
                + len(self.lines()) * D.METRIC["list_row"] + D.SPACE["s"])

    def open_at(self, bar: QWidget) -> None:
        """Under the bar, as wide as it; above it where the screen ends."""
        from .flyout import round_corners
        from .glow import animations_on

        self.ground = self._ground(bar)
        self.setFixedSize(bar.width(), self._height())
        at = bar.mapToGlobal(QPoint(0, bar.height() + D.SPACE["xs"]))
        screen = QGuiApplication.screenAt(bar.mapToGlobal(bar.rect().center())) or QGuiApplication.primaryScreen()
        if screen is not None and at.y() + self.height() > screen.availableGeometry().bottom():
            at = bar.mapToGlobal(QPoint(0, -self.height() - D.SPACE["xs"]))
        self.move(at)
        self._fade.stop()
        if animations_on():
            self.setWindowOpacity(0.0)
        self.show()
        round_corners(self)
        if animations_on():
            self._fade.setStartValue(0.0)
            self._fade.setEndValue(1.0)
            self._fade.start()
        else:
            self.setWindowOpacity(1.0)

    def hideEvent(self, e) -> None:  # noqa: N802
        self._fade.stop()
        super().hideEvent(e)

    @staticmethod
    def _font(role: str, px: float, bold: bool = False) -> QFont:
        f = QFont()
        f.setFamilies(D.FONT[role])
        f.setPixelSize(round(px))
        f.setWeight(QFont.DemiBold if bold else QFont.Normal)
        return f

    def paintEvent(self, _e) -> None:  # noqa: N802
        from .flyout import storage_text

        c = self.c
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), self.ground if self.ground.isValid() else QColor(c["surface"]))
        left, width = D.SPACE["l"], self.width() - 2 * D.SPACE["l"]
        y = D.SPACE["l"]
        head = QRectF(left, y, width, D.SPACE["xxl"] - D.SPACE["xs"])
        big = self._font("mono", D.TOKENS["type"]["title"]["size"], True)
        p.setFont(big)
        p.setPen(QColor(c["text"]))
        used = storage_text(self.used)
        p.drawText(head, Qt.AlignLeft | Qt.AlignVCenter, used)
        beside = head.adjusted(p.fontMetrics().horizontalAdvance(used) + D.SPACE["s"], 0, 0, 0)
        p.setPen(QColor(c["muted"]))
        before, _, after = t("of {total} used", total="\0").partition("\0")
        words, number = (self._font(role, D.TOKENS["type"]["label"]["size"]) for role in ("text", "mono"))
        for font, text in ((words, before), (number, storage_text(self.total)), (words, after)):
            p.setFont(font)
            p.drawText(beside, Qt.AlignLeft | Qt.AlignVCenter, text)
            beside.setLeft(beside.left() + p.fontMetrics().horizontalAdvance(text))
        p.setFont(number)
        if self.total:
            p.drawText(head, Qt.AlignRight | Qt.AlignVCenter, f"{round(100 * self.used / self.total)}%")
        y += D.SPACE["xxl"]
        paint_parts(p, QRectF(left, y, width, D.SPACE["s"]), self.parts, self.total, c)
        y += D.SPACE["s"] + D.SPACE["m"]
        row, dot = D.METRIC["list_row"], D.SPACE["s"]
        name = self._font("text", D.TOKENS["type"]["label"]["size"])
        size = self._font("mono", D.TOKENS["type"]["label"]["size"], True)
        for label, n, key in self.lines():
            if not key:  # what is free, under a thin line
                line = QColor(c["text"])
                line.setAlphaF(D.COMPONENT["line_alpha"])
                y += D.SPACE["xs"]
                p.fillRect(QRectF(left, y, width, D.METRIC["hairline"]), line)
                y += D.SPACE["xs"]
            r = QRectF(left, y, width, row)
            p.setPen(Qt.NoPen)
            if key:
                p.setBrush(QColor(c[key]))
                p.drawEllipse(QRectF(left, r.center().y() - dot / 2, dot, dot))
            p.setFont(name)
            p.setPen(QColor(c["text"] if key else c["muted"]))
            p.drawText(r.adjusted(dot + D.SPACE["s"] if key else 0, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, label)
            p.setFont(size)
            p.setPen(QColor(c["text"]))
            p.drawText(r, Qt.AlignRight | Qt.AlignVCenter, storage_text(n))
            y += row
        p.end()
