"""Skyfold's menus (the tray icon's right-click menu and the panel's "More" menu), in the tray panel's
own language.

The same see-through material as the panel (Windows' blur of the desktop under the theme's tint; a solid
rounded card where Windows has transparency switched off), and rows like the panel's: a small rounded
tile tinted in the item's colour with a line icon in it, the label beside it, a soft rounded layer under
the pointer or the keyboard's current item, hairlines between the groups. Photos, Notes and Find My
carry their service colours (a colour is a place the item opens); the commands are neutral. An item that ends something
("Quit") is quiet until it is the current one, then red. The tray menu opens with a header: the app's
tile, "Skyfold" and the sync status in its state's colour, as at the top of the panel.

``Menu`` is still an ordinary QMenu: the items are QActions, so the arrow keys, Enter, Esc, access keys
and what a screen reader hears are Qt's own. Only the painting is Skyfold's (paintEvent); the style
sheet gives Qt the rows' measurements. The header is a QWidgetAction that cannot be chosen: the keys
skip it. A new theme reaches an open menu through apply_palette (dialogs.refresh_palette).
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QAction, QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QMenu, QWidget, QWidgetAction

from . import placement
from .icons import draw_logo, glyph
from .theme import service_color, state_color, theme_kind

GLYPH = "skyfold_glyph"  # the action's icon name, kept on it so a new theme can draw it again
TONE = "skyfold_tone"  # "danger" for an item that ends something (Quit)

PAD = 5  # around the rows, inside the menu's edge
OPTIONAL = "skyfold_optional"  # an item that steps aside when even the compact menu would not fit
ROW, ROW_COMPACT = 34, 28  # a row's height; compact where the whole menu would not fit the screen
TILE, ICON = 24, 16  # the tile (only on the item under the pointer, D24) and the line icon
TILE_X = 11  # the tile from the row's left edge: centred under the header's 30 px app tile
TEXT_X = 49  # labels, and the header's two lines
LOGO = 30
HEADER, HEADER_COMPACT = 50, 42
TRAY_WIDTH = 248  # the tray menu is at least this wide (the header needs the room)
RADIUS = 8  # the solid menu's own corners; on glass Windows rounds them


def menu_style(compact: bool = False) -> str:
    """The rows' measurements for Qt (the menu paints itself: no colours here). A row is 34 px, its
    label starting after the tile; a separator is a hairline with 4 px above and below."""
    pad = (ROW_COMPACT if compact else ROW) - 22
    top, bottom = pad // 2, pad - pad // 2
    return (f"QMenu {{ background: transparent; border: 0px; padding: {PAD}px; }}"
            f"QMenu::item {{ min-height: 22px; padding: {top}px 18px {bottom}px {TEXT_X}px; font-size: 10.5pt; }}"
            f"QMenu::separator {{ height: 1px; margin: {2 if compact else 4}px 0px; }}")


def colours(c: dict[str, str], glass: bool) -> dict[str, QColor]:
    """What the menu is painted with on this palette: on glass the layers of the panel's material, on
    the solid menu the card's own colours."""
    from .backdrop import glass_colours, rgba

    kind = theme_kind(c)
    dark = kind != "light"
    if glass:
        g = glass_colours(c, dark)
        out = {"line": rgba(g["stroke"]), "ground": QColor(0, 0, 0, 1), "edge": QColor(0, 0, 0, 0)}
    else:
        out = {"line": QColor(255, 255, 255, 22) if dark else QColor(0, 0, 0, 18),
               "ground": QColor("#0b0b0c" if kind == "oled" else c["surface"]),
               "edge": QColor(255, 255, 255, 30) if dark else QColor(0, 0, 0, 26)}
    out["hover"] = QColor(255, 255, 255, 24) if dark else QColor(0, 0, 0, 15)
    out["tile"] = QColor(255, 255, 255, 20) if dark else QColor(0, 0, 0, 13)  # a neutral item's tile
    return out


def item_colour(c: dict[str, str], glyph_name: str) -> str | None:
    """The colour an item's tile and icon take, or None for a neutral one: the service colours, as on
    the panel's rows (Photos pink, Drive blue, Notes amber, bookmarks violet), green for Find My (as
    Apple's own): a colour is a place the item opens. Commands ("Sync now", "Pause"…) are neutral, but
    "Resume syncing" is amber (the paused state's colour: the way back stands out while paused)."""
    return service_color(c, glyph_name) or {"pin": c["ok"], "play": c["warn"]}.get(glyph_name)


