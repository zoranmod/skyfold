"""Parts of the 1.1 Settings window (and the other windows in its style): the account at the top of
the sidebar, the sidebar's marker for the page you are on, icons that follow the theme, labels that
shorten long folder paths in the middle, and setting cards you can click."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPalette
from PySide6.QtWidgets import QLabel, QSizePolicy, QStyle, QStyledItemDelegate, QWidget

from . import tokens as D
from .glow import paint_hover
from .panel_parts import SoftCard


class IconLabel(QWidget):
    """A line icon of the 1.1 set in a colour of the palette (default: the quiet text colour). It is
    drawn again when the theme changes."""

    def __init__(self, name: str, palette: dict[str, str], size: int = D.SIZE["icon_grid"], role: str = "muted",
                 color: str | None = None) -> None:
        super().__init__()
        self.name, self.role, self.fixed = name, role, color
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.apply_palette(palette)

    def apply_palette(self, palette: dict[str, str]) -> None:
        from .icons import glyph

        colour = self.fixed or palette.get(self.role, palette["muted"])
        self._icon = glyph(self.name, colour, self.width())
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        if not self.isEnabled():
            p.setOpacity(0.45)
        self._icon.paint(p, self.rect())


class Avatar(QWidget):
    """A round picture with the first letter of the Apple ID, as at the top of Windows' Settings."""

    def __init__(self, who: str, size: int = D.METRIC["large_control"], picture: str | None = None) -> None:
        super().__init__()
        self.setFixedSize(size, size)
        self.letter = (who.strip()[:1] or "?").upper()
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        from PySide6.QtGui import QImage

        self.picture = QImage(picture) if picture else QImage()  # the photo on the user's own card

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if not self.picture.isNull():
            from PySide6.QtGui import QPainterPath

            clip = QPainterPath()
            clip.addEllipse(r)
            p.setClipPath(clip)
            p.drawImage(r, self.picture)
            return
        from . import icons

        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor(D.INK['avatar_mono'] if icons.LOGO_MONO else D.INK['avatar_start']))  # (greys in Stealth)
        g.setColorAt(1, QColor(D.INK['storage_drive'] if icons.LOGO_MONO else D.INK['avatar_end']))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(r)
        f = QFont(self.font())
        f.setFamilies(D.FONT["display"])
        f.setPixelSize(int(self.height() * 0.4))
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(D.INK['avatar_ink']))
        p.drawText(r, Qt.AlignCenter, self.letter)


class NavDelegate(QStyledItemDelegate):
    """The sidebar of a window: 36 px rows, and a short accent bar beside the page you are on."""

    HEIGHT = D.METRIC['tab']

    def __init__(self, owner) -> None:
        super().__init__(owner)
        self.owner = owner  # has .c, the palette (it changes with the theme)

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        s = super().sizeHint(option, index)
        return QSize(s.width(), self.HEIGHT + 2)  # (+ the 1 px margins around each row)

    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        if option.state & QStyle.State_Selected:
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            r = option.rect
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(self.owner.c["accent"]))
            painter.drawRoundedRect(QRectF(r.left() + 0.5, r.top() + 11, 3, r.height() - 22), D.METRIC['outline'], D.METRIC['outline'])
            painter.restore()


class ElidedLabel(QLabel):
    """One line that shortens itself in the middle when there is no room (a long folder path keeps its
    start and its last folder); the whole text is in the tooltip."""

    def __init__(self, text: str = "", mode=Qt.ElideMiddle) -> None:
        super().__init__()
        self.setTextFormat(Qt.PlainText)
        self.mode = mode
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(text)
        self._update_tip()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._update_tip()

    def _update_tip(self) -> None:
        from .safe_text import plain_tip

        text = self.text()
        clipped = self.fontMetrics().horizontalAdvance(text) > self.contentsRect().width()
        self.setToolTip(plain_tip(text) if clipped else "")

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(D.METRIC['large_media'], super().minimumSizeHint().height())

    def sizeHint(self) -> QSize:  # noqa: N802
        s = super().sizeHint()
        return QSize(min(s.width(), 360), s.height())

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setFont(self.font())
        group = QPalette.Active if self.isEnabled() else QPalette.Disabled
        p.setPen(self.palette().color(group, QPalette.WindowText))
        r = self.contentsRect()
        p.drawText(r, Qt.AlignLeft | Qt.AlignVCenter, self.fontMetrics().elidedText(self.text(), self.mode, r.width()))


# --- cards a screen reader can press ----------------------------------------------------------------------
def pressable(cls: type) -> type:
    """Class decorator for a QWidget with a `clicked` signal that acts like a button. It gives each one
    an accessible name from its visible text when none is set (Enter/Space already click it), and
    keeps that name in step with the text: a card whose labels change later is not read out with
    its old words. No accessibility interface of our own: Qt owns and deletes those, and one written
    in Python could crash Skyfold."""
    handle = cls.event
    # shown; a label got another text or was added (its new size is a layout request to the card);
    # and when the keyboard arrives, which is when a screen reader reads the name
    renamed_by = (QEvent.Show, QEvent.LayoutRequest, QEvent.FocusIn)

    def event(self, e, _handle=handle) -> bool:
        done = _handle(self, e)
        if e.type() in renamed_by:
            given = self.accessibleName()
            if not given or given == getattr(self, "_name_from_labels", None):  # (a name set by hand stays)
                name = ", ".join(x.text() for x in self.findChildren(QLabel) if x.text() and not x.isHidden())
                if name != given:
                    self._name_from_labels = name
                    self.setAccessibleName(name)
        return done

    cls.event = event
    return cls


@pressable
class ClickCard(SoftCard):
    """A setting card that does something when clicked (or with Enter/Space): opens a page, a file or
    a question. Lights up under the pointer like Windows' own."""

    clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("SetCard")
        self.setProperty("click", True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_Hover)

    def _hot(self, on: bool) -> None:
        self.setProperty("hot", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def enterEvent(self, e) -> None:  # noqa: N802
        self._hot(True)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:  # noqa: N802
        self._hot(False)
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()) and self.isEnabled():
            self.clicked.emit()
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit()
            return
        super().keyPressEvent(e)

    def paintEvent(self, e) -> None:  # noqa: N802
        super().paintEvent(e)
        if self.hasFocus():  # the keyboard focus ring, as on Windows' own cards
            from PySide6.QtGui import QPen

            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(self.palette().color(QPalette.Highlight), D.STROKE["focus"]))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), D.SIZE['caption_button_tile_radius'], D.SIZE['caption_button_tile_radius'])


__all__ = ["Avatar", "ClickCard", "ElidedLabel", "IconLabel", "NavDelegate", "pressable"]