def _alpha(colour: str | QColor, alpha: float) -> QColor:
    out = QColor(colour)
    out.setAlphaF(alpha)
    return out


def _density(p: QPainter) -> float:
    return max(1.0, p.device().devicePixelRatioF())


class _Header(QWidget):
    """The top of the tray menu: the app's tile, its name and one status line in the state's colour
    (a dot, or the sync arrows while a pass runs). It shows its action's text, so whatever sets the
    status text (Controller._on_state) reaches it."""

    def __init__(self, action: QAction, title: str, palette: dict[str, str]) -> None:
        super().__init__()
        self.action, self.title, self.c = action, title, palette
        self.state = "idle"
        self.compact = False
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)  # (not a control: nothing to press)
        action.changed.connect(self._changed)
        self._changed()

    def _changed(self) -> None:
        self.setAccessibleName(f"{self.title}: {self.action.text()}")
        self.updateGeometry()
        self.update()

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        self.update()

    def set_state(self, state: str) -> None:
        self.state = state
        self.update()

    def _fonts(self) -> tuple[QFont, QFont]:
        title = QFont(self.font())
        title.setFamilies(["Segoe UI Variable Display", "Segoe UI"])
        title.setPointSizeF(11)
        title.setWeight(QFont.DemiBold)
        status = QFont(self.font())
        status.setPointSizeF(9)
        return title, status

    def sizeHint(self) -> QSize:  # noqa: N802
        title, status = self._fonts()
        text = max(QFontMetrics(title).horizontalAdvance(self.title),
                   18 + QFontMetrics(status).horizontalAdvance(self.action.text()))
        # (a long status never makes the menu wider than a tray menu should be: it ends in "…")
        return QSize(max(TRAY_WIDTH - 2 * PAD, min(TEXT_X + text + 14, 300)),
                     HEADER_COMPACT if self.compact else HEADER)

    minimumSizeHint = sizeHint  # noqa: N815

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        logo = 26 if self.compact else LOGO
        p.save()
        p.translate(TILE_X - (logo - TILE) / 2, (self.height() - logo) / 2 - 1)
        draw_logo(p, logo)
        p.restore()
        title, status = self._fonts()
        tm, sm = QFontMetrics(title), QFontMetrics(status)
        block = tm.height() + sm.height()
        y = (self.height() - block) // 2 - 1
        p.setFont(title)
        p.setPen(QColor(self.c["text"]))
        p.drawText(QRect(TEXT_X, y, self.width() - TEXT_X - 8, tm.height()), Qt.AlignLeft | Qt.AlignVCenter,
                   self.title)
        colour = state_color(self.c, self.state)
        line = QRect(TEXT_X, y + tm.height(), self.width() - TEXT_X - 8, sm.height())
        mark = QRectF(TEXT_X, line.center().y() - 6 + 1, 13, 13)
        if self.state == "syncing":  # the two arrows, as beside "Syncing…" on the panel
            p.drawPixmap(mark.toRect(), glyph("sync", colour, 13).pixmap(QSize(13, 13), _density(p)))
        else:  # a 7 px dot in a soft halo of its colour, the panel's own status dot
            p.setPen(Qt.NoPen)
            p.setBrush(_alpha(colour, 0.22))
            p.drawEllipse(mark.adjusted(1.5, 1.5, -1.5, -1.5))
            p.setBrush(QColor(colour))
            p.drawEllipse(mark.adjusted(3, 3, -3, -3))
        p.setFont(status)
        p.setPen(QColor(colour))
        text = line.adjusted(18, 0, 0, 0)
        p.drawText(text, Qt.AlignLeft | Qt.AlignVCenter, sm.elidedText(self.action.text(), Qt.ElideRight, text.width()))