class SettingsTabs(QWidget):
    """The left column of the family's Settings (Skyshot's, D7): the app's logo, its name and
    "Settings", then the tabs (148 x 36, an icon and a word; the chosen one tinted with a short accent mark), and the version at the bottom. A darker strip under all of it."""

    currentChanged = Signal(int)

    def __init__(self, app_name: str, subtitle: str, version: str, palette: dict[str, str]) -> None:
        super().__init__()
        from .tokens import TOKENS

        size = TOKENS["size"]["settings"]
        self.side = size["sidebar_width"]  # 172
        self.tab_w, self.tab_h = size["tab"]  # 148 x 36
        self.tab_gap = size["tab_gap"]  # 4
        self.logo = size["logo"]  # 30
        self.top = 64  # where the first tab is (Skyshot's TOP)
        self.app_name, self.subtitle, self.version = app_name, subtitle, version
        self.c = palette
        self.tabs: list[tuple[str, str]] = []  # (name, glyph)
        self.current = 0
        self.hover = -1
        self._keyboard = False  # the focus came with Tab: only then the ring shows (not after a click)
        # The two arrows are half-turn symmetric. Turn once when entering Sync,
        # never loop here (a running sync is indicated by the tray panel).
        self._turn = QVariantAnimation(self)
        self._turn.setDuration(TOKENS["motion"]["tab_change_ms"])
        self._turn.setEasingCurve(QEasingCurve.InOutSine)
        self._turn.setStartValue(0.0)
        self._turn.setEndValue(-180.0)
        self._turn.valueChanged.connect(self.update)
        # The chosen tab's tile moves to the next one on the clock of the page and the window's height.
        self._move = QVariantAnimation(self)
        self._move.setDuration(TOKENS["motion"]["tab_change_ms"])
        self._move.setEasingCurve(QEasingCurve.OutCubic)
        self._move.valueChanged.connect(self.update)
        self.setFixedWidth(self.side)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAttribute(Qt.WA_Hover)
        self.setAccessibleName(subtitle)

    def _announce(self) -> None:
        """Screen readers hear the chosen tab: the tabs are painted, not widgets of their own, so their
        name says which one is chosen and where it is (no accessibility interface of our own: one
        written in Python could crash Skyfold, see pressable)."""
        if not self.tabs:
            return
        from ..i18n import t

        name = self.tabs[self.current][0]
        self.setAccessibleName(t("{subtitle}: {tab} tab", subtitle=self.subtitle, tab=name))
        self.setAccessibleDescription(t("{n} of {count}. The arrow keys change the tab.",
                                        n=self.current + 1, count=len(self.tabs)))
        try:
            from PySide6.QtGui import QAccessible, QAccessibleEvent

            QAccessible.updateAccessibility(QAccessibleEvent(self, QAccessible.Event.NameChanged))
        except Exception:  # noqa: BLE001 - no accessibility bridge
            pass

    def add(self, name: str, glyph_name: str) -> int:
        self.tabs.append((name, glyph_name))
        self._announce()
        self.update()
        return len(self.tabs) - 1

    def count(self) -> int:
        return len(self.tabs)

    def set_current(self, index: int) -> None:
        from .glow import animations_on

        index = max(0, min(index, len(self.tabs) - 1))
        if index != self.current:
            start = self._tile_at()
            self.current = index
            self._turn.stop()
            self._move.stop()
            if self.isVisible() and animations_on():
                self._move.setStartValue(start)
                self._move.setEndValue(float(index))
                self._move.start()
            if self.tabs[index][1] == "sync" and self.isVisible() and animations_on():
                self._turn.start()
            self._announce()
            self.update()
            self.currentChanged.emit(index)

    def _tile_at(self) -> float:
        """Where the chosen tab's tile is, in tabs from the top (between two while it moves)."""
        moving = self._move.state() == QVariantAnimation.Running
        return float(self._move.currentValue()) if moving else float(self.current)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._turn.stop()
        self._move.stop()
        super().hideEvent(event)

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        self.update()

    def tab_rect(self, i: int) -> QRectF:
        x = (self.side - self.tab_w) / 2
        # On exceptionally short work areas use the space between tabs before clipping About.
        gap = self.tab_gap
        if self.isVisible() and len(self.tabs) > 1:
            spare = self.height() - self.top - len(self.tabs) * self.tab_h
            gap = max(0, min(gap, spare // (len(self.tabs) - 1)))
        return QRectF(x, self.top + i * (self.tab_h + gap), self.tab_w, self.tab_h)

    def needed_height(self) -> int:
        """The column's height: down to the last tab, then the version under it."""
        if not self.tabs:
            return 120
        return self.top + len(self.tabs) * (self.tab_h + self.tab_gap) - self.tab_gap + 56

    def version_shown(self) -> bool:
        """The version is drawn only where it fits under the last tab."""
        return self.height() >= self.needed_height()

    def _at(self, pos) -> int:
        return next((i for i in range(len(self.tabs)) if self.tab_rect(i).contains(pos)), -1)

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        hover = self._at(e.position())
        if hover != self.hover:
            self.hover = hover
            self.setCursor(Qt.PointingHandCursor if hover >= 0 else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, e) -> None:  # noqa: N802
        self.hover = -1
        self.update()
        super().leaveEvent(e)

    def focusInEvent(self, e) -> None:  # noqa: N802
        self._keyboard = e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        self.update()
        super().focusInEvent(e)

    def focusOutEvent(self, e) -> None:  # noqa: N802
        self._keyboard = False
        self.update()
        super().focusOutEvent(e)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        self._keyboard = False
        i = self._at(e.position())
        if i >= 0 and e.button() == Qt.LeftButton:
            self.set_current(i)
        else:
            e.ignore()  # (the logo and "Skyfold / Settings" move the window, as the rest of its top does)

    def keyPressEvent(self, e) -> None:  # noqa: N802
        self._keyboard = True
        if e.key() in (Qt.Key_Down, Qt.Key_Right):
            self.set_current(self.current + 1)
        elif e.key() in (Qt.Key_Up, Qt.Key_Left):
            self.set_current(self.current - 1)
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _e) -> None:  # noqa: N802
        from .icons import draw_logo, glyph
        from .theme import paint_selection_marker, selection_tint, service_color
        from .tokens import TOKENS

        c = self.c
        light = QColor(c["bg"]).lightness() >= 128
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        # the darker strip (Skyshot: black at 30/255 under the column) and a hairline at its right edge
        p.fillRect(self.rect(), QColor(*D.LAYER['black'][:3], 5 if light else 30))
        p.fillRect(QRectF(self.width() - 1, 0, 1, self.height()), QColor(*D.LAYER['black_20']) if light else QColor(*D.LAYER['white_20']))
        p.save()
        p.translate(18, 16)
        draw_logo(p, self.logo)
        p.restore()
        name = QFont()
        name.setFamilies(D.FONT["display"])
        name.setPixelSize(round(TOKENS["type"]["subtitle"]["size"]))
        name.setWeight(QFont.DemiBold)
        small = QFont()
        small.setFamilies(D.FONT["text"])
        small.setPixelSize(TOKENS["type"]["caption"]["size"])
        body = QFont(small)
        body.setPixelSize(TOKENS["type"]["body"]["size"])
        p.setFont(name)
        p.setPen(QColor(c["text"]))
        p.drawText(QRectF(56, 12, self.side - 60, 22), Qt.AlignLeft | Qt.AlignVCenter, self.app_name)
        p.setFont(small)
        p.setPen(QColor(c["muted"]))
        p.drawText(QRectF(56, 33, self.side - 60, 18), Qt.AlignLeft | Qt.AlignVCenter, self.subtitle)
        radius = TOKENS["radius"]["card"]
        if self.tabs:
            tile = self.tab_rect(0)
            tile.translate(0, self._tile_at() * (self.tab_rect(1).y() - tile.y() if len(self.tabs) > 1 else 0))
            p.setPen(Qt.NoPen)
            p.setBrush(selection_tint(c))
            p.drawRoundedRect(tile, radius, radius)
            paint_selection_marker(p, tile, QColor(c["accent_fg"]))
        for i, (label, glyph_name) in enumerate(self.tabs):
            r = self.tab_rect(i)
            chosen = i == self.current
            if chosen:
                pass  # (its tile is under all the tabs, moving)
            elif i == self.hover:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(*D.LAYER['black_14']) if light else QColor(*D.LAYER['white_22']))
                p.drawRoundedRect(r, radius, radius)
            ink = QColor(c["text"])
            rest = service_color(c, glyph_name) or c["muted"]
            size = D.METRIC["tab_glyph"]
            x = int(r.left() + D.SPACE["m"])
            y = int(r.center().y() - size / 2)
            if i == self.hover and not chosen:
                pad = (D.SIZE["icon_button"] - size) / 2
                slot = QRectF(x, y, size, size).adjusted(-pad, -pad, pad, pad)
                paint_hover(p, slot, QColor(rest), light, "settings")
            icon = glyph(glyph_name, (c["accent_fg"] if chosen else rest), size)
            if chosen and self._turn.state() == QVariantAnimation.Running:
                p.save()
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.translate(x + size / 2, y + size / 2)
                p.rotate(self._turn.currentValue())
                p.translate(-size / 2, -size / 2)
                icon.paint(p, 0, 0, size, size)
                p.restore()
            else:
                icon.paint(p, x, y, size, size)
            p.setFont(body)
            p.setPen(ink)
            p.drawText(r.adjusted(40, 0, -6, 0), Qt.AlignLeft | Qt.AlignVCenter, label)
        if self.hasFocus() and self._keyboard:  # the keyboard is on the tabs: a ring around the chosen one
            from PySide6.QtGui import QPen

            p.setPen(QPen(QColor(c["focus_ring"]), D.STROKE["focus"]))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(self.tab_rect(self.current).adjusted(-2, -2, 2, 2), radius + 2, radius + 2)
        # the version only where it fits under the last tab (a short window drew it over the tab;
        # About says it too; design review, finding 15)
        if self.version_shown():
            mono = QFont()
            mono.setFamilies(D.FONT["mono"])
            mono.setPixelSize(round(TOKENS["type"]["mono"]["size"]))
            p.setFont(mono)
            p.setPen(QColor(c.get("muted2", c["muted"])))
            p.drawText(QRectF(22, self.height() - 40, self.side - 30, 20), Qt.AlignLeft | Qt.AlignVCenter,
                       self.version)