class Menu(QMenu):
    """A QMenu in the design. add() puts an item with a tinted tile and a line icon; header() the tray
    menu's top. tray=True: the menu of the tray icon, which opens where everything from the tray icon
    opens (placement.place: centred on the click, above it, 10 px inside the work area)."""

    def __init__(self, palette: dict[str, str], parent: QWidget | None = None, tray: bool = False) -> None:
        super().__init__(parent)
        # no square native frame or shadow: the rounded edge shows (as make_popup_round does)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.c = palette
        self.glass = False  # decided each time it opens (Windows' transparency switch may change)
        from .glass import Glass

        self._glass = Glass()
        self.tray = tray
        self.compact = False
        self.click = placement.cursor  # where the tray icon was clicked: the pointer, at that moment
        self.placed_at: QPoint | None = None  # the click the tray menu last opened at
        self._header: _Header | None = None
        if tray:
            self.setMinimumWidth(TRAY_WIDTH)
            self.aboutToShow.connect(self._fit_screen)  # (before Qt measures the menu)
        self.setStyleSheet(menu_style())

    # items ------------------------------------------------------------------------------------
    def add(self, glyph_name: str | None, text: str, slot=None, tone: str = "") -> QAction:
        """tone: "danger" for an item that ends something (red once it is the current item)."""
        action = QAction(text, self)
        if slot is not None:
            action.triggered.connect(lambda _checked=False: slot())
        action.setProperty(TONE, tone)
        self.addAction(action)
        self.set_glyph(action, glyph_name)
        return action

    def set_glyph(self, action: QAction, glyph_name: str | None) -> None:
        action.setProperty(GLYPH, glyph_name or "")
        self.update()

    def header(self, title: str, status: str) -> QAction:
        """The tray menu's top: the app's tile, title and a status line. Returns the action whose text
        is the status (setText() changes the line); it cannot be chosen, by mouse or by keys."""
        action = QWidgetAction(self)
        action.setText(status)
        self._header = _Header(action, title, self.c)
        self._header.compact = self.compact
        action.setDefaultWidget(self._header)
        action.setEnabled(False)
        self.addAction(action)
        return action

    def set_state(self, state: str) -> None:
        """The sync state the header's status line is coloured for (idle, syncing, paused, error, …)."""
        if self._header is not None:
            self._header.set_state(state)

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        if self._header is not None:
            self._header.apply_palette(palette)
        self.update()

    # opening ----------------------------------------------------------------------------------
    def _fit_screen(self) -> None:
        """Smaller rows where the whole menu would not fit the screen it opens on (a small display at
        a large scale): every item stays in sight, none behind a scroll arrow."""
        room = placement.screen_at(self.click()).availableGeometry().height()
        spare = [a for a in self.actions() if a.property(OPTIONAL)]
        for a in spare:
            a.setVisible(True)
        self._set_compact(False)
        if self.sizeHint().height() > room - 2 * placement.GAP:
            self._set_compact(True)
        # still too tall (1366x768 at 200 %: Quit ran under the taskbar): the items marked optional
        # (the full check, the log) step aside; they are in Settings and the panel too (design review,
        # finding 27)
        if self.sizeHint().height() > room - 2 * placement.GAP:
            for a in spare:
                a.setVisible(False)

    def _set_compact(self, compact: bool) -> None:
        if compact == self.compact:
            return
        self.compact = compact
        if self._header is not None:
            self._header.compact = compact
            self._header.updateGeometry()
        self.setStyleSheet(menu_style(compact))

    def place_at_click(self) -> None:
        """The tray menu's place, by the same rule as the panel's and from the same point. Called once
        the menu has its real size (Qt put it at the pointer's corner first)."""
        self.placed_at = self.click()
        self.move(placement.place_at_click(self.size(), self.placed_at))

    def showEvent(self, e) -> None:  # noqa: N802
        from .backdrop import glass_supported
        from .flyout import round_corners
        from .glass import supported

        self.glass = glass_supported() and supported()
        if self.tray:
            self.place_at_click()
        super().showEvent(e)
        if self.glass:  # the same drawn glass as the tray panel and the notifications
            self.glass = self._glass.take(QRect(self.pos(), self.size()))
            round_corners(self)  # (no snapshot: the solid menu, drawn below)

    def hideEvent(self, e) -> None:  # noqa: N802
        self._glass.forget()  # (nothing of the screen is kept while the menu is closed)
        super().hideEvent(e)

    # painting ---------------------------------------------------------------------------------
    def paintEvent(self, _e) -> None:  # noqa: N802
        col = colours(self.c, self.glass)
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        if self.glass:
            # The drawn glass fills the menu; Windows draws the rounded edge and the shadow.
            if not self._glass.paint(p, self, self.c):
                p.fillRect(self.rect(), QColor(self.c["surface"]))
        else:
            card = QPainterPath()
            card.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)
            p.fillPath(card, col["ground"])
            p.setPen(QPen(col["edge"], 1))
            p.drawPath(card)
        active = self.activeAction()
        for action in self.actions():
            r = self.actionGeometry(action)
            if not action.isVisible() or r.isEmpty() or isinstance(action, QWidgetAction):
                continue
            if action.isSeparator():
                p.fillRect(QRect(r.left() + 8, r.center().y(), r.width() - 16, 1), col["line"])
            else:
                self._paint_item(p, action, r, col, action is active and action.isEnabled())

    def item_look(self, action: QAction, current: bool = False) -> dict[str, QColor | None]:
        """The colours of one item: its label, its icon, its tile and the layer under it."""
        c = self.c
        light = theme_kind(c) == "light"
        name = action.property(GLYPH) or ""
        if not action.isEnabled():
            quiet = QColor(c.get("disabled", c["muted"]))
            return {"text": quiet, "icon": quiet, "tile": _alpha(c["text"], 0.04), "under": None}
        if action.property(TONE) == "danger":
            if current:  # quiet until it is the item about to be chosen
                return {"text": QColor(c["err"]), "icon": QColor(c["err"]),
                        "tile": _alpha(c["err"], 0.18 if light else 0.22), "under": _alpha(c["err"], 0.10 if light else 0.14)}
            return {"text": QColor(c["text"]), "icon": QColor(c["muted"]), "tile": None, "under": None}
        own = item_colour(c, name)
        if own:  # (the tint deepens under the pointer, as the panel's tiles glow)
            tile = _alpha(own, (0.13 if light else 0.17) + (0.07 if current else 0))
            return {"text": QColor(c["text"]), "icon": QColor(own), "tile": tile, "under": None}
        return {"text": QColor(c["text"]), "icon": QColor(c["muted"]), "tile": None, "under": None}

    def _paint_item(self, p: QPainter, action: QAction, r: QRect, col: dict[str, QColor], current: bool) -> None:
        look = self.item_look(action, current)
        if current:
            p.setPen(Qt.NoPen)
            p.setBrush(look["under"] or col["hover"])
            p.drawRoundedRect(QRectF(r), 6, 6)
        tile = QRectF(r.left() + TILE_X, r.top() + (r.height() - TILE) / 2, TILE, TILE)
        if current and look["tile"] is not None:  # at rest the glyph stands bare (D24)
            p.setPen(Qt.NoPen)
            p.setBrush(look["tile"])
            p.drawRoundedRect(tile, 7, 7)
        name = action.property(GLYPH) or ""
        if name:
            at = QRect(int(tile.left() + (TILE - ICON) / 2), int(tile.top() + (TILE - ICON) / 2), ICON, ICON)
            # (the picture made for this screen's own pixel density: sharp at 125 % and 150 % too)
            p.drawPixmap(at, glyph(name, look["icon"].name(), ICON).pixmap(QSize(ICON, ICON), _density(p)))
        font = QFont(self.font())
        font.setPointSizeF(10.5)  # (the size the style sheet measured the row with)
        p.setFont(font)
        p.setPen(look["text"])
        # at the right: a check on the chosen item, an arrow for a submenu, or the item's shortcut
        right = 8
        side = 14
        at_y = r.top() + (r.height() - side) // 2
        if action.menu() is not None:
            p.drawPixmap(QRect(r.right() - 8 - side, at_y, side, side),
                         glyph("chevron", self.c["muted"], side).pixmap(QSize(side, side), _density(p)))
            right = 8 + side + 6
        elif action.isCheckable() and action.isChecked():
            p.drawPixmap(QRect(r.right() - 8 - side, at_y, side, side),
                         glyph("check", look["icon"].name() if name else self.c["accent_fg"], side)
                         .pixmap(QSize(side, side), _density(p)))
            right = 8 + side + 6
        elif not action.shortcut().isEmpty():
            keys = action.shortcut().toString(QKeySequence.NativeText)
            p.setPen(QColor(self.c["muted"]))
            p.drawText(QRect(r.left(), r.top(), r.width() - 10, r.height()), Qt.AlignRight | Qt.AlignVCenter, keys)
            right = 10 + p.fontMetrics().horizontalAdvance(keys) + 10
            p.setPen(look["text"])
        text = QRect(r.left() + TEXT_X, r.top(), r.width() - TEXT_X - right, r.height())
        label = action.text().replace("&&", "\0").replace("&", "").replace("\0", "&")  # (no access-key mark)
        p.drawText(text, Qt.AlignLeft | Qt.AlignVCenter, p.fontMetrics().elidedText(label, Qt.ElideRight, text.width()))
