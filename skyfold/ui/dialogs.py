"""Sign-in, settings and deletion-confirmation dialogs."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
import logging
import time
from typing import Any

from PySide6.QtCore import (QEasingCurve, QObject, QPoint, QPointF, QRect, QRectF, QRunnable, QSize, Qt,
                            QThreadPool, QTimer, QVariantAnimation, Signal, Slot)
from PySide6.QtGui import (QColor, QFont,
                           QPainter, QPalette, QPen, QPixmap)
from PySide6.QtWidgets import (
    QApplication,
    QListView,
    QListWidgetItem,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTextBrowser,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QHeaderView,
    QVBoxLayout,
    QWidget,
)

from . import tokens as D
from .. import auth, store
from ..config import (APP_IN_CLOUD, APP_NAME, FOLDER_STRUCTURES, PRIVATE_DIR, VERSION, Settings,
                      bookmarks_folder_error, check_photos_dir, default_photos_dir, folders_overlap, starts_with_windows)
from ..i18n import LANGUAGES, t
from ..safelog import brief, describe
from .icons import app_icon, draw_logo, glyph
from .panel_parts import SoftCard
from .safe_text import plain_tip
from . import tokens, typography
from .tokens import TOKENS
from .window_chrome import TITLE_HEIGHT, OwnTitleBar

ROW_HEIGHT = TOKENS["size"]["settings"]["row_height"]  # 42: a row of a Settings card
CARD_GAP = TOKENS["size"]["settings"]["card_gap"]  # 12: between the cards (and a row's parts)

log = logging.getLogger(__name__)


# async helper ------------------------------------------------------------------
class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


_EPOCH = [0]  # raised on Quit: tasks made before that never start


def stop_tasks() -> None:
    """Quit: background tasks still waiting for a free thread are dropped when their turn comes."""
    _EPOCH[0] += 1


class _Task(QRunnable):
    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self.fn = fn
        self.signals = _Signals()
        self.epoch = _EPOCH[0]

    def run(self) -> None:
        if self.epoch != _EPOCH[0]:
            self.fn = None
            return  # the app is quitting
        try:
            result = self.fn()
        except Exception as exc:  # noqa: BLE001
            log.warning("Background request failed: %s", describe(exc))
            self.signals.failed.emit(brief(exc))
        else:
            self.signals.done.emit(result)
        finally:
            self.fn = None  # release captured passwords/codes as soon as the request ends


class _Relay(QObject):
    """Created on the UI thread; its slots therefore always run on the UI thread.

    Connecting a pool-thread signal straight to a plain function would run that function
    in the pool thread, and touching widgets from there freezes the app.
    """

    def __init__(self, on_done: Callable[[Any], None], on_fail: Callable[[str], None]) -> None:
        super().__init__()
        self._on_done = on_done
        self._on_fail = on_fail

    @Slot(object)
    def done(self, result: Any) -> None:
        try:
            self._on_done(result)
        except Exception as exc:  # a UI callback must release the busy state too
            log.error("Background result callback failed: %s", describe(exc))
            self.failed(brief(exc))

    @Slot(str)
    def failed(self, msg: str) -> None:
        try:
            self._on_fail(msg)
        except Exception as exc:
            log.error("Background failure callback failed: %s", describe(exc))


def run_async(fn: Callable[[], Any], on_done: Callable[[Any], None], on_fail: Callable[[str], None]) -> _Task:
    task = _Task(fn)
    task.setAutoDelete(False)  # we keep a reference; Qt must not delete it under us
    task.relay = _Relay(on_done, on_fail)
    task.signals.done.connect(task.relay.done, Qt.QueuedConnection)
    task.signals.failed.connect(task.relay.failed, Qt.QueuedConnection)
    try:
        QThreadPool.globalInstance().start(task)
    except Exception as exc:
        task.fn = None
        log.error("Background request could not start: %s", describe(exc))
        task.relay.failed(brief(exc))
    return task


def _open_folder(path) -> None:
    """A folder in File Explorer (never a file in it)."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    folder = Path(path)
    if folder.is_dir():
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


def _open_url(url: str) -> None:
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    QDesktopServices.openUrl(QUrl(url))


class _ReleaseNotes(QTextBrowser):
    """The "What's new" text: links open in the browser when clicked, but nothing is loaded by
    itself (no picture from the internet or from a network share)."""

    def loadResource(self, kind, url):  # noqa: N802
        # An empty answer is not enough: Qt then loads the file itself (a picture on a network share
        # makes Windows connect to that computer). Every picture is a blank pixel, nothing else loads.
        from PySide6.QtGui import QImage, QTextDocument

        if kind == QTextDocument.ImageResource:
            blank = QImage(1, 1, QImage.Format_ARGB32)
            blank.fill(0)
            return blank
        return b""

    def style_notes(self, palette: dict[str, str]) -> None:
        """Readable as in the 1.1 design: body text 14 px with air between the lines, headings 600
        in the display face (an all-capitals heading is set in sentence case), links in the
        accent; on the card under it (no frame or background of its own)."""
        from PySide6.QtGui import QTextBlockFormat, QTextCharFormat, QTextCursor

        self.setFrameShape(QFrame.NoFrame)
        self.setStyleSheet("QTextBrowser { background: transparent; border: none; }")
        self.viewport().setAutoFillBackground(False)
        doc = self.document()
        doc.setDocumentMargin(0)
        cur = QTextCursor(doc)
        cur.beginEditBlock()
        block = doc.begin()
        first = True
        while block.isValid():
            level = block.blockFormat().headingLevel()
            text = block.text()
            if level and len(text) > 3 and text.isupper():  # sentence case, as the design's headings
                c2 = QTextCursor(block)
                c2.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
                c2.insertText(text[0] + text[1:].lower(), c2.charFormat())
            bf = QTextBlockFormat()
            bf.setLineHeight(130 if level else 145, 1)  # (1: proportional height)
            if level:
                bf.setTopMargin(0 if first else 14)
                bf.setBottomMargin(D.SPACE['xs'])
            else:
                bf.setBottomMargin(D.SPACE['xs'])
            c1 = QTextCursor(block)
            c1.mergeBlockFormat(bf)
            c1.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
            cf = QTextCharFormat()
            if level:
                cf.setFontFamilies(D.FONT["display"])
                cf.setFontPointSize({1: 15, 2: 12}.get(level, 11.25))  # 20 / 16 / 15 px
                cf.setFontWeight(QFont.DemiBold)
                cf.setProperty(QTextCharFormat.FontSizeAdjustment, 0)
            else:
                cf.setFontPointSize(D.PT['body'])  # 14 px
            c1.mergeCharFormat(cf)
            first = False
            block = block.next()
        typography.semibold(doc)
        # links in the accent (their own colour, whatever the theme)
        block = doc.begin()
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid() and frag.charFormat().isAnchor():
                    c3 = QTextCursor(doc)
                    c3.setPosition(frag.position())
                    c3.setPosition(frag.position() + frag.length(), QTextCursor.KeepAnchor)
                    lf = QTextCharFormat()
                    lf.setForeground(QColor(palette["accent_fg"]))
                    c3.mergeCharFormat(lf)
                it += 1
            block = block.next()
        cur.endEditBlock()


def _show_log() -> None:
    import os
    import subprocess

    from ..config import LOG_FILE

    if LOG_FILE.exists():
        subprocess.Popen([os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "explorer.exe"), "/select,", str(LOG_FILE)])
    else:
        _open_url(LOG_FILE.parent.as_uri())


def _fit_screen(w: int, h: int) -> tuple[int, int]:
    """A window size that fits the screen (e.g. a 1366x768 laptop at 125 %)."""
    from PySide6.QtGui import QGuiApplication

    screen = QGuiApplication.primaryScreen()
    if screen is None:
        return w, h
    avail = screen.availableGeometry()
    return min(w, int(avail.width() * 0.92)), min(h, int(avail.height() * 0.88))


def _logo(size: int) -> QLabel:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    draw_logo(p, size * 2)
    p.end()
    pm.setDevicePixelRatio(2)
    lbl = QLabel()
    lbl.setPixmap(pm)
    lbl.setAlignment(Qt.AlignCenter)
    return lbl


def _palette_of(widget) -> dict[str, str]:
    """The palette a window was given (its own or a parent's), else the one the app shows now."""
    w = widget
    while w is not None:
        c = getattr(w, "c", None)
        if isinstance(c, dict) and "bg" in c and "accent" in c:
            return c
        w = w.parentWidget() if isinstance(w, QWidget) else None
    return _current_palette()


def _label(text: str, name: str | None = None, wrap: bool = False) -> QLabel:
    lbl = QLabel()
    lbl.setTextFormat(Qt.PlainText)  # (names from iCloud are never read as HTML; markup opts in itself)
    lbl.setText(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl


def _as_control(widget: QWidget, kind: str) -> None:
    """Marks a card that works like a button / radio button / group. Screen readers get its name and
    description (set by the caller) and Enter/Space work on it; there is no accessibility interface of
    our own: Qt owns and deletes those, and one written in Python could crash Skyfold."""
    widget.setProperty("a11y", kind)


class _Group(QWidget):
    """Controls that belong together (a class of its own: Qt answers for a plain QWidget itself)."""


def _checked_changed(widget: QWidget) -> None:
    """A radio card was chosen or unchosen: its description says so ("Chosen"), for screen readers."""
    widget.setAccessibleDescription(t("Chosen") if widget.property("selected") else "")


class _Dialog(QDialog):
    GLASS = False  # a window that shows Windows 11's material behind it (when Windows allows it)
    # acrylic: what is behind the window shows through, blurred, as in the 1.1 design and the tray
    # panel (Mica only tints with the wallpaper and looked like a plain colour)
    MATERIAL = "acrylic"

    def __init__(self, title: str) -> None:
        # A normal top-level window: own taskbar button (so it can be minimised and found again),
        # and it goes behind other windows like any app instead of floating on top.
        super().__init__(None, Qt.Window | Qt.WindowTitleHint | Qt.WindowMinimizeButtonHint
                         | Qt.WindowCloseButtonHint)
        self.setWindowTitle(title)
        self.setWindowIcon(app_icon())
        self.setObjectName("Root")
        self.glass = False
        if self.GLASS:
            from .backdrop import glass_supported

            # Windows 11 with transparency effects on: the window's own material shows through it
            # (the wallpaper's tint, as in Windows' own Settings); otherwise the theme's plain colour
            self.glass = glass_supported()
            if self.glass:
                self.setAttribute(Qt.WA_TranslucentBackground)

    def _dark(self) -> bool:
        return QColor(getattr(self, "c", {}).get("bg", D.INK['dark_base'])).lightness() < 128

    def _material(self) -> None:
        from .backdrop import apply_backdrop

        apply_backdrop(self, self.MATERIAL, self._dark())
        self._glass_style()

    def _glass_style(self) -> None:
        """Over the window's material: the background see-through, cards and the footer as light
        layers over it (as in the tray panel)."""
        if not self.glass:
            return
        sheet = self._glass_sheet()
        if sheet != self.styleSheet():  # (setting it again would announce another change: a loop)
            self.setStyleSheet(sheet)

    def _glass_sheet(self) -> str:
        from .backdrop import glass_colours
        from .theme import action_style, focus_rules

        dark = self._dark()
        g = glass_colours(self.c, dark)
        sel = D.css_layer('white_22') if dark else D.css_layer('white_235')
        hot = D.css_layer('white_24') if dark else D.css_layer('white_235')
        sheet = (
            "QDialog#Root, QWidget#Root, QWidget#NavPane, QStackedWidget, QScrollArea, QScrollArea > QWidget,"
            " QScrollArea > QWidget > QWidget { background: transparent; }"
            f"QWidget#Footer {{ background: {g['foot']}; border-top: {D.METRIC['hairline']}px solid {g['stroke']}; }}"
            f"QFrame#RowLine {{ background: {g['stroke']}; }}"
            "ClickCard#LinkRow { qproperty-fill: transparent; qproperty-stroke: transparent;"
            " qproperty-shade: transparent; }"
            f"ClickCard#LinkRow[hot=\"true\"] {{ qproperty-fill: {g['hover']}; }}"
            f"QToolButton#CloseX:hover {{ background: {g['hover']}; }}"
            f"QFrame#Card {{ background: {g['card']}; border: {D.METRIC['hairline']}px solid {g['stroke']}; }}"
            f"SoftCard {{ qproperty-fill: {g['card']}; qproperty-stroke: {g['stroke']}; qproperty-shade: {g['shade']}; }}"
            f"SoftCard[hot=\"true\"] {{ qproperty-fill: {hot}; }}"
            "QListWidget#Nav { background: transparent; }"
            f"QListWidget#Nav::item:hover {{ background: {g['hover']}; }}"
            f"QListWidget#Nav::item:selected {{ background: {sel}; }}"
            # controls as light layers too (the main button keeps its colour)
            f"QPushButton, QComboBox, QLineEdit {{ background: {g['control']}; border-color: {g['stroke2']}; }}"
            f"QPushButton:hover, QComboBox:hover {{ background: {g['hover']}; }}"
            # quiet links stay text only (the button layer above would put a box behind them)
            "QPushButton#Link, QPushButton#Link:hover, QPushButton#Link:pressed"
            " { background: transparent; border: none; }"
            + action_style(self.c, "QPushButton#Primary", "primary")
            # last: the keyboard focus in its solid colours (the see-through edges above tinted it)
            + focus_rules(self.c))
        return sheet

    def paintEvent(self, e) -> None:  # noqa: N802
        if self.glass:
            # the theme's veil over Windows' material: dense enough for small text to stay readable
            # over a bright wallpaper (a see-through window doesn't paint its style sheet background)
            from PySide6.QtGui import QPainter as _P

            from .backdrop import glass_colours, rgba

            p = _P(self)
            p.fillRect(self.rect(), rgba(glass_colours(self.c, self._dark())["tint"]))
            return
        super().paintEvent(e)

    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        if self.glass:
            self._material()
            return
        self._match_frame()  # the title bar in the window's own colours (dark theme: a dark title bar)

    def _match_frame(self) -> None:
        from .backdrop import match_frame

        c = getattr(self, "c", None) or {}  # the app's theme where the window has it, not the system's
        match_frame(self, c.get("bg"), c.get("text"))

    def changeEvent(self, e) -> None:  # noqa: N802
        super().changeEvent(e)
        from PySide6.QtCore import QEvent

        if e.type() in (QEvent.PaletteChange, QEvent.StyleChange) and self.isVisible():
            if self.glass:
                if e.type() == QEvent.PaletteChange:
                    self._material()  # (light or dark material, and the layers in the new colours)
                return
            self._match_frame()  # the theme changed while it was open


# The message window -------------------------------------------------------------------
# what a message is about: its line icon and the colour of its tile
_KINDS = {
    "info": ("info", "accent_fg"),
    "question": ("?", "accent_fg"),  # (the icon set has no question mark: drawn as text)
    "warning": ("warning", "warn"),
    "error": ("error", "err"),
    "delete": ("trash", "stop"),
    "danger": ("warning", "stop"),
}
_MAX_TEXT = 900  # (a message is a few lines; a runaway one is cut so the answers stay on the screen)


def _tile_pixmap(icon: str, colour: str, c: dict[str, str], dpr: float = 2.0) -> QPixmap:
    """A message's sign: a line icon in the colour of what it is about (the accent, amber for a
    warning, red for an error or a deletion), standing bare without a tile (Sky design D24)."""
    size = 40
    pm = QPixmap(round(size * dpr), round(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    if icon == "?":
        f = QFont()
        f.setFamilies(D.FONT["display"])
        f.setPixelSize(D.PX['headline'])
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(colour))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, "?")
    else:
        glyph(icon, colour, D.METRIC['caption']).paint(p, 7, 7, 26, 26)
    p.end()
    return pm


def _breakable(text: str) -> str:
    """The text as it is shown: a long path or file name may wrap after a separator (an invisible
    break there), so one word wider than the window is never cut off at its edge."""
    out = []
    run = 0
    for ch in text:
        out.append(ch)
        run = 0 if ch.isspace() else run + 1
        if ch in "\\/_-" or run >= 28:
            out.append("​")
            run = 0
    return "".join(out)


def _own_title(maximizable: bool = False):
    """The family's own title row for a _Dialog window (Sky design: no plain Windows caption): made
    after the window is built (so its buttons are last for Tab) and put at the top of its layout,
    then the window is measured again with it. A message that belongs to another window only gets
    Close; other windows get Minimize too."""
    def wrap(cls):
        build = cls.__init__

        def __init__(self, *args, **kwargs) -> None:
            build(self, *args, **kwargs)
            lay = self.layout()
            if lay is None or self.title_bar is not None:
                return
            name = self.windowTitle().split(" \u2013 ")[0] or APP_NAME
            bar = self.make_title_bar(name, maximizable=maximizable)
            if self.parent() is not None:  # (a question over another window: Close only)
                bar.min_button.hide()
            lay.insertWidget(0, bar)
            fit = getattr(self, "_fit", None)
            if callable(fit):
                fit()

        __init__.__doc__ = build.__doc__
        cls.__init__ = __init__
        return cls
    return wrap


@_own_title()
class MessageDialog(OwnTitleBar, _Dialog):
    """Every question and message of the app, one window in the 1.1 design: on glass, a tinted tile
    with a line icon, a clear title, a short muted text under it, and the answers in the footer band
    on the right. An answer that deletes or removes something is red and never the one Enter picks
    by itself: the safe answer has the focus. Esc (and the window's X) is the safe answer too.

    buttons: (key, text, style) from left to right; style is "primary", "danger", "cancel" or "".
    After exec(), answer holds the key of the button that was chosen."""

    GLASS = True
    WIDTH = D.METRIC['prompt']

    def __init__(self, parent, title: str, text: str, *, heading: str = "", detail: str = "",
                 kind: str = "info", icon: str | None = None, buttons=None, default: str | None = None,
                 escape: str | None = None, palette: dict[str, str] | None = None,
                 items: list[str] | None = None) -> None:
        super().__init__(title)
        self.c = palette or (_palette_of(parent) if parent is not None else _current_palette())
        # over the window it belongs to (never behind it, where the app would seem to hang); a
        # message without one (start-up, the tray) is a window of its own with a taskbar button
        owner = parent.window() if isinstance(parent, QWidget) and parent.isVisible() else None
        flags = Qt.Dialog | Qt.WindowTitleHint | Qt.WindowCloseButtonHint
        if owner is not None:
            self.setParent(owner, flags)
        else:
            self.setWindowFlags(flags)
        buttons = list(buttons or [("ok", t("OK"), "primary")])
        self.kind, self._icon_name = kind, icon
        self.answer: str | None = None
        styles = {key: style for key, _text, style in buttons}
        # Esc: the answer that changes nothing (Cancel; a lone OK)
        self._escape = escape or next((k for k, s in styles.items() if s == "cancel"), None) or (
            buttons[0][0] if len(buttons) == 1 else None)
        risky = "danger" in styles.values()
        # Enter: the main answer, but never one that deletes: then the safe one
        default = default or (self._escape if risky else None) or next(
            (k for k, s in styles.items() if s == "primary"), None) or buttons[-1][0]
        self._width = self.WIDTH  # (wider when its answers need it: see _fit)
        self.setFixedWidth(self._width)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QWidget()
        row = QHBoxLayout(body)
        row.setContentsMargins(D.SPACE['xl'], D.METRIC['mini_action'], D.SPACE['xl'], D.METRIC['icon'])
        row.setSpacing(D.SPACE['l'])
        outer.addWidget(body, 1)
        self.tile = QLabel()
        self.tile.setFixedSize(D.METRIC['large_control'], D.METRIC['large_control'])
        row.addWidget(self.tile, 0, Qt.AlignTop)
        # the text beside the tile: one line sits level with the tile's middle, more grow downwards
        side = QWidget()
        side.setMinimumHeight(D.METRIC['large_control'])
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addStretch(1)
        row.addWidget(side, 1)
        shown = text if len(text) <= _MAX_TEXT else text[:_MAX_TEXT].rstrip() + "…"
        self.heading = self.detail = None
        if heading:
            self.heading = _label(_breakable(heading), "MsgTitle", True)
            col.addWidget(self.heading)
        if detail:
            if heading:
                col.addSpacing(D.METRIC['inset'])
            self.detail = _label(_breakable(detail), "MsgDetail", True)
            col.addWidget(self.detail)
        self.items = None
        if items:
            # every item the answer covers, each on a line of its own, scrolled with mouse or keys (a
            # joined line ended in "…" after six names; design review, finding 11)
            col.addSpacing(D.METRIC['inset'])
            self.items = QListWidget()
            self.items.setUniformItemSizes(True)
            self.items.addItems(list(items))
            self.items.setTextElideMode(Qt.ElideMiddle)
            self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.items.setProperty("tipForClippedItems", True)
            self.items.setAccessibleName(heading or title)
            row = max(1, self.items.sizeHintForRow(0))
            self.items.setFixedHeight(row * min(len(items), 6) + 2 * self.items.frameWidth() + 4)
            col.addWidget(self.items)
        # (plain text always: messages name files and folders from iCloud, never read as HTML)
        self.text = _label(_breakable(shown), "MsgText", True)
        self.text.setVisible(bool(text))
        if text and (heading or detail):
            col.addSpacing(D.METRIC['inset'])
        col.addWidget(self.text)
        col.addStretch(1)
        for lb in (self.heading, self.detail, self.text):
            if lb is not None:
                lb.setTextInteractionFlags(Qt.NoTextInteraction)
        # for screen readers: the window says what it asks, without the invisible breaks
        self.setAccessibleName(heading or title)
        self.setAccessibleDescription("\n".join(s for s in (detail, text) if s))
        fl = _footer_band(outer)
        fl.addStretch(1)
        self._buttons: dict[str, QPushButton] = {}
        self._styles = styles
        for key, label, style in buttons:
            b = QPushButton(label)
            b.setMinimumWidth(D.METRIC['action'])
            b.setCursor(Qt.PointingHandCursor)
            b.setAutoDefault(True)  # Enter presses the button that has the focus, no other
            if style == "primary":
                b.setObjectName("Primary")
            elif style == "danger":
                b.setObjectName("Destructive")
            b.clicked.connect(lambda _=False, k=key: self._chosen(k))
            fl.addWidget(b)
            self._buttons[key] = b
        self._default = self._buttons[default]
        self._default.setDefault(True)
        self._default.setFocus()
        self._paint_parts()
        self._fit()

    def button(self, key: str) -> QPushButton:
        return self._buttons[key]

    def default_button(self) -> QPushButton:
        return self._default

    def _chosen(self, key: str) -> None:
        self.answer = key
        self.accept()

    def reject(self) -> None:  # Esc, the window's X
        self.answer = self._escape
        super().reject()

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        self._paint_parts()
        if self.glass:
            self._glass_style()

    def _paint_parts(self) -> None:
        """The parts in the theme's colours. Each carries its own style, so a message looks the same
        over any window and at start-up, before the app has its style sheet."""
        c = self.c
        icon, tone = _KINDS.get(self.kind, _KINDS["info"])
        self.tile.setPixmap(_tile_pixmap(self._icon_name or icon, c[tone], c, max(2.0, self.devicePixelRatioF())))
        if self.heading is not None:
            self.heading.setStyleSheet(
                f"QLabel {{ font-family:{D.stack('display')}; font-size: {D.PT['subhead']}pt;"
                f" font-weight: 600; color: {c['text']}; }}")
        if self.detail is not None:
            self.detail.setStyleSheet(f"QLabel {{ font-size: {D.PT['body']}pt; color: {c['text']}; }}")
        # under a title the text is the quiet part; alone it is the message itself
        quiet = self.heading is not None or self.detail is not None
        self.text.setStyleSheet(f"QLabel {{ font-size: {D.PT['body']}pt; color: {c['muted'] if quiet else c['text']}; }}")
        # The destructive answer (Delete, Sign out) is the normal button with red text and a red layer
        # under the pointer (DESIGN §3), never a red fill: in Stealth the fill was the primary's colour.
        for key, b in self._buttons.items():
            if self._styles[key] != "danger":
                continue
            b.setStyleSheet(
                f"QPushButton {{ color: {c['err_text']}; }}"
                f"QPushButton:hover {{ background: {c['err_bg']}; border-color: {c['err_border']}; }}")

    def _base_sheet(self) -> str:
        """The app's style sheet when the app has none yet (a message at start-up)."""
        app = QApplication.instance()
        if app is not None and app.styleSheet():
            return ""
        from .theme import stylesheet

        return stylesheet(self.c)

    def _glass_sheet(self) -> str:
        return self._base_sheet() + super()._glass_sheet()

    def _fit(self) -> None:
        """As tall as the wrapped lines need at this width, measured with the real fonts."""
        if not self.glass:
            base = self._base_sheet()
            if base != self.styleSheet():
                self.setStyleSheet(base)
        for w in self.findChildren(QWidget):
            w.ensurePolished()
        lay = self.layout()
        lay.invalidate()
        lay.activate()
        # as wide as its answers need in this language and at this scale (German ones are longer), up to
        # the screen: a button never loses the end of its label
        answers = sum(b.sizeHint().width() for b in self._buttons.values()) + 8 * (len(self._buttons) - 1)
        screen = self.screen() or QApplication.primaryScreen()
        room = screen.availableGeometry().width() - 32 if screen is not None else 10_000
        self._width = max(self.WIDTH, min(answers + 48 + 24, room))
        self.setFixedWidth(self._width)
        need = lay.totalHeightForWidth(self._width) if lay.hasHeightForWidth() else lay.sizeHint().height()
        self.setFixedHeight(max(need, lay.minimumSize().height()))

    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        self._paint_parts()  # (the screen's scale is known now: a sharp tile)
        self._fit()
        self._default.setFocus()


def choose(parent, title: str, text: str, buttons, **kw) -> str | None:
    """Shows a message and waits for the answer: the key of the chosen button (Esc: the cancelling
    one, or None when the message has none)."""
    box = MessageDialog(parent, title, text, buttons=buttons, **kw)
    try:
        box.exec()
        return box.answer
    finally:
        box.deleteLater()


def _heading(title: str, heading: str) -> str:
    # a title that says what the message is about ("iCloud Drive") heads it; the app's name says nothing
    return heading or ("" if title == APP_NAME else title)


def ask(parent, title: str, text: str, *, heading: str = "", yes: str | None = None, no: str | None = None,
        danger: bool = False, kind: str | None = None, icon: str | None = None, detail: str = "") -> int:
    """A yes/no question. Returns QMessageBox.Yes or QMessageBox.No (Esc: No). danger: Yes deletes or
    removes something, so it is red and No has the focus."""
    got = choose(parent, title, text, [("no", no or t("No"), "cancel"),
                                       ("yes", yes or t("Yes"), "danger" if danger else "primary")],
                 heading=_heading(title, heading), detail=detail, icon=icon,
                 kind=kind or ("danger" if danger else "question"))
    return QMessageBox.Yes if got == "yes" else QMessageBox.No


def inform(parent, title: str, text: str, *, heading: str = "", icon: str | None = None) -> None:
    choose(parent, title, text, None, heading=_heading(title, heading), kind="info", icon=icon)


def warn(parent, title: str, text: str, *, heading: str = "", kind: str = "warning", icon: str | None = None) -> None:
    choose(parent, title, text, None, heading=_heading(title, heading), kind=kind, icon=icon)


class Toggle(QCheckBox):
    """A quiet action tint and a sliding knob. Position and label both signal the state."""

    SIZE = D.SIZE["toggle"]
    PAD = D.SPACE['xs']  # room around the switch for the focus ring, so it is never clipped
    GAP = D.SPACE["m"]

    def __init__(self, text: str, palette: dict[str, str], state: bool = False) -> None:
        super().__init__(text)
        self.c = palette
        self.state = state  # (a setting card) "On"/"Off" written left of the switch, as in Windows' Settings
        # asked before the switch goes on (by click, Space or a tap); False leaves it off and nothing is
        # saved, since the switch never changed
        self.ask_before_on = None
        self.setMinimumHeight(D.METRIC['list_row'])
        self.setAttribute(Qt.WA_Hover)
        self._slide = QVariantAnimation(self)
        self._slide.setDuration(TOKENS["motion"]["switch_ms"])
        self._slide.setEasingCurve(QEasingCurve.OutCubic)
        self._slide.valueChanged.connect(self.update)
        self.toggled.connect(self._slide_to)

    def _slide_to(self, on: bool) -> None:
        from .glow import animations_on

        start = self._slide.currentValue() if self._slide.state() == QVariantAnimation.Running else float(not on)
        self._slide.stop()
        if self.isVisible() and animations_on() and start != float(on):
            self._slide.setStartValue(start)
            self._slide.setEndValue(float(on))
            self._slide.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._slide.stop()
        super().hideEvent(event)

    def nextCheckState(self) -> None:  # noqa: N802
        if not self.isChecked() and self.ask_before_on is not None and not self.ask_before_on():
            return
        super().nextCheckState()

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = self.fontMetrics()
        words = (max(fm.horizontalAdvance(t("On")), fm.horizontalAdvance(t("Off")))
                 if self.state else fm.horizontalAdvance(self.text()))
        return QSize(self.SIZE["width"] + self.GAP + 2 * self.PAD + words,
                     max(D.METRIC["list_row"], fm.height() + 2 * self.PAD))

    def hitButton(self, pos) -> bool:  # noqa: N802
        return self.rect().contains(pos)

    def paintEvent(self, _e) -> None:  # noqa: N802
        from .theme import action_pair, contrast_colors

        c = self.c
        hc = contrast_colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if hc:
            # A Windows foreground needs its own background, including beneath the label.
            p.fillRect(self.rect(), hc["window"])
        if not self.isEnabled():
            p.setOpacity(0.4)
        h, w = self.SIZE["height"], self.SIZE["width"]
        y = (self.height() - h) / 2
        on = self.isChecked()
        hover = self.isEnabled() and self.underMouse()
        x = self.width() - self.PAD - w if self.state else self.PAD
        inset = D.STROKE["field"] / 2
        track = QRectF(x, y, w, h).adjusted(inset, inset, -inset, -inset)
        if hc:
            ink = hc["high_text" if on else "text"]
            p.setPen(QPen(hc["text"], D.STROKE["field"]))
            p.setBrush(hc["high" if on else "window"])
        elif on:
            fill, ink = action_pair(c, "primary", hot=hover, down=self.isDown())
            p.setPen(QPen(QColor(ink), D.STROKE["field"]))
            p.setBrush(QColor(fill))
        else:
            ink = c["muted"]
            p.setPen(QPen(QColor(c["text"] if hover else c["border_strong"]), D.STROKE["field"]))
            p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(track, h / 2, h / 2)
        progress = self._slide.currentValue() if self._slide.state() == QVariantAnimation.Running else float(on)
        knob = self.SIZE["knob_off"] + (self.SIZE["knob_on"] - self.SIZE["knob_off"]) * progress
        cx = x + h / 2 + (w - h) * progress
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ink))
        p.drawEllipse(QPointF(cx, y + h / 2), knob / 2, knob / 2)
        if self.hasFocus():
            p.setPen(QPen(hc["text"] if hc else QColor(c["focus_ring"]), D.STROKE["focus"]))
            p.setBrush(Qt.NoBrush)
            gap = D.STROKE["focus"] + inset
            radius = h / 2 + D.STROKE["focus"]
            p.drawRoundedRect(track.adjusted(-gap, -gap, gap, gap), radius, radius)
        if self.state:
            p.setPen(hc["text"] if hc else QColor(c["muted2"]))
            p.drawText(QRectF(0, 0, x - self.GAP, self.height()), Qt.AlignVCenter | Qt.AlignRight, t("On") if on else t("Off"))
            return
        p.setPen(hc["text"] if hc else QColor(c["text"]))
        left = x + w + self.GAP
        p.drawText(QRectF(left, 0, self.width() - left, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())


def refresh_palette(palette: dict[str, str], skip: tuple = ()) -> None:
    """The theme changed: in every open window (except those in skip, refreshed by their owner), each
    widget that paints with a palette it was given re-renders with the new one. Only widgets that
    say how (an apply_palette method) are touched."""
    from PySide6.QtWidgets import QApplication

    for top in QApplication.topLevelWidgets():
        if top in skip:
            continue
        for w in [top, *top.findChildren(QWidget)]:
            if any(w is s or s.isAncestorOf(w) for s in skip):
                continue  # (also when that window sits inside another one)
            fn = getattr(w, "apply_palette", None)
            if callable(fn):
                fn(palette)
                w.update()


def make_popup_round(w: QWidget) -> None:
    """Drop the square native frame and shadow so the QSS border-radius shows. Call before first show."""
    w.setWindowFlags(w.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
    w.setAttribute(Qt.WA_TranslucentBackground)


class Combo(QComboBox):
    """Combo box with a rounded popup that opens just under the field."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from .menus import ChoiceRow

        view = QListView()
        view.setObjectName("SkyChoices")
        view.setMouseTracking(True)
        view.setUniformItemSizes(True)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        view.setVerticalScrollMode(QListView.ScrollPerItem)
        self.setView(view)
        self.rows = ChoiceRow(self)
        self.setItemDelegate(self.rows)
        self.setFixedHeight(D.SIZE["control_height"])
        self.setCursor(Qt.PointingHandCursor)
        make_popup_round(view.window())
        self._keys = False

    def focus_shown(self) -> bool:
        """The focus ring is for the keyboard: after a click the field looks as before."""
        return self._keys and self.hasFocus() and not self.view().isVisible()

    def focusInEvent(self, e) -> None:  # noqa: N802
        if e.reason() not in (Qt.PopupFocusReason, Qt.ActiveWindowFocusReason):  # (back from its own list)
            self._keys = e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason)
        super().focusInEvent(e)

    def keyPressEvent(self, e) -> None:  # noqa: N802
        self._keys = True
        super().keyPressEvent(e)
        self.update()

    def mousePressEvent(self, e) -> None:  # noqa: N802
        self._keys = False
        super().mousePressEvent(e)

    def paintEvent(self, e) -> None:  # noqa: N802
        super().paintEvent(e)
        if self.focus_shown():
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            w = D.STROKE["focus"]
            p.setPen(QPen(QColor(_palette_of(self)["focus_ring"]), w))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(w / 2, w / 2, -w / 2, -w / 2), D.RADIUS["control"], D.RADIUS["control"])

    def showPopup(self) -> None:  # noqa: N802
        from PySide6.QtGui import QFontMetrics
        from . import menus, placement

        if not self.count() or not self.isEnabled():
            return
        view = self.view()
        self.rows.c = _palette_of(self)
        view.setStyleSheet(menus.choice_style(self.rows.c))
        anchor = QRect(self.mapToGlobal(QPoint()), self.size())
        screen = placement.screen_at(anchor.center())
        room = screen.availableGeometry()
        # Bound the cost even with many thousands of bookmark folders. Long paths
        # elide in the middle rather than scrolling the checkmark out of view.
        metrics = QFontMetrics(menus.row_font(self))
        sample = set(range(min(self.count(), self.maxVisibleItems() * 2)))
        if self.currentIndex() >= 0:
            sample.add(self.currentIndex())
        width = max(metrics.horizontalAdvance(self.itemText(i)) for i in sample)
        width += menus.TEXT_X + D.METRIC["compact_row"] + D.SIZE["scrollbar_width"] + 2 * menus.PAD
        height = min(self.count(), self.maxVisibleItems()) * menus.ROW + 2 * menus.PAD
        bounds = menus.popup_bounds(anchor, QSize(width, height), room)
        super().showPopup()
        pop = view.window()
        if not pop.isVisible() or pop is self.window():
            return
        pop.setFrameShape(QFrame.NoFrame)  # (the style's square line lay around the rounded list)
        pop.setMinimumSize(0, 0)
        pop.setMaximumSize(room.size())
        pop.setGeometry(bounds)
        pop.layout().activate()
        # Some styles reserve an extra frame around the private container.
        # Measure the real inset before fitting a whole number of rows.
        inset = pop.height() - view.viewport().height()
        rows = min(self.count(), self.maxVisibleItems())
        fitted = menus.popup_bounds(anchor, QSize(width, rows * menus.ROW + inset), room)
        rows = max(1, (fitted.height() - inset) // menus.ROW)
        pop.setGeometry(menus.popup_bounds(anchor, QSize(width, rows * menus.ROW + inset), room))
        view.doItemsLayout()
        if self.currentIndex() >= 0:
            view.scrollTo(self.model().index(self.currentIndex(), self.modelColumn()), QListView.EnsureVisible)

    def wheelEvent(self, e) -> None:  # noqa: N802
        """The wheel scrolls the page under the pointer; it never changes a choice the pointer merely
        passes over (in Settings, which applies every change at once, it switched notifications off)."""
        if not self.view().isVisible():
            e.ignore()
            return
        super().wheelEvent(e)


class Spin(QLineEdit):
    """Whole-number field that looks exactly like the other inputs.

    (A QSpinBox with hidden arrows mis-places its inner editor under our stylesheet, so the
    number ends up clipped; a plain line edit with a validator has no such sub-controls.)
    """

    left = Signal()  # the focus left the field (whatever it holds)

    def __init__(self, lo: int, hi: int, value: int, suffix: str = "") -> None:
        super().__init__(str(value))
        from PySide6.QtGui import QIntValidator

        self.lo, self.hi = lo, hi
        self.setValidator(QIntValidator(lo, hi, self))
        self.setFixedHeight(D.SPACE['xxl'])

    def focusOutEvent(self, e) -> None:  # noqa: N802
        super().focusOutEvent(e)
        self.left.emit()

    def value(self) -> int:
        try:
            return max(self.lo, min(self.hi, int(self.text())))
        except ValueError:
            return self.lo


def _free_text(folder: str) -> str:
    """'312 GB free on this drive' for a folder (or the nearest part of its path that exists)."""
    import shutil

    from ..ui_text import disk_text

    if not folder:
        return ""
    probe = Path(folder)
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        free = shutil.disk_usage(probe).free
    except OSError:
        return ""
    return t("{free} free on this drive", free=disk_text(free))  # (as File Explorer writes it)


def _field(w: QLineEdit) -> QLineEdit:
    w.setFixedHeight(D.SPACE['xxl'])
    return w


# login ------------------------------------------------------------------------
@_own_title()
class LoginDialog(OwnTitleBar, _Dialog):
    """Signing in: Apple ID and password, then Apple's code. The last step of first run, in the same
    see-through window as the two before it (same size, same top, same footer band). Also opened on its
    own, from Settings or when Apple's session ran out: the same window without the step bars."""

    GLASS = True
    loggedIn = Signal(object, str)  # api, apple_id

    def __init__(self, apple_id: str = "", palette: dict[str, str] | None = None, first_run: bool = False,
                 size: QSize | None = None) -> None:
        super().__init__(t("Sign in – {app}", app=APP_NAME))
        from .theme import palette as _palette

        self.c = palette or _palette("system")
        # as large as the first-run window (size: what that window had when it closed), and it stays
        # so on the code page and with an error: the text may move, the window must not
        self.setFixedSize(size if size is not None else FolderSetupDialog.usual_size(self.c))
        self.api: Any = None
        self._task: Any = None
        self._cancelled = False
        self._completed = False
        self._completion_failed = False
        self._verified_email = ""  # Apple accepted this attempt, only the local save may need retrying
        self._waiting = False  # either credentials or code verification is in flight
        self._cancel_pressed = False

        frame = QVBoxLayout(self)
        frame.setContentsMargins(0, 0, 0, 0)
        frame.setSpacing(0)
        # the top of first run's last step: the mark, the title, what happens to the password, the steps
        self.hero = Hero(self.c, 2)
        self.hero.set_text(t("Sign in to iCloud"),
                           t("Your password is only used to sign in, with Apple's two-factor code. It is never stored."), 2)
        if not first_run:  # opened on its own: no "step 3 of 3" (their room stays, so nothing else moves)
            keep = self.hero.dots.sizePolicy()
            keep.setRetainSizeWhenHidden(True)
            self.hero.dots.setSizePolicy(keep)
            self.hero.dots.hide()
        frame.addWidget(self.hero)
        # the fields scroll when the screen is small; the buttons always stay visible
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFocusPolicy(Qt.NoFocus)  # (no empty Tab stop)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._login_body = QWidget()
        self._login_body.setObjectName("Root")
        self._scroll.setWidget(self._login_body)
        frame.addWidget(self._scroll, 1)
        outer = QVBoxLayout(self._login_body)
        outer.setContentsMargins(D.METRIC['tab'], D.METRIC['inset'], D.METRIC['tab'], D.METRIC['icon'])  # (as the first-run steps: the fields as wide as the folder field)
        outer.setSpacing(D.METRIC['glyph'])

        self.pages = QStackedWidget()
        outer.addWidget(self.pages)

        # page 1: credentials
        p1 = QWidget()
        l1 = QVBoxLayout(p1)
        l1.setContentsMargins(0, 0, 0, 0)
        l1.setSpacing(D.SPACE['s'])
        self.email = _field(QLineEdit(apple_id))
        self.email.setPlaceholderText(t("Apple ID (email)"))
        self.password = _field(QLineEdit())
        self.password.setPlaceholderText(t("Password"))
        self.password.setEchoMode(QLineEdit.Password)
        self.password.returnPressed.connect(self._submit_credentials)
        for f in (self.email, self.password):
            f.setMinimumHeight(D.METRIC['tab'])  # (the design's field height)
        l1.addWidget(self.email)
        l1.addWidget(self.password)
        note = _label(
            t("Skyfold keeps only Apple's session, which lasts about two months."),
            "Hint",
            True,
        )
        l1.addWidget(note)
        self.pages.addWidget(p1)

        # page 2: 2FA code
        p2 = QWidget()
        l2 = QVBoxLayout(p2)
        l2.setContentsMargins(0, 0, 0, 0)
        l2.setSpacing(D.METRIC['gutter'])
        self.code_info = _label("", "Muted", True)
        self.code_info.setAlignment(Qt.AlignCenter)
        self.code = QLineEdit()
        self.code.setPlaceholderText("• • • • • •")
        self.code.setAccessibleName(t("Verification code"))  # (the dots say nothing to a screen reader)
        self.email.setAccessibleName(t("Apple ID (email)"))
        self.password.setAccessibleName(t("Password"))
        self.code.setMaxLength(7)
        self.code.setAlignment(Qt.AlignCenter)
        self.code.setStyleSheet(f"font-size: {D.PT['page']}pt; letter-spacing: {D.SPACE['s']}px; padding: {D.METRIC['gutter']}px;")
        self.code.returnPressed.connect(self._submit_code)
        self.code.textChanged.connect(lambda t: len(t.replace(" ", "")) == 6 and self._submit_code())
        l2.addWidget(self.code_info)
        l2.addWidget(self.code)
        self.pages.addWidget(p2)

        self.wait_note = _label(t("Waiting for Apple… this may take a few minutes. You can close this window; "
                                  "it will return when Apple answers. Cancel stops sign-in."), "Hint", True)
        self.wait_note.setAlignment(Qt.AlignCenter)
        self.wait_note.hide()
        outer.addWidget(self.wait_note)
        self.error = _label("", "ErrorText", True)
        self.error.hide()
        outer.addWidget(self.error)
        outer.addStretch(1)

        # the footer band of first run: a quiet Cancel on the left (where Back is), Sign in on the right
        foot = QWidget()
        foot.setObjectName("Footer")
        foot.setAttribute(Qt.WA_StyledBackground, True)
        btns = QHBoxLayout(foot)
        btns.setContentsMargins(D.METRIC['tab'], D.METRIC['glyph'], D.METRIC['tab'], D.METRIC['glyph'])
        self.cancel = QPushButton(t("Cancel"))
        self.cancel.setObjectName("Link")
        self.cancel.setCursor(Qt.PointingHandCursor)
        self.cancel.clicked.connect(self._cancel_sign_in)
        # Enter must never reach Cancel: when the field with the focus is locked while Apple answers,
        # Qt moves the focus to the next button and an "auto default" button takes over Enter.
        self.cancel.setAutoDefault(False)
        self.cancel.setFocusPolicy(Qt.StrongFocus)  # keyboard users can deliberately Tab here, then Space
        self.ok = QPushButton(t("Sign in"))
        self.ok.setObjectName("Primary")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._next)
        btns.addWidget(self.cancel)
        btns.addStretch(1)
        btns.addWidget(self.ok)
        frame.addWidget(foot)
        self.setTabOrder(self.password, self.ok)
        self.setTabOrder(self.ok, self.cancel)
        (self.password if apple_id else self.email).setFocus()

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette

    def _busy(self, busy: bool, text: str | None = None) -> None:
        if busy:
            self.setFocus(Qt.OtherFocusReason)  # keep the focus off the buttons while fields are locked
        self.ok.setEnabled(not busy)
        self.email.setEnabled(not busy)
        self.password.setEnabled(not busy)
        self.code.setEnabled(not busy)
        if text:
            self.ok.setText(text)

    def _show_error(self, msg: str) -> None:
        self.error.setText(msg)
        self.error.setVisible(bool(msg))
        if msg and self._scroll.widget() is not None and self._scroll.widget().isAncestorOf(self.error):
            QTimer.singleShot(0, self, self._reveal_error)  # below the edge on a short screen

    def _reveal_error(self) -> None:
        if self.error.isVisibleTo(self):
            self._scroll.widget().layout().activate()
            self._scroll.ensureWidgetVisible(self.error)

    def _next(self) -> None:
        if self._verified_email:
            self._finish()
        elif getattr(self, "_page1", None) is None:  # still on the Apple ID / password page
            self._submit_credentials()
        else:
            self._submit_code()

    def _submit_credentials(self) -> None:
        if (self._waiting or self._cancelled or self._completed or self._verified_email
                or getattr(self, "_page1", None) is not None):
            return
        email, pw = self.email.text().strip(), self.password.text()
        if not email or not pw:
            self._show_error(t("Enter your Apple ID and password."))
            return
        self._show_error("")
        self._busy(True, t("Signing in…"))
        self.wait_note.show()
        self._waiting = True
        self.password.clear()

        def done(step: auth.LoginStep) -> None:
            self._waiting = False
            if self._cancelled:
                log.info("Sign-in: cancelled before Apple answered; result not used")
                return  # cancelled meanwhile: this sign-in is not used
            self.password.clear()
            self.api = step.api
            if step.needs_code:
                self._bring_forward()  # Apple has just sent the code: this window must be in sight
                # one instruction, the step's own (devices, or a text to a number): the hero said
                # "your devices" above an SMS notice too (design review, finding 22)
                self.code_info.setText("")
                self.code_info.hide()
                self.hero.set_text(t("Enter the code"), step.notice or t("Apple sent a 6-digit code to your devices."), 2)
                # only the code page is left in the stack
                self._page1 = self.pages.widget(0)
                self.pages.removeWidget(self._page1)
                self._page1.hide()
                self.pages.setCurrentIndex(0)
                self.wait_note.hide()
                self._busy(False, t("Confirm"))
                self.code.setFocus()
            else:
                self._finish()

        def fail(msg: str) -> None:
            self._login_failed(msg)

        self._task = run_async(lambda: auth.start_login(email, pw), done, fail)

    def _submit_code(self) -> None:
        code = self.code.text().replace(" ", "")
        if (len(code) != 6 or not self.ok.isEnabled() or self._waiting or self._cancelled
                or self._completed or self._verified_email):
            return
        self._show_error("")
        self._busy(True, t("Checking…"))
        self._waiting = True
        self.wait_note.show()
        api = self.api  # the task belongs to this attempt, even if Cancel is clicked

        def fail(msg: str) -> None:
            if self._cancelled:
                self._waiting = False
                return
            self.code.clear()
            self._login_failed(msg)

        self._task = run_async(lambda: auth.submit_code(api, code), lambda _r: self._finish(), fail)

    def _login_failed(self, msg: str) -> None:
        """msg has already passed through safelog.brief; never display raw server errors."""
        self._waiting = False
        if self._cancelled or self._completed:
            return
        self._completion_failed = True
        log.warning("Sign-in failed: %s", msg)
        self.wait_note.hide()
        if self._verified_email:
            self.hero.set_text(t("Finish signing in"),
                               t("Apple accepted your sign-in. Skyfold couldn't save it on this PC. "
                                 "Check free disk space and try again."), 2)
            self.pages.hide()
            self._busy(True, t("Try again"))
            self.ok.setEnabled(True)
        else:
            self._busy(False, t("Confirm") if getattr(self, "_page1", None) is not None else t("Sign in"))
        self._show_error(msg)
        self._bring_forward()

    def _bring_forward(self) -> None:
        """Shown, not minimised, in front, and its taskbar button flashing."""
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        if self.windowHandle() is not None:
            self.windowHandle().requestActivate()
        field = self.code if getattr(self, "_page1", None) is not None else (self.password if self.email.text() else self.email)
        if self._verified_email and self.ok.isEnabled():
            self.ok.setFocus(Qt.OtherFocusReason)
        elif field.isEnabled():
            field.setFocus(Qt.OtherFocusReason)
        QApplication.alert(self)

    def _cancel_sign_in(self) -> None:
        self._cancel_pressed = True
        self.reject()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.cancel.hasFocus():
            # Cancel is never an Enter action, even when deliberately focused. Do not
            # let the event bubble into QDialog and activate its default Sign in button.
            event.accept()
            return
        super().keyPressEvent(event)

    def reject(self) -> None:
        if not self._cancel_pressed:
            # Preserve the entire attempt, including a code already sent by Apple.
            self.hide()
            return
        self._cancelled = True
        self._verified_email = ""
        self.api = None
        self.password.clear()
        self.code.clear()
        log.info("Sign-in cancelled by user")
        super().reject()

    def _finish(self) -> None:
        self._waiting = False
        if self._cancelled or self._completed:
            return  # the dialog was cancelled while Apple was still answering
        self._verified_email = self._verified_email or self.email.text().strip()
        self.password.clear()
        self.code.clear()
        self._busy(True)
        self._completion_failed = False
        self.loggedIn.emit(self.api, self._verified_email)
        if not self._completion_failed:
            self._completed = True
            self._verified_email = ""
            self.api = None
            self.accept()


# settings -----------------------------------------------------------------------
POLL_PRESETS = (1, 2, 5, 10, 15, 30, 60)


def _nav_color(c: dict[str, str], glyph_name: str) -> str:
    """Settings pages for a service show its colour (as in the panel); the others stay quiet."""
    from .theme import service_color

    return service_color(c, glyph_name) or c["muted"]


class _IconField(QLineEdit):
    """A field with an icon in it, kept in the middle. (Qt places the icon for the height before the style's.)"""

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        self._centre()

    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        QTimer.singleShot(0, self, self._centre)

    def _centre(self) -> None:
        for button in self.findChildren(QToolButton):
            button.move(button.x(), (self.height() - button.height()) // 2)


class _PageVeil(QWidget):
    """A Settings page arriving: it fades in out of the window's own ground and comes up the last 8 units,
    on the clock of the window's height and the chosen tab's tile (motion.tab_change_ms). Only paint: the
    page under it is live from the first moment, and a click goes through to it."""

    FROM = 0.7  # (never quite empty: an empty frame reads as a flash)

    def __init__(self, dialog: QDialog) -> None:
        super().__init__(dialog.stack)
        self.dialog = dialog
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(TOKENS["motion"]["tab_change_ms"])
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.setStartValue(self.FROM)
        self._anim.setEndValue(0.0)
        self._anim.valueChanged.connect(self._step)
        self._anim.finished.connect(self.stop)
        self.hide()

    def start(self) -> None:
        from .glow import animations_on

        self.stop()
        if self.dialog.isVisible() and animations_on():
            self.show()
            self._anim.start()
            self._step(self.FROM)

    def stop(self) -> None:
        self._anim.stop()
        self.hide()
        page = self.dialog.stack.currentWidget()
        if page is not None:
            page.move(page.x(), 0)

    def _step(self, left: float) -> None:
        stack = self.dialog.stack
        self.setGeometry(stack.rect())
        self.raise_()
        page = stack.currentWidget()
        if page is not None:
            page.move(page.x(), round(TOKENS["motion"]["tab_slide"] * left))
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        left = self._anim.currentValue()
        if not left:
            return
        p = QPainter(self)
        p.setOpacity(left)
        p.translate(-self.mapTo(self.dialog, QPoint(0, 0)))
        self.dialog._paint_ground(p)


class SettingsDialog(_Dialog):
    """The family's Settings (Skyshot's, D7 / D18): a glass window. The left column has
    the logo, "Skyfold" and "Settings", the tabs (General · Photos · iCloud Drive · Notes · Bookmarks ·
    Sync · About) and the version; on the right the tab's title, then cards of rows, 42 high, label left and
    control right. Its height follows the active tab. A change applies at once
    and a quiet "Saved" note confirms it: there is no Save or Cancel. Moved by its header, closed with
    its × or Esc; it does not close when it loses the focus."""

    GLASS = True

    signIn = Signal()
    signOut = Signal()
    restoreExcluded = Signal()
    checkUpdates = Signal()
    changed = Signal()  # a change was applied: result_settings() holds the settings now

    PAGES = ("general", "photos", "drive", "notes", "bookmarks", "sync", "about")

    def __init__(self, settings: Settings, palette: dict[str, str], storage: dict | None = None,
                 get_api=None) -> None:
        super().__init__(t("Settings – {app}", app=APP_NAME))
        from .tokens import TOKENS

        size = TOKENS["size"]["settings"]
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowMinimizeButtonHint)
        self.storage = storage or {}
        self.get_api = get_api or (lambda: None)
        self.drive_folders: list[str] | None = settings.drive_folders
        self.folders_chosen = False  # the user went through the folder chooser in this window
        self.drive_trash: list[str] = []  # PC folders to move to the Recycle Bin after applying
        self.s = settings.copy()  # the settings as last applied
        self.c = palette
        self.reset_state = False
        self.reset_drive = False
        self._loading = False  # (controls being set from the settings: not a change of the user's)
        self.before = self.s.copy()  # the settings before the last change applied here
        from .glass import Glass, supported

        self.glass = self.glass and supported()
        self._glass = Glass()
        self.HEADER = size["header_height"]  # 52: the window is moved by it
        self._preferred_width = D.QT["settings_height"]["preferred_width"]
        self._work_connection = self._monitor_connection = None
        self.setFixedWidth(self._screen_width())
        self._glide = QVariantAnimation(self)
        self._glide.setDuration(TOKENS["motion"]["tab_change_ms"])
        self._glide.setEasingCurve(QEasingCurve.OutCubic)
        self._glide.valueChanged.connect(self._set_height)
        self._glide.finished.connect(self._settle)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        from .settings_parts import SettingsTabs

        self.nav = SettingsTabs(APP_NAME, t("Settings"), t("Version {version}", version=VERSION), palette)
        self.nav.setAccessibleName(t("Settings"))
        outer.addWidget(self.nav)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        outer.addLayout(right, 1)
        head = QWidget()
        head.setObjectName("SettingsHead")
        head.setFixedHeight(self.HEADER)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(self.PAGE_MARGIN + D.SPACE['xs'], D.SPACE['s'], D.SPACE['m'], 0)  # (above the rows' text)
        hl.setSpacing(D.SPACE['s'])
        self.tab_title = _label("", "TabTitle")
        hl.addWidget(self.tab_title, 1, Qt.AlignVCenter)
        from .window_chrome import CaptionButton

        # the window's × as Skyshot's: a quiet sign that lights up red under the pointer
        self.close_button = CaptionButton("close", head)
        self.close_button.setObjectName("CloseX")
        self.close_button.apply_palette(palette)
        self.close_button.setFixedSize(D.SPACE['xxl'], D.SPACE['xxl'])
        self.close_button.setCursor(Qt.PointingHandCursor)
        self.close_button.clicked.connect(self.close)
        hl.addWidget(self.close_button, 0, Qt.AlignVCenter)
        self._head = head
        right.addWidget(head)

        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        self._veil = _PageVeil(self)
        self.nav.currentChanged.connect(self._tab_changed)

        self._build_general()
        self._build_photos()
        self._build_drive()
        self._build_notes()
        self._build_bookmarks()
        self._build_sync()
        self._build_about()
        # General is a second view of the same controls. All changes (including a cancelled
        # folder choice) go through the service page's validation and rollback, exactly once.
        for key, toggle in self.service_switches.items():
            service = getattr(self, key + "_on")
            toggle.toggled.connect(service.setChecked)
            service.toggled.connect(toggle.setChecked)
        self._connect_changes()
        self._remember_shown()
        self._tab_changed(0)
        for b in self.findChildren(QPushButton):  # Enter in a field never presses a button by itself
            b.setAutoDefault(False)
            b.setDefault(False)

    # the window ---------------------------------------------------------------------------------
    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() == Qt.Key_Escape:
            self.close()
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            from PySide6.QtWidgets import QApplication

            w = QApplication.focusWidget()
            if isinstance(w, QPushButton) and w.window() is self:
                w.click()  # a button with the keyboard focus: Enter presses it
            # anywhere else Enter does nothing (Sign out sits on the same tab as the fields)
            return
        super().keyPressEvent(e)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        """The header moves the window (Windows' own move: snapping, other screens)."""
        if e.button() == Qt.LeftButton and e.position().y() < self.HEADER and self.windowHandle() is not None:
            self.windowHandle().startSystemMove()
            return
        super().mousePressEvent(e)

    def moveEvent(self, e) -> None:  # noqa: N802
        super().moveEvent(e)
        self.update()  # (the glass is cut from the snapshot where the window is now)

    def show_page(self, page: int | str) -> None:
        """Open on a tab, by its number or its name in PAGES ("drive", "notes"…)."""
        index = self.PAGES.index(page) if isinstance(page, str) else int(page)
        self.nav.set_current(index)  # currentChanged calls _tab_changed once

    def _paint_ground(self, p: QPainter) -> bool:
        """The window's glass, or its solid colour (then False)."""
        if self.glass and self._glass.paint(p, self, self.c, self._height_cap()):
            return True
        p.fillRect(self.rect(), QColor(self.c["bg"]))
        return False

    def _tab_changed(self, index: int) -> None:
        self._steady_columns()  # (before the tab shows: its cards are their width from the first frame)
        self.stack.setCurrentIndex(index)
        self.tab_title.setText(self.nav.tabs[index][0] if self.nav.tabs else "")
        self._fit(animate=True)
        self._veil.start()

    def tab_height(self, index: int | None = None, width: int | None = None) -> int:
        """The height a tab needs: its header and cards, never less than the column of tabs."""
        page = self.stack.widget(self.stack.currentIndex() if index is None else index)
        body = page.widget() if isinstance(page, QScrollArea) else page
        # (wrapped lines: the height for the page's real width, less a scroll bar that may show)
        if width is None:  # (the body's fixed width: the page less the scroll bar's room, on every tab)
            width = self._body_width()
        if body is None:
            need = self.HEADER
        elif body.layout() is not None and body.layout().hasHeightForWidth():
            need = self.HEADER + body.layout().totalHeightForWidth(width)
        else:
            need = self.HEADER + body.sizeHint().height()
        return max(need, self.nav.needed_height())

    def window_height(self, width: int | None = None) -> int:
        """Measure the active cards. Dense pages scroll within the same compact frame."""
        return min(self.tab_height(width=width), self._height_cap())

    def _height_cap(self) -> int:
        return min(self._limit(), D.QT["settings_height"]["max_height"])

    def _screen_width(self) -> int:
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return self._preferred_width
        return min(self._preferred_width, max(1, screen.availableGeometry().width() - 2 * self._inset()))

    def _limit(self) -> int:
        """The current screen's work area, less the inset above and below the window."""
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return D.QT["settings_height"]["fallback"]
        return max(1, screen.availableGeometry().height() - 2 * self._inset())

    @staticmethod
    def _inset() -> int:
        return D.SPACE[D.QT["settings_height"]["work_inset"]]

    def _fit(self, *, animate: bool = False) -> None:
        from .glow import animations_on

        self._glide.stop()
        target = self.window_height()
        if animate and self.isVisible() and target != self.height() and animations_on():
            # A rapid second click starts from the height already on screen.
            start = self.height()
            self._glide.blockSignals(True)
            self._glide.setStartValue(start)
            self._glide.setEndValue(target)
            self._glide.blockSignals(False)
            self._bars(False)  # (no scroll bar flashing up while the window is still growing)
            self._glide.start()
        else:
            self._bars(True)
            self._set_height(target)
            QTimer.singleShot(0, self, self._settle)

    def _bars(self, on: bool) -> None:
        for page in (self.stack.widget(i) for i in range(self.stack.count())):
            if isinstance(page, QScrollArea):
                page.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded if on else Qt.ScrollBarAlwaysOff)

    def _set_height(self, h: int) -> None:
        """Keep the header fixed unless the new frame would leave the work area."""
        self.setFixedHeight(h)
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None or not self.isVisible():
            return
        inset = self._inset()
        room = screen.availableGeometry().adjusted(inset, inset, -inset, -inset)
        frame = self.frameGeometry()
        x = max(room.left(), self.x() - max(0, frame.right() - room.right()))
        y = max(room.top(), self.y() - max(0, frame.bottom() - room.bottom()))
        if (x, y) != (self.x(), self.y()):
            self.move(x, y)

    def showEvent_place(self) -> None:
        """The destination monitor can differ from the one used during construction."""
        if self.isVisible() and self._glide.state() != self._glide.State.Running:
            self._screen_changed()

    def _settle(self) -> None:
        """Measure again after Qt has polished the visible page and wrapped its text."""
        if self._glide.state() == self._glide.State.Running:
            return
        self._bars(True)
        if not self.isVisible():
            return
        self._steady_columns()
        target = self.window_height()
        if target != self.height():
            self._set_height(target)
            QTimer.singleShot(0, self, self._unscroll)
        else:
            self._unscroll()

    def _unscroll(self) -> None:
        """Allow a wrapped line missed by the layout estimate if it still fits."""
        if not self.isVisible() or self._glide.state() == self._glide.State.Running:
            return
        page = self.stack.currentWidget()
        extra = page.verticalScrollBar().maximum() if isinstance(page, QScrollArea) else 0
        if extra > 0 and self.height() < self._height_cap():
            self._set_height(min(self._height_cap(), self.height() + extra))

    def _gutter(self) -> int:
        """The scroll bar's room, kept free on every tab whether it scrolls or not."""
        page = self.stack.widget(0)
        return page.verticalScrollBar().sizeHint().width() if isinstance(page, QScrollArea) else 0

    def _body_width(self) -> int:
        page = self.width() - self.nav.width()
        return max(1, page - self._gutter())

    def _steady_columns(self) -> None:
        """The cards one width on every tab, always, whatever scrolls: each tab's body is the page's width
        less the scroll bar's room (that room is part of its right margin when nothing scrolls), so a
        scroll bar coming or going never moves a card or a control. (Deciding it from whether a tab
        scrolls was wrong for a moment on a tab that scrolled by a few pixels, and on arrival.)"""
        width, gutter = self._body_width(), self._gutter()
        for i in range(self.stack.count()):
            page = self.stack.widget(i)
            if not isinstance(page, QScrollArea) or page.widget() is None or page.widget().layout() is None:
                continue
            body = page.widget()
            if body.maximumWidth() != width:
                body.setMaximumWidth(width)
            lay = body.layout()
            m = lay.contentsMargins()
            right = max(0, self.PAGE_MARGIN - gutter)
            if m.right() != right:
                lay.setContentsMargins(m.left(), m.top(), right, m.bottom())

    def showEvent(self, e) -> None:  # noqa: N802
        if e.spontaneous() and self._glass.ready:  # (back from the taskbar: the window is already on screen)
            QDialog.showEvent(self, e)
            return
        if self.glass:  # the screen under the window, before it shows (the window is never in it)
            self._glass.take(QRect(self.pos(), QSize(self.width(), self._height_cap())))
        QDialog.showEvent(self, e)
        if self.windowHandle() is not None and self._monitor_connection is None:
            self._monitor_connection = self.windowHandle().screenChanged.connect(self._screen_changed)
            self._watch_work_area()
        QTimer.singleShot(0, self, self.showEvent_place)
        if self.glass:
            self._glass_style()
            from .flyout import round_corners

            round_corners(self)
        else:
            from .flyout import round_corners

            round_corners(self)  # (Windows 11: rounded, with its edge and shadow, also without glass)
            self._match_frame()

    def hideEvent(self, e) -> None:  # noqa: N802
        if not e.spontaneous():  # (minimized: kept for its return)
            self._glide.stop()
            self._veil.stop()
            self._bars(True)
            for connection in (self._monitor_connection, self._work_connection):
                if connection is not None:
                    self.disconnect(connection)
            self._monitor_connection = self._work_connection = None
            self._glass.forget()
        super().hideEvent(e)

    def _watch_work_area(self) -> None:
        # A display scale or taskbar change need not change the QScreen.
        if self._work_connection is not None:
            self.disconnect(self._work_connection)
            self._work_connection = None
        screen = self.screen()
        if screen is not None and self._monitor_connection is not None:
            self._work_connection = screen.availableGeometryChanged.connect(self._resize_to_work_area)

    def _screen_changed(self) -> None:
        self._watch_work_area()
        self._resize_to_work_area()

    def _resize_to_work_area(self) -> None:
        """Reflow wrapped text when the work area narrows or widens."""
        self.setFixedWidth(self._screen_width())
        self._steady_columns()
        self._fit()

    def paintEvent(self, e) -> None:  # noqa: N802
        p = QPainter(self)
        if not self._paint_ground(p):
            p.setPen(QColor(self.c["border"]))  # (a frameless window's edge where Windows draws none)
            p.drawRect(self.rect().adjusted(0, 0, -1, -1))

    def changeEvent(self, e) -> None:  # noqa: N802
        QDialog.changeEvent(self, e)
        from PySide6.QtCore import QEvent

        if e.type() == QEvent.PaletteChange and self.isVisible() and self.glass:
            self._glass_style()

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        self.nav.apply_palette(palette)
        self.close_button.apply_palette(palette)
        if self.glass and self.isVisible():
            self._glass_style()
        self.update()

    # page helpers ---------------------------------------------------------------------
    def _page(self, name: str, glyph_name: str) -> QVBoxLayout:
        self.nav.add(name, glyph_name)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setFocusPolicy(Qt.NoFocus)  # (Tab goes from the tabs straight to the settings)
        body = QWidget()
        body.setObjectName("Root")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(self.PAGE_MARGIN, 0, self.PAGE_MARGIN, D.SPACE["m"])
        lay.setSpacing(D.SPACE["l"])  # (groups stand apart by room alone, without boxes)
        scroll.setWidget(body)
        self.stack.addWidget(scroll)
        return lay

    @staticmethod
    def _group(parent: QVBoxLayout, title: str | None = None) -> QVBoxLayout:
        """A group of rows (hairlines between them, no box around them) under an optional short title; returns the layout the
        rows go in (its widget, layout.parentWidget(), the card, turns the group on and off)."""
        box = QWidget()
        outer = QVBoxLayout(box)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(D.SPACE['xs'])
        if title:
            lbl = _label(title, "SectionLabel")
            lbl.setContentsMargins(D.SPACE['xs'], 0, 0, 0)
            outer.addWidget(lbl)
        card = SoftCard(bare=True)
        card.setObjectName("SetCard")
        rows = QVBoxLayout(card)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(0)
        outer.addWidget(card)
        parent.addWidget(box)
        return rows

    def _row(self, group, min_height: int = ROW_HEIGHT) -> tuple[QFrame, QHBoxLayout]:
        """A new row in a card: a hairline above it unless it is the card's first."""
        if group.count():
            line = QFrame()
            line.setObjectName("RowLine")
            line.setFixedHeight(D.METRIC['hairline'])
            group.addWidget(line)
        row = QFrame()
        row.setObjectName("SetRow")
        row.setMinimumHeight(min_height)
        lay = QHBoxLayout(row)
        lay.setContentsMargins(D.SPACE['xs'], D.METRIC['compact_pad'], D.SPACE['xs'], D.METRIC['compact_pad'])
        lay.setSpacing(CARD_GAP)
        group.addWidget(row)
        return row, lay

    def _setting(self, group, icon, title, sub=None, control: QWidget | None = None) -> QFrame:
        """One setting as one row: its name (and a quieter line that explains it) left, its control
        right. icon: kept for callers (rows have no icons); title/sub: text or a label."""
        row, lay = self._row(group)
        col = QVBoxLayout()
        col.setSpacing(D.METRIC['hairline'])
        name = title if isinstance(title, QLabel) else _label(title, "RowLabel", True)
        if not isinstance(title, QLabel):
            name.setObjectName("RowLabel")
        col.addWidget(name)
        if sub:
            col.addWidget(sub if isinstance(sub, QLabel) else _label(sub, "RowSub", True))
        lay.addLayout(col, 1)
        if isinstance(control, QPushButton):
            control.setMinimumWidth(self.BUTTON_WIDTH)  # (the row buttons one width: Change…, Sign out)
        if control is not None:
            if not control.accessibleName():
                control.setAccessibleName(name.text())  # the row's name names the control (screen readers)
            name.setBuddy(control)
            lay.addWidget(control, 0, Qt.AlignVCenter)
        row.title_label = name
        return row

    def _confirm_upload(self) -> bool:
        """Before uploads go on: which folder, and that what is already in it goes too. Cancel is the
        answer Enter and Esc pick."""
        folder = self.dir.text() if hasattr(self, "dir") else ""
        got = choose(self, t("Upload to iCloud Photos"),
                     t("Skyfold will upload photos and videos from this folder and its subfolders to iCloud "
                       "Photos, including the ones that are already there:"),
                     [("no", t("Cancel"), "cancel"), ("yes", t("Turn on uploads"), "primary")],
                     heading=t("Upload to iCloud Photos"), detail=folder, kind="question", icon="upload",
                     default="no")
        return got == "yes"

    def _switch(self, value: bool) -> Toggle:
        sw = Toggle("", self.c, state=True)
        sw.setChecked(value)
        sw.setCursor(Qt.PointingHandCursor)
        return sw

    PAGE_MARGIN = D.COMPONENT["page_margin"]  # around a tab's cards
    CONTROL_WIDTH = D.COMPONENT["control_width"]  # every choice and number in one column: the same width in every row (as Skyshot)
    BUTTON_WIDTH = D.COMPONENT["button_width"]  # Change…, Choose folders…, Sign out: one width too

    @classmethod
    def _wide(cls, w: QWidget) -> QWidget:
        """A row's control at the shared width, so the controls line up down the tab instead of each
        stretching as far as its longest choice."""
        if isinstance(w, QComboBox):
            w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            w.setMinimumContentsLength(8)
        w.setFixedWidth(cls.CONTROL_WIDTH)
        w.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        return w

    def _info(self, group, lines, icon: str = "info") -> QFrame:
        """A row of things worth knowing: a few short lines in the quieter text."""
        row, lay = self._row(group)
        lay.setContentsMargins(D.SPACE['xs'], D.METRIC['compact_pad'], D.SPACE['xs'], D.METRIC['compact_pad'])
        col = QVBoxLayout()
        col.setSpacing(D.METRIC['inset'])
        lines = list(lines)
        for line in lines:
            col.addWidget(_label(("•  " + line) if len(lines) > 1 else line, "InfoLine", True))
        lay.addLayout(col, 1)
        return row

    def _link_card(self, group, icon: str, title: str, sub: str | None, action, *, path: bool = False) -> QFrame:
        """A row that does something when clicked, with a chevron on the right."""
        from .settings_parts import ClickCard, ElidedLabel, IconLabel

        if group.count():
            line = QFrame()
            line.setObjectName("RowLine")
            line.setFixedHeight(D.METRIC['hairline'])
            group.addWidget(line)
        card = ClickCard()
        card.setObjectName("LinkRow")
        card.setMinimumHeight(ROW_HEIGHT)
        _as_control(card, "button")  # a button for screen readers: its Press action clicks it, as Enter does
        card.setAccessibleName(title)
        if sub:
            card.setAccessibleDescription(sub)
        row = QHBoxLayout(card)
        row.setContentsMargins(D.SPACE['xs'], D.METRIC['compact_pad'], D.SPACE['xs'], D.METRIC['compact_pad'])
        row.setSpacing(CARD_GAP)
        col = QVBoxLayout()
        col.setSpacing(D.METRIC['hairline'])
        col.addWidget(_label(title, "RowLabel", True))
        if sub:
            detail = ElidedLabel(sub) if path else _label(sub, "RowSub", True)
            detail.setObjectName("RowSub")
            col.addWidget(detail)
        row.addLayout(col, 1)
        row.addWidget(IconLabel("chevron", self.c, 16), 0, Qt.AlignVCenter)
        card.clicked.connect(action)
        group.addWidget(card)
        return card

    def _service_head(self, lay: QVBoxLayout, glyph_name: str, title: str, sub: str, value: bool) -> Toggle:
        """The first card of a service's tab: what it does, and its switch."""
        sw = self._switch(value)
        group = self._group(lay)
        row = self._setting(group, glyph_name, title, sub, sw)
        row.title_label.setObjectName("RowHead")
        return sw

    def _folder_card(self, group, value: str, title: str, sub: str | None = None,
                     icon: str = "folder") -> QLineEdit:
        """A folder as a row: the path (shortened in the middle when long), the free space on its drive
        below, and Change… on the right. Returns the field that holds the path."""
        from .settings_parts import ElidedLabel

        edit = _field(QLineEdit(value))
        edit.setAccessibleName(title)
        path = ElidedLabel(value)
        path.setObjectName("RowLabel")
        below = _label(sub or "", "RowSub", True)
        browse = QPushButton(t("Change…"))
        browse.setCursor(Qt.PointingHandCursor)
        browse.setAccessibleName(title)  # every "Change…" looks the same: a screen reader says which folder
        browse.clicked.connect(lambda: self._browse(edit, title))
        row = self._setting(group, icon, path, below, browse)
        edit.setParent(row)
        edit.hide()  # (the path is shown by the row; Change… picks another)

        def show(text: str) -> None:
            path.setText(text)
            if sub is None:
                below.setText(_free_text(text))
                below.setVisible(bool(below.text()))

        edit.textChanged.connect(show)
        show(value)
        return edit

    def _browse(self, edit: QLineEdit, title: str) -> None:
        d = QFileDialog.getExistingDirectory(self, title, edit.text())
        if d:
            edit.setText(str(Path(d)))

    # pages ------------------------------------------------------------------------------
    def _build_general(self) -> None:
        lay = self._page(t("General"), "gear")
        acc = self._group(lay)
        account = "" if auth.signed_out() else self.s.apple_id or ""
        out = QPushButton(t("Sign out") if account else t("Sign in"))
        out.setAccessibleName(out.text())
        out.setAccessibleDescription(account)
        if account:
            out.setObjectName("Danger")
            out.clicked.connect(self._sign_out)
        else:
            out.clicked.connect(self.close)
            out.clicked.connect(lambda: self.signIn.emit())
        from .settings_parts import ElidedLabel

        who = ElidedLabel(account or t("Not signed in"))  # (a long Apple ID never widens the tab)
        who.setObjectName("RowLabel")
        row = self._setting(acc, "cloud", who,
                            t("Signing out keeps your files on this PC.")
                            if account else t("Sign in to iCloud"), out)
        from .. import avatar
        from .settings_parts import Avatar

        picture = avatar.path_for(account) if account else None
        row.layout().insertWidget(0, Avatar(account or "?", 32, str(picture) if picture and picture.exists() else None),
                                  0, Qt.AlignVCenter)

        if self.storage.get("total"):  # the same storage bar as in the panel
            from .flyout import StorageBar

            _, v = self._row(acc)
            v.setContentsMargins(D.SPACE["xs"], D.SPACE["s"], D.SPACE["xs"], D.SPACE["xs"])
            bar = StorageBar(self.c, large=True)
            bar.set(self.storage.get("used", 0), self.storage["total"], list(self.storage.get("parts", [])))
            v.addWidget(bar)

        services = self._group(lay, t("Optional services"))
        _, columns = self._row(services)
        columns.setSpacing(D.SPACE["xl"])
        self.service_switches = {}
        for key, name, detail in (
                ("drive", t("iCloud Drive"), t("Sync files in both directions.")),
                ("notes", t("Notes"), t("Read notes from iCloud on this PC.")),
                ("bookmarks", t("Bookmarks"), t("Copy Safari bookmarks to this PC."))):
            toggle = self._switch(getattr(self.s, key + "_enabled"))
            self.service_switches[key] = toggle
            toggle.state = False  # (three in a row: the knob and its fill say it, without "On" beside each)
            toggle.setFixedWidth(D.SIZE["toggle"]["width"] + 2 * Toggle.PAD)
            cell = QHBoxLayout()
            cell.setSpacing(D.SPACE["xs"])
            label = _label(name, "RowLabel")
            label.setBuddy(toggle)
            toggle.setAccessibleName(name)
            toggle.setAccessibleDescription(detail)
            label.setToolTip(detail)
            toggle.setToolTip(detail)
            cell.addWidget(label, 1)
            cell.addWidget(toggle, 0, Qt.AlignVCenter)
            columns.addLayout(cell, 1)
        self._info(services, (t("Disabled services disappear from the panel and tray. Files stay on this PC."),))

        win = self._group(lay, t("Windows"))
        self.autostart = self._switch(starts_with_windows(self.s.start_with_windows))
        self._setting(win, "power", t("Start with Windows"),
                      t("Turned on and off in Windows' Startup apps.") if store.packaged()
                      else t("Skyfold waits quietly in the system tray."), self.autostart)
        self.notif = Combo()
        self.notif.addItem(t("Skyfold cards"), "skyfold")
        self.notif.addItem(t("Windows notifications"), "windows")
        self.notif.addItem(t("Important only"), "off")  # (sign-in, deletions to confirm, updates)
        self.notif.setCurrentIndex(max(0, self.notif.findData(
            self.s.notification_style if self.s.notifications else "off")))
        self._setting(win, "bell", t("Notifications"),
                      t("“Important only” includes sign-in, deletion requests and updates."),
                      self._wide(self.notif))
        self.tray_style = Combo()
        self.tray_style.addItem(t("Blue, as the app"), "colour")
        self.tray_style.addItem(t("White or black"), "mono")
        self.tray_style.setCurrentIndex(max(0, self.tray_style.findData(self.s.tray_icon)))
        self._setting(win, "palette", t("Tray icon"), t("White or black follows the taskbar."),
                      self._wide(self.tray_style))
        from .theme import THEMES

        self.theme = Combo()
        for code, name in THEMES.items():
            self.theme.addItem(t(name), code)
        self.theme.setCurrentIndex(list(THEMES).index(self.s.theme) if self.s.theme in THEMES else 0)
        self._setting(win, "palette", t("Theme"), None, self._wide(self.theme))
        self.lang = Combo()
        self.lang.addItem(t("Same as Windows"), "system")
        for code, name in LANGUAGES.items():
            self.lang.addItem(name, code)  # each language in its own words
        self.lang.setCurrentIndex(max(0, self.lang.findData(self.s.language)))
        self._setting(win, "globe", t("Language"), t("Skyfold restarts to show it."), self._wide(self.lang))

        lay.addStretch(1)

    def _build_sync(self) -> None:
        lay = self._page(t("Sync"), "sync")
        sync = self._group(lay, t("Schedule and speed"))
        self.poll = Combo()
        for m in POLL_PRESETS:
            self.poll.addItem(t("{n} min", n=m), m)
        idx = min(range(len(POLL_PRESETS)), key=lambda i: abs(POLL_PRESETS[i] - self.s.poll_minutes))
        self.poll.setCurrentIndex(idx)
        self._setting(sync, "clock", t("Check iCloud every"),
                      t("Each check reads only what changed."), self._wide(self.poll))
        self.limit = Combo()
        for mb in (0, 1, 2, 5, 10, 20, 50):
            self.limit.addItem(t("No limit") if not mb else t("{n} MB/s", n=mb), mb)
        self.limit.setCurrentIndex(max(0, self.limit.findData(self.s.speed_limit_mb)))
        self._setting(sync, "speed", t("Download speed limit"),
                      t("Keeps some of your connection free for calls."), self._wide(self.limit))
        self.upbuf = Combo()
        self.upbuf.addItem(t("Automatic"), 0)
        self.upbuf.addItem(t("Fixed 8 MB"), 8)
        self.upbuf.setCurrentIndex(max(0, self.upbuf.findData(self.s.upload_buffer_mb)))
        self._setting(sync, "upload", t("Upload send buffer"), t("Automatic is recommended."),
                      self._wide(self.upbuf))

        deletions = self._group(lay, t("Deleting"))
        self.threshold = Spin(1, 10000, self.s.delete_threshold)
        self._wide(self.threshold)
        self._setting(deletions, "shield", t("Ask before deleting more than"),
                      t("Larger deletions wait for your OK."), self.threshold)
        self.instant = self._switch(self.s.instant_local_deletes)
        self._setting(deletions, "trash", t("Send PC deletions right away"),
                      t("Sent together after 15 quiet seconds, else with the next check."), self.instant)
        lay.addStretch(1)

    def _build_photos(self) -> None:
        lay = self._page(t("Photos"), "photo")
        fold = self._group(lay, t("Photos folder"))
        self.dir = self._folder_card(fold, self.s.photos_dir, t("Choose a folder for photos"))
        self.structure = Combo()
        for key, label in FOLDER_STRUCTURES.items():
            self.structure.addItem(t(label), key)
        self.structure.setCurrentIndex(list(FOLDER_STRUCTURES).index(self.s.folder_structure))
        self._setting(fold, "layout", t("Layout"), t("Only affects new photos."),
                      self._wide(self.structure))

        self.photos_window = self._switch(self.s.photos_window)
        self._setting(fold, "window", t("Open the Photos window when I click Photos"),
                      t("When off, the folder opens in File Explorer."), self.photos_window)

        media = self._group(lay)
        self.videos = self._switch(self.s.include_videos)
        self._setting(media, "download", t("Download videos"), None, self.videos)
        self.live = self._switch(self.s.include_live_video)
        self._setting(media, "download", t("Download the video part of Live Photos (.MOV)"), None, self.live)
        self.albums = self._switch(self.s.albums_as_folders)
        self._setting(media, "folder", t("Show albums as folders (Albums\\…)"),
                      t("Albums normally reuse the originals; a drive without hard links needs extra space. "
                        "Deleting there doesn't delete photos."),
                      self.albums)
        # its own group, with what it sends spelled out and a question before it goes on: it also sends
        # photos and videos already in the folder and its subfolders (design review, finding 2)
        sending = self._group(lay, t("Uploading"))
        self.upload = self._switch(self.s.photos_upload)
        self.upload.ask_before_on = self._confirm_upload
        self._setting(sending, "upload", t("Upload photos and videos to iCloud Photos"),
                      t("Includes existing files here and in subfolders."),
                      self.upload)

        dele = self._group(lay, t("Deleting"))
        self.del_pc = self._switch(self.s.delete_cloud_to_pc)
        self._setting(dele, "trash", t("Deleted in iCloud → delete on this PC too"),
                      t("The file goes to the Recycle Bin, where it can be restored."), self.del_pc)
        self.del_cloud = self._switch(self.s.delete_pc_to_cloud)
        self._setting(dele, "trash", t("Deleted on this PC → delete in iCloud too"),
                      t("Recover for 30 days in iCloud Photos → Recently Deleted."),
                      self.del_cloud)
        self._link_card(dele, "download", t("Bring back photos I deleted only on this PC"),
                        t("Downloads them again from iCloud Photos."),
                        self._restore_excluded)
        lay.addStretch(1)

    def _build_drive(self) -> None:
        lay = self._page(t("iCloud Drive"), "folder")
        self.drive_on = self._service_head(
            lay, "folder", t("iCloud Drive"),
            t("Syncs this folder with iCloud Drive in both directions."), self.s.drive_enabled)

        # (the folder and which folders stay usable while Drive is off: a default folder that is refused
        # when turning Drive on - too small, unplugged, overlapping - is changed first, then Drive turned on)
        self.drive_cards: list[QWidget] = []
        fold = self._group(lay, t("Drive folder"))
        self.drive_dir = self._folder_card(fold, self.s.drive_dir, t("Choose a folder for iCloud Drive"))

        from .settings_parts import ElidedLabel

        self.folders_text = ElidedLabel(mode=Qt.ElideRight)
        self.folders_text.setObjectName("RowLabel")
        choose = QPushButton(t("Choose folders…"))
        choose.setCursor(Qt.PointingHandCursor)
        choose.clicked.connect(lambda: self._choose_folders() and self.drive_on.isChecked() and self._apply())
        self._setting(fold, "sliders", self.folders_text,
                      t("Excluded folders stay in iCloud."), choose)
        self._show_folders()

        dele = self._group(lay, t("Deleting"))
        self.drive_cards.append(dele.parentWidget())
        self.drive_del_pc = self._switch(self.s.drive_delete_cloud_to_pc)
        self._setting(dele, "trash", t("Deleted in iCloud → delete on this PC too"),
                      t("The file goes to the Recycle Bin, where it can be restored."), self.drive_del_pc)
        self.drive_del_cloud = self._switch(self.s.drive_delete_pc_to_cloud)
        self._setting(dele, "trash", t("Deleted on this PC → delete in iCloud too"),
                      t("In your own Drive, recover files for 30 days in Recently Deleted."),
                      self.drive_del_cloud)

        shared = self._group(lay, t("Shared with you"))
        self.drive_cards.append(shared.parentWidget())
        self.drive_shared = self._switch(self.s.drive_shared_changes)
        self._setting(shared, "folder", t("Send changes to everyone in shared folders"),
                      t("Files you delete here cannot be restored from your Recently Deleted."),
                      self.drive_shared)

        info = self._group(lay, t("Good to know"))
        self.drive_cards.append(info.parentWidget())
        self._info(info, (
            t("Files download in full. There are no online-only placeholders."),
            t("If both copies change, both are kept. The PC copy gets “(PC conflict …)”."),
            t("Moves and renames sync both ways.")))
        lay.addStretch(1)
        self.drive_on.toggled.connect(self._drive_enabled_changed)
        self._drive_enabled_changed(self.drive_on.isChecked())

    def _build_notes(self) -> None:
        lay = self._page(t("Notes"), "note")
        self.notes_on = self._service_head(
            lay, "note", t("Apple Notes"),
            t("Saves unlocked notes as web pages on this PC. Edit them on your iPhone, iPad or Mac."),
            self.s.notes_enabled)
        fold = self._group(lay, t("Notes folder"))
        self.notes_card = fold.parentWidget()
        self.notes_dir = self._folder_card(fold, self.s.notes_dir, t("Choose a folder for your notes"))
        info = self._group(lay, t("Good to know"))
        self._info(info, (t("Click Notes in the panel to read and search your notes in Skyfold. Notes.html in "
                            "that folder shows them in your web browser."),
                          t("Pictures and attachments are saved alongside your notes in the Notes folder."),
                          t("Notes deleted on your devices are moved to the Recycle Bin here."),
                          t("Locked notes show only their titles. When a note is locked, Skyfold removes its "
                            "unchanged local copy without using the Recycle Bin. Other copies may remain.")))
        lay.addStretch(1)  # (the folder stays usable while Notes is off: chosen first, then Notes turned on)

    def _build_bookmarks(self) -> None:
        lay = self._page(t("Bookmarks"), "bookmark")
        self.bookmarks_on = self._service_head(
            lay, "bookmark", t("Safari bookmarks"),
            t("Skyfold saves a copy of your Safari bookmarks on this PC. "
              "Browser changes never go back to Safari."), self.s.bookmarks_enabled)
        fold = self._group(lay, t("Bookmarks file"))
        self.bookmarks_card = fold.parentWidget()
        self.bookmarks_dir = self._folder_card(
            fold, self.s.bookmarks_dir, t("Choose a folder for the bookmarks file"),
            t("“Safari Bookmarks.html” updates every 6 hours and when you click Sync now."))
        if not store.packaged():  # (the Store edition can't connect to the extension)
            self.extension_btn = QPushButton(t("Install…"))
            self.extension_btn.setCursor(Qt.PointingHandCursor)
            self.extension_btn.clicked.connect(self._open_extension)
            self._setting(fold, "globe", t("Browser extension"),
                          t("Comes with Skyfold, for Edge, Chrome and Firefox. Install shows the steps."),
                          self.extension_btn)
        how = self._group(lay, t("Import the HTML file"))
        self._setting(how, "globe", "Chrome",
                      t("Bookmarks and lists → Import bookmarks and settings → Import Bookmarks from HTML file."))
        self._setting(how, "globe", "Microsoft Edge",
                      t("Settings → Profiles → Import browser data → Import browser data now → "
                        "Favorites or bookmarks HTML file."))
        self._setting(how, "globe", "Firefox",
                      t("Ctrl+Shift+O → Import and Backup → Import Bookmarks from HTML…"))
        info = self._group(lay, t("Good to know"))
        self._info(info, (t("Imported bookmarks stay as they are. Importing again can add duplicates. "
                            "Save personal bookmarks before removing old copies."),
                          t("The extension replaces the contents of “Safari Bookmarks”. Keep personal links outside it."),
                          t("To compare folders in portable Skyfold, choose “Manage a folder in Skyfold” "
                            "in the extension. Then open Bookmarks in the panel."),
                          t("Deleted bookmarks, tab groups and the Reading List are left out.")))
        lay.addStretch(1)  # (the folder stays usable while Bookmarks is off)

    def _open_extension(self) -> None:
        """Firefox installs the signed copy; Edge and Chrome load the extension from its folder."""
        from .. import browser_extension

        if browser_extension.signed() is not None:
            which = choose(self, t("Browser extension"), t("Skyfold only reads Safari. The extension brings the bookmarks "
                                                           "to your browser."),
                           [("cancel", t("Cancel"), "cancel"), ("firefox", "Firefox", ""),
                            ("chromium", t("Edge or Chrome"), "primary")],
                           heading=t("Which browser?"), kind="info", icon="globe")
            if which == "firefox":
                return self._firefox_extension()
            if which != "chromium":
                return
        self._load_extension()

    def _firefox_extension(self) -> None:
        from .. import browser_extension

        try:
            found = browser_extension.open_in_firefox()
        except OSError:
            warn(self, t("Browser extension"), t("Couldn't open the extension in Firefox. Try again."))
            return
        if not found:
            warn(self, t("Browser extension"), t("Firefox wasn't found on this PC. Install it, then try again."))
            return
        inform(self, t("Browser extension"),
               t("Firefox asks whether to add “Skyfold – Safari Bookmarks”. Choose Add. "
                 "Then click its icon in the toolbar. Firefox keeps it up to date."))

    def _load_extension(self) -> None:
        """The extension's folder, ready to load: its path is on the clipboard and File Explorer shows it."""
        import os
        import subprocess

        from .. import browser_extension

        try:
            folder = browser_extension.install()
            QApplication.clipboard().setText(str(folder))
            subprocess.Popen([os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "explorer.exe"),
                              "/select,", str(folder)])
        except OSError:
            warn(self, t("Browser extension"), t("Couldn't open the extension's folder. Try again."))
            return
        inform(self, t("Browser extension"),
               t("1. In the browser, open edge://extensions or chrome://extensions.\n"
                 "2. Turn on Developer mode.\n"
                 "3. Click “Load unpacked”, paste the folder’s path and choose the folder. The path is already "
                 "copied."))

    def drive_estimate(self) -> int | None:
        """Apple's "Docs" storage category: iCloud Drive plus app documents (a slight overestimate)."""
        for part in self.storage.get("parts", []):
            if len(part) > 2 and part[2] == "docs":
                return int(part[1])
        return None

    def _confirm_drive_size(self, drive_dir: str) -> bool:
        import shutil

        from ..engine import DISK_RESERVE
        from ..ui_text import disk_text, size_text

        probe = Path(drive_dir)
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        try:
            free = shutil.disk_usage(probe).free
        except OSError:
            return True
        disk = (probe.anchor or str(probe)).rstrip("\\")
        est = self.drive_estimate()
        if est is None:
            heading = t("All of your iCloud Drive will be downloaded to {folder}.", folder=drive_dir)
            text = t("{free} free on {disk}. Large Drives can take a while to download.",
                     free=disk_text(free), disk=disk)
        elif est > free - DISK_RESERVE:
            warn(self, t("iCloud Drive"),
                 t("Your iCloud Drive holds up to about {size}, but only {free} is free there. "
                   "Choose a folder on a disk with more space.", size=size_text(est), free=disk_text(free)),
                 heading=t("Not enough space for iCloud Drive on {disk}.", disk=disk))
            return False
        else:
            heading = t("About {size} will be downloaded from iCloud Drive.", size=size_text(est))
            text = t("Folder: {folder}\n{free} free on {disk}, {left} left afterwards.\n\n"
                     "The first download of a large Drive can take a few hours.",
                     folder=drive_dir, free=disk_text(free), disk=disk, left=disk_text(max(0, free - est)))
        return choose(self, t("iCloud Drive"), text,
                      [("cancel", t("Cancel"), "cancel"), ("start", t("Turn on"), "primary")],
                      heading=heading, kind="info", icon="download") == "start"

    def _show_folders(self) -> None:
        f = self.drive_folders
        if f is None:
            self.folders_text.setText(t("All of iCloud Drive"))
        elif not f:
            self.folders_text.setText(t("No folders (only files outside folders)"))
        else:
            names = ", ".join(f[:3]) + (" …" if len(f) > 3 else "")
            self.folders_text.setText(t("{n} chosen: {names}", n=len(f), names=names))

    def _choose_folders(self) -> bool:
        api = self.get_api()
        if api is None:
            inform(self, t("iCloud Drive"), t("Sign in first."))
            return False
        from ..config import STATE_DB
        from ..drive_engine import folder_sizes
        from ..state import account_key

        owner = str(getattr(api, "account_name", "") or self.s.apple_id or "")
        sizes = folder_sizes(STATE_DB.parent / "drive_cache.json", account=account_key(owner)) if owner else {}
        dlg = DriveFoldersDialog(self.drive_folders, self.c, self.get_api, sizes)
        try:
            if dlg.exec() != QDialog.Accepted:
                return False
            self.drive_folders = dlg.selection()
        finally:
            dlg.deleteLater()
        self.folders_chosen = True
        self._show_folders()
        return True

    def _ask_what_to_sync(self) -> bool:
        """First time Drive is turned on: everything, or only some folders?"""
        if self.folders_chosen:
            return True
        got = choose(self, t("iCloud Drive"),
                     t("You can sync everything, or only the folders you need. "
                       "This can be changed later in Settings."),
                     [("cancel", t("Cancel"), "cancel"), ("some", t("Choose folders…"), ""),
                      ("everything", t("Everything"), "primary")],
                     heading=t("What should Skyfold sync from your iCloud Drive?"), kind="question", icon="folder")
        if got == "everything":
            self.drive_folders = None
            return True
        if got == "some":
            return self._choose_folders()
        return False

    def _ask_about_unsynced(self, drive_dir: str) -> bool:
        """Folders that stop syncing: keep the PC copies (default) or move them to the Recycle Bin."""
        from ..drive_engine import unsynced_local_dirs

        gone = unsynced_local_dirs(Path(drive_dir), self.s.drive_folders, self.drive_folders)
        self.drive_trash = []
        if not gone:
            return True
        # keeping is the main answer and the one Enter picks; moving to the Recycle Bin is the red one
        got = choose(self, t("iCloud Drive"),
                     t("They stay in iCloud either way. Keep the copies on this PC, or move them to the Recycle Bin?"),
                     [("cancel", t("Cancel"), "cancel"), ("trash", t("Move to Recycle Bin"), "danger"),
                      ("keep", t("Keep on this PC"), "primary")],
                     heading=t("{n} folders on this PC will no longer be synced.", n=len(gone)),
                     items=list(gone), kind="question", icon="folder", default="keep")
        if got == "trash":
            self.drive_trash = gone
            return True
        return got == "keep"

    def _drive_enabled_changed(self, on: bool) -> None:
        for w in self.drive_cards:
            w.setEnabled(on)

    def _build_about(self) -> None:
        lay = self._page(t("About"), "info")
        head = SoftCard(bare=True)
        head.setObjectName("SetCard")
        about = QVBoxLayout(head)
        about.setContentsMargins(0, 0, 0, 0)
        about.setSpacing(0)
        top = QWidget()
        row = QHBoxLayout(top)
        about.addWidget(top)
        row.setContentsMargins(D.SPACE["xs"], D.SPACE["s"], D.SPACE["xs"], D.SPACE["s"])
        row.setSpacing(D.SPACE['l'])
        row.addWidget(_logo(44))
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(_label(APP_NAME, "SetHead"))
        version = _label(t("Version {version}", version=VERSION), "SetSub")
        version.setFont(_number_font(D.PX['small']))
        col.addWidget(version)
        row.addLayout(col, 1)
        check = QPushButton(t("Check for updates"))
        check.setCursor(Qt.PointingHandCursor)
        check.clicked.connect(self.checkUpdates)
        row.addWidget(check, 0, Qt.AlignVCenter)
        lay.addWidget(head)
        self.updates = self._switch(self.s.check_updates)
        if store.packaged():  # (the Store keeps its copy up to date: nothing to switch; the button opens it)
            self.updates.setParent(self)
            self.updates.hide()
            self._setting(about, "download", t("Updates"), t("The Microsoft Store keeps Skyfold up to date."))
        else:
            self._setting(about, "download", t("Check for new versions of Skyfold"), None, self.updates)

        where = self._group(lay, t("Where your data is"))
        from .. import config

        # the folder really in use: next to the app, or the private folder when that can't be written
        # Keep long paths available in the tooltip and to screen readers without growing the tab.
        self._link_card(where, "folder", t("Settings"), str(config.DATA_DIR),
                        lambda: _open_folder(config.DATA_DIR), path=True)
        self._link_card(where, "folder", t("Sign-in and sync database"), str(PRIVATE_DIR),
                        lambda: _open_folder(PRIVATE_DIR), path=True)
        if APP_IN_CLOUD:
            self._info(where, [t("The app is in {service}, so the sign-in and database are kept only on this PC.",
                                 service=APP_IN_CLOUD)], icon="device")

        links = self._group(lay)
        self._link_card(links, "globe", t("Source code and bug reports (GitHub)"), "github.com/zoranmod/skyfold",
                        lambda: _open_url("https://github.com/zoranmod/skyfold"))
        self._link_card(links, "file", t("License: GNU GPL v3"), "gnu.org/licenses/gpl-3.0",
                        lambda: _open_url("https://www.gnu.org/licenses/gpl-3.0.html"))
        self._link_card(links, "search", t("Show the log file"), None, _show_log)
        self._diagnostics(lay)
        apart = _label(t("Skyfold is not made by Apple. It uses the same web services as iCloud.com."), "Hint", True)
        apart.setContentsMargins(D.SPACE["xs"], 0, 0, 0)  # (under the rows' text)
        lay.addWidget(apart)
        lay.addStretch(1)

    def _diagnostics(self, lay) -> None:
        """Connection diagnostics for a bug report: off at every start, 30 minutes when turned on."""
        from PySide6.QtCore import QTimer

        from .. import netdiag
        from .settings_parts import IconLabel

        group = self._group(lay, t("Connection diagnostics"))
        card = SoftCard(bare=True)
        card.setObjectName("SetCard")
        outer = QVBoxLayout(card)
        outer.setContentsMargins(D.SPACE["xs"], D.SPACE["s"], D.SPACE["xs"], D.SPACE["s"])
        outer.setSpacing(D.SPACE["s"])
        top = QHBoxLayout()
        top.setSpacing(D.SPACE['l'])
        top.addWidget(IconLabel("sliders", self.c, 20), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(D.METRIC['hairline'])
        state = _label("", "SetTitle", True)
        col.addWidget(state)
        col.addWidget(_label(t("Records request types and responses for {n} minutes without names, "
                               "file names, addresses or passwords. The log stays on this PC unless "
                               "you share it.", n=netdiag.MINUTES), "SetSub", True))
        top.addLayout(col, 1)
        outer.addLayout(top)
        row = QHBoxLayout()
        row.setContentsMargins(D.METRIC['tab'], 0, 0, 0)
        row.setSpacing(D.SPACE['s'])
        toggle = QPushButton()
        show = QPushButton(t("Show the file"))
        remove = QPushButton(t("Delete"))
        remove.setObjectName("Danger")
        for b in (toggle, show, remove):
            b.setCursor(Qt.PointingHandCursor)
            row.addWidget(b)
        row.addStretch(1)
        outer.addLayout(row)
        group.addWidget(card)

        def refresh() -> None:
            import time as _time

            end = netdiag.until()
            toggle.setObjectName("Danger" if end else "")
            toggle.style().unpolish(toggle)
            toggle.style().polish(toggle)
            if end:
                state.setText(t("Recording until {time}.", time=_time.strftime("%H:%M", _time.localtime(end))))
                toggle.setText(t("Stop recording"))
            else:
                state.setText(t("Not recording."))
                toggle.setText(t("Record for {n} minutes", n=netdiag.MINUTES))
            has = bool(netdiag.files())
            show.setEnabled(has)
            remove.setEnabled(has)

        def flip() -> None:
            if netdiag.on():
                netdiag.stop()
            else:
                netdiag.start()
            refresh()

        def reveal() -> None:
            import os
            import subprocess

            got = netdiag.files()
            if got:
                try:
                    subprocess.Popen([os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "explorer.exe"),
                                      "/select,", str(got[0])])
                except OSError:
                    inform(self, t("Connection diagnostics"), t("Couldn't open File Explorer. Try again."))
            refresh()

        def wipe() -> None:
            removed = netdiag.delete()
            refresh()
            if not removed:
                inform(self, t("Connection diagnostics"),
                       t("Couldn't delete all diagnostic files. Close any open copies and try again."))

        toggle.clicked.connect(flip)
        show.clicked.connect(reveal)
        remove.clicked.connect(wipe)
        timer = QTimer(self)
        timer.timeout.connect(refresh)
        timer.start(15_000)
        self._diag_refresh = refresh
        refresh()

    # actions ------------------------------------------------------------------------------
    def _sign_out(self) -> None:
        from shiboken6 import isValid

        text = t("Photos on this PC stay.")
        from .. import bookmark_store

        if getattr(getattr(self, "s", None), "bookmarks_enabled", False) and bookmark_store.location().is_file():
            text += " " + t("Bookmarks in your browsers stay too. Skyfold's bookmark history, backups and Smart Sync "
                            "rules are deleted.")
        if ask(self, t("Sign out"), text, heading=t("Sign out of iCloud?"),
               yes=t("Sign out"), no=t("Cancel"), danger=True, icon="power") == QMessageBox.Yes:
            self.signOut.emit()
            if isValid(self):  # a sign-out retry can process the controller's deferred deletion
                self.close()

    def _restore_excluded(self) -> None:
        self.restoreExcluded.emit()
        inform(self, APP_NAME, t("Photos deleted only on this PC will be downloaded again."))

    def _check_folder(self, new_dir: str, old_dir: str, title: str) -> bool | None:
        """Validate a folder change. Returns None to abort, True if it changed, False if not.
        A folder that did not change is not checked again: a drive unplugged for now never blocks
        another setting (the sync itself waits for the drive)."""
        if Path(new_dir.strip()) == Path((old_dir or "").strip()):
            return False
        error, warning = check_photos_dir(new_dir)
        if error:
            warn(self, title, error)
            return None
        if warning and ask(self, title, warning + "\n\n" + t("Use this folder anyway?")) != QMessageBox.Yes:
            return None
        ans = ask(
            self, t("New folder"),
            t("You changed the folder.\n\nFiles won't be moved: the new location is filled from iCloud, "
              "and the old folder stays untouched and is no longer synced. Files in the new folder are synced "
              "both ways: deleting one there deletes it in iCloud too. Continue?"))
        return True if ans == QMessageBox.Yes else None

    # applying at once (D18) ---------------------------------------------------------------------
    def _connect_changes(self) -> None:
        """Every control applies its change at once (a number typed in a field after a short pause)."""
        from PySide6.QtCore import QTimer

        self._soon = QTimer(self)
        self._soon.setSingleShot(True)
        self._soon.timeout.connect(self._apply)
        for combo in (self.poll, self.limit, self.upbuf, self.notif, self.tray_style, self.theme, self.lang,
                      self.structure):
            combo.currentIndexChanged.connect(lambda *_: self._schedule())
        for switch in (self.instant, self.autostart, self.updates, self.photos_window, self.videos, self.live,
                       self.albums, self.upload, self.del_pc, self.del_cloud, self.drive_on, self.drive_del_pc,
                       self.drive_del_cloud, self.drive_shared, self.notes_on, self.bookmarks_on):
            switch.toggled.connect(lambda *_: self._schedule())
        for edit in (self.dir, self.drive_dir, self.notes_dir, self.bookmarks_dir):
            edit.textChanged.connect(lambda *_: self._schedule())
        self.threshold.textChanged.connect(lambda *_: self._threshold_typed())
        self.threshold.left.connect(self._threshold_done)

    def _threshold_typed(self) -> None:
        """A number is applied after a short pause, and only a whole one in range: a field emptied to
        type a new number, or a 0 on the way to 10, is never saved."""
        text = self.threshold.text().strip()
        if text.isdigit() and self.threshold.lo <= int(text) <= self.threshold.hi:
            self._schedule(700)
        else:
            self._soon.stop()

    def _threshold_done(self) -> None:
        """Leaving the field (also with a half-typed number, when Qt sends no editingFinished): it shows
        the number that is in use."""
        text = self.threshold.text().strip()
        if not (text.isdigit() and self.threshold.lo <= int(text) <= self.threshold.hi):
            self._loading = True
            try:
                self.threshold.setText(str(self.s.delete_threshold))
            finally:
                self._loading = False

    def _remember_shown(self) -> None:
        """Which entry each list showed for the saved value. A value set by hand in settings.json that
        no entry matches (a 3 MB/s limit, a 7-minute check) stays until that list is changed."""
        self._shown = {combo: combo.currentIndex() for combo in (self.poll, self.limit, self.upbuf)}

    def _picked(self, combo) -> bool:
        return combo.currentIndex() != self._shown.get(combo, -1)

    def keep_autostart(self, on: bool) -> None:
        """Start with Windows could not be changed: the switch and the window's settings say what is."""
        self.s.start_with_windows = on
        self._loading = True
        try:
            self.autostart.setChecked(on)
        finally:
            self._loading = False

    def _schedule(self, ms: int = 0) -> None:
        if not self._loading:
            self._soon.start(ms)  # (after the control has finished its own change: a switch its slide)

    def flush_changes(self) -> None:
        """Closing normally also commits the last valid number typed just before closing."""
        if self._soon.isActive():
            self._apply()

    def discard_changes(self) -> None:
        """Closing for a different account: no delayed edit belongs to it."""
        self._loading = True
        self._soon.stop()

    def _apply(self) -> bool:
        """Apply what the controls say now. A change that was refused or cancelled (a folder that can't
        be used, a question answered with Cancel) puts the controls back as they were."""
        self._soon.stop()
        self.before = self.s.copy()  # (the app applies only what this change made different)
        if self._try_apply():
            self._remember_shown()
            self.changed.emit()
            self.reset_state = self.reset_drive = False  # (each change is applied once)
            self.drive_trash = []
            return True
        self._revert()
        return False

    _save = _apply  # (the name it had while Settings had a Save button)

    def _revert(self) -> None:
        """The controls as the settings were last applied."""
        s = self.s
        self.drive_trash = []  # (an answer given for the refused change is withdrawn with it)
        self.reset_state = self.reset_drive = False  # (nor does a refused change reset anything)
        if not s.drive_enabled:
            self.folders_chosen = False  # (Drive turned on again asks again what to sync)
        self._loading = True
        try:
            self.poll.setCurrentIndex(min(range(len(POLL_PRESETS)), key=lambda i: abs(POLL_PRESETS[i] - s.poll_minutes)))
            self.limit.setCurrentIndex(max(0, self.limit.findData(s.speed_limit_mb)))
            self.upbuf.setCurrentIndex(max(0, self.upbuf.findData(s.upload_buffer_mb)))
            self.threshold.setText(str(s.delete_threshold))
            self.instant.setChecked(s.instant_local_deletes)
            self.autostart.setChecked(starts_with_windows(s.start_with_windows))
            self.notif.setCurrentIndex(max(0, self.notif.findData(s.notification_style if s.notifications else "off")))
            self.tray_style.setCurrentIndex(max(0, self.tray_style.findData(s.tray_icon)))
            self.theme.setCurrentIndex(max(0, self.theme.findData(s.theme)))
            self.lang.setCurrentIndex(max(0, self.lang.findData(s.language)))
            self.updates.setChecked(s.check_updates)
            self.dir.setText(s.photos_dir)
            self.structure.setCurrentIndex(max(0, self.structure.findData(s.folder_structure)))
            for switch, value in ((self.photos_window, s.photos_window), (self.videos, s.include_videos),
                                  (self.live, s.include_live_video), (self.albums, s.albums_as_folders),
                                  (self.upload, s.photos_upload), (self.del_pc, s.delete_cloud_to_pc),
                                  (self.del_cloud, s.delete_pc_to_cloud), (self.drive_on, s.drive_enabled),
                                  (self.drive_del_pc, s.drive_delete_cloud_to_pc),
                                  (self.drive_del_cloud, s.drive_delete_pc_to_cloud),
                                  (self.drive_shared, s.drive_shared_changes),
                                  (self.notes_on, s.notes_enabled), (self.bookmarks_on, s.bookmarks_enabled)):
                switch.setChecked(value)
            self.drive_dir.setText(s.drive_dir)
            self.drive_folders = s.drive_folders
            self._show_folders()
            self.notes_dir.setText(s.notes_dir)
            self.bookmarks_dir.setText(s.bookmarks_dir)
        finally:
            self._loading = False
        self._remember_shown()
        self._drive_enabled_changed(self.drive_on.isChecked())

    def _try_apply(self) -> bool:
        self.drive_trash = []  # (worked out again from the choice saved now; an earlier attempt's is void)
        if self.bookmarks_on.isChecked():
            if error := bookmarks_folder_error(self.bookmarks_dir.text().strip()):
                warn(self, t("Safari bookmarks"), error)
                return False
        elif self.s.bookmarks_enabled:
            if ask(self, t("Bookmarks"),
                   t("Skyfold disconnects browser profiles and clears saved versions, undo history, "
                     "rules and queued changes. Browser bookmarks and exported files stay in place."),
                   heading=t("Turn off Bookmarks?"), yes=t("Turn off"), no=t("Cancel"),
                   danger=True, icon="bookmark") != QMessageBox.Yes:
                return False
        new_dir = self.dir.text().strip()
        changed = self._check_folder(new_dir, self.s.photos_dir, t("Photos folder"))
        if changed is None:
            return False
        reset_state, reset_drive = changed, False  # (kept only if the whole change is applied)
        drive_dir = self.drive_dir.text().strip()
        if self.drive_on.isChecked():
            if folders_overlap(Path(drive_dir), Path(new_dir)):
                warn(self, t("iCloud Drive"), t("The Drive folder and the photos folder must be separate."))
                return False
            if self.s.drive_enabled:
                changed = self._check_folder(drive_dir, self.s.drive_dir, t("iCloud Drive"))
                if changed is None:
                    return False
                reset_drive = changed
            else:  # turning Drive on: validate the folder and show what will be downloaded
                error, warning = check_photos_dir(drive_dir)
                if error:
                    warn(self, t("iCloud Drive"), error)
                    return False
                if warning and ask(
                        self, t("iCloud Drive"), warning + "\n\n" + t("Use this folder anyway?")) != QMessageBox.Yes:
                    return False
                if not self._ask_what_to_sync():
                    return False
                if self.drive_folders is None and not self._confirm_drive_size(drive_dir):
                    return False
            if self.s.drive_enabled and not reset_drive and self.drive_folders != self.s.drive_folders:
                if not self._ask_about_unsynced(drive_dir):
                    return False
        notes_dir = self.notes_dir.text().strip()
        if self.notes_on.isChecked():
            fresh = not self.s.notes_enabled or Path(notes_dir) != Path(self.s.notes_dir)
            error = check_photos_dir(notes_dir)[0] if fresh else None
            if error:
                warn(self, t("Notes"), error)
                return False
            for other in (new_dir, drive_dir):
                if folders_overlap(Path(notes_dir), Path(other)):
                    warn(self, t("Notes"), t("The notes folder must be separate from the other folders."))
                    return False
        s = self.s
        s.photos_dir = new_dir
        s.folder_structure = self.structure.currentData()
        if self._picked(self.poll):  # (a value set by hand stays unless its list is changed)
            s.poll_minutes = self.poll.currentData()
        if self._picked(self.limit):
            s.speed_limit_mb = self.limit.currentData()
        if self._picked(self.upbuf):
            s.upload_buffer_mb = self.upbuf.currentData()
        s.include_videos = self.videos.isChecked()
        s.include_live_video = self.live.isChecked()
        s.albums_as_folders = self.albums.isChecked()
        s.photos_upload = self.upload.isChecked()
        s.photos_window = self.photos_window.isChecked()
        s.delete_cloud_to_pc = self.del_pc.isChecked()
        s.delete_pc_to_cloud = self.del_cloud.isChecked()
        s.instant_local_deletes = self.instant.isChecked()
        typed = self.threshold.text().strip()  # (a field being retyped, or "1.000", keeps the number in use)
        if typed.isascii() and typed.isdigit() and self.threshold.lo <= int(typed) <= self.threshold.hi:
            s.delete_threshold = int(typed)
        s.start_with_windows = self.autostart.isChecked()
        s.notifications = self.notif.currentData() != "off"
        if s.notifications:
            s.notification_style = self.notif.currentData()
        s.tray_icon = self.tray_style.currentData()
        s.check_updates = self.updates.isChecked()
        s.theme = self.theme.currentData()
        s.language = self.lang.currentData()
        s.drive_enabled = self.drive_on.isChecked()
        s.drive_dir = drive_dir
        s.drive_delete_cloud_to_pc = self.drive_del_pc.isChecked()
        s.drive_delete_pc_to_cloud = self.drive_del_cloud.isChecked()
        s.drive_shared_changes = self.drive_shared.isChecked()
        s.drive_folders = self.drive_folders
        s.notes_enabled = self.notes_on.isChecked()
        s.bookmarks_enabled = self.bookmarks_on.isChecked()
        s.bookmarks_dir = self.bookmarks_dir.text().strip() or s.bookmarks_dir
        s.notes_dir = notes_dir
        self.reset_state, self.reset_drive = reset_state, reset_drive
        return True

    def result_settings(self) -> Settings:
        return self.s.copy()


# shared parts of the compact windows (Drive folders, update, Find My) -------------------------
def _number_font(px: float = D.PX["caption"]) -> QFont:
    """Cascadia Mono for counts, sizes, times and versions."""
    from .library_frame import count_font

    f = count_font(QFont())
    f.setPixelSize(round(px))
    return f


def _footer_band(outer: QVBoxLayout) -> QHBoxLayout:
    """The band along the bottom of a compact window (as the deletion question's): a quiet link on
    the left, the answers on the right."""
    foot = QWidget()
    foot.setObjectName("Footer")
    foot.setAttribute(Qt.WA_StyledBackground, True)
    fl = QHBoxLayout(foot)
    fl.setContentsMargins(D.SPACE['xl'], D.SPACE['m'], D.SPACE['xl'], D.SPACE['m'])
    fl.setSpacing(D.SPACE['s'])
    outer.addWidget(foot)
    return fl


def _quiet_button(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setObjectName("Link")
    b.setCursor(Qt.PointingHandCursor)
    # A focus border would take space from the label. Match the glass link rule on solid themes too.
    b.setStyleSheet("QPushButton#Link:focus { border: none; text-decoration: underline; }")
    return b


def _layer(c: dict[str, str]) -> str:
    """A light hover layer over a card (see-through, so it suits the glass and the plain theme)."""
    return D.css_layer('white_20') if QColor(c["bg"]).lightness() < 128 else D.css_layer('black_10')


# iCloud Drive folders -----------------------------------------------------------------
@_own_title()
class DriveFoldersDialog(OwnTitleBar, _Dialog):
    """Tick the iCloud Drive folders to sync. Folders are read from iCloud as they are opened;
    sizes come from the last full Drive read, when there is one.

    As in the 1.1 design: a compact header, the folder tree on a rounded card (sizes in Cascadia
    Mono), and the footer band with Cancel as a quiet link and Save as the main button."""

    GLASS = True
    PATH = Qt.UserRole
    LOADED = Qt.UserRole + 1

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette  # folders read later are drawn in the new colours
        self._tree_style()
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:  # the folders already shown take the new colours too
            it = stack.pop()
            if it.data(0, self.PATH) is not None:
                self._paint_item(it)
            stack.extend(it.child(i) for i in range(it.childCount()))

    def _tree_style(self) -> None:
        self.tree.setStyleSheet(
            f"QTreeView {{ background: transparent; border: none; padding: {D.SPACE['xs']}px; }}"
            f"QTreeView::item {{ padding: {D.METRIC['compact_pad']}px {D.SPACE['xxs']}px; border-radius: {D.RADIUS['control']}px; }}"
            f"QTreeView::item:hover, QTreeView::item:selected {{ background: {_layer(self.c)}; color: {self.c['text']}; }}")

    def _paint_item(self, node) -> None:
        from .theme import service_color

        node.setIcon(0, glyph("folder", service_color(self.c, "folder") or self.c["accent_fg"], D.SPACE['l']))
        node.setForeground(1, QColor(self.c.get("muted2", self.c["muted"])))

    def __init__(self, selection: list[str] | None, palette: dict[str, str], get_api,
                 sizes: dict[str, tuple[int, int]] | None = None) -> None:
        super().__init__(t("Choose iCloud Drive folders – {app}", app=APP_NAME))
        self.c, self.get_api, self.sizes = palette, get_api, sizes or {}
        self.initial = list(selection) if selection is not None else None
        self._items: dict[str, Any] = {}  # path -> DriveItem, for reading deeper levels
        self._incomplete: set[str] = set()  # folders ("" = the top) whose list from iCloud left folders out
        self._noted = False  # the line below the tree says so
        self._tasks: list = []
        self._updating = False
        self.setMinimumWidth(D.METRIC['message'])
        self.resize(*_fit_screen(*D.WINDOW["folders"]))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(D.SPACE['xl'], D.METRIC['mini_action'], D.SPACE['xl'], D.SPACE['l'])
        lay.setSpacing(D.SPACE['xs'])
        outer.addWidget(body, 1)
        lay.addWidget(_label(t("What should be synced?"), "Title"))
        lay.addWidget(_label(t("Checked folders are downloaded and kept in sync. Unchecked folders stay in iCloud, "
                               "untouched. Files directly in iCloud Drive (outside any folder) are always synced."),
                             "Lead", True))
        lay.addSpacing(D.SPACE['m'])
        card = SoftCard()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(D.SPACE['xs'], D.SPACE['xs'], D.SPACE['xs'], D.SPACE['xs'])
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setIconSize(QSize(D.SPACE['l'], D.SPACE['l']))
        self.tree.setFrameShape(QFrame.NoFrame)
        self.tree.setAccessibleName(t("iCloud Drive folders"))
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.itemExpanded.connect(self._expand)
        self.tree.itemChanged.connect(self._changed)
        self._tree_style()
        cl.addWidget(self.tree)
        lay.addWidget(card, 1)
        lay.addSpacing(D.METRIC['inset'])
        info_row = QHBoxLayout()
        self.info = _label(t("Reading your iCloud Drive folders…"), "Muted", True)
        info_row.addWidget(self.info, 1)
        # the top folders couldn't be read: read them again here, not by closing and opening again
        # (design review, finding 21)
        self.retry = QPushButton(t("Try again"))
        self.retry.setCursor(Qt.PointingHandCursor)
        self.retry.clicked.connect(self._retry_top)
        self.retry.hide()
        info_row.addWidget(self.retry, 0, Qt.AlignVCenter)
        lay.addLayout(info_row)
        fl = _footer_band(outer)
        cancel = _quiet_button(t("Cancel"))
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton(t("Save"))
        self.ok.setObjectName("Primary")
        self.ok.setEnabled(False)
        self.ok.clicked.connect(self.accept)
        fl.addWidget(cancel)
        fl.addStretch(1)
        fl.addWidget(self.ok)
        self._load(None)

    # reading -------------------------------------------------------------------------------
    def _state_for(self, path: str):
        if self.initial is None or any(path == s or path.startswith(s + "/") for s in self.initial):
            return Qt.Checked
        if any(s.startswith(path + "/") for s in self.initial):
            return Qt.PartiallyChecked
        return Qt.Unchecked

    def _load(self, parent) -> None:
        from shiboken6 import isValid

        from ..drive_remote import ROOT_ID, DriveItem, ICloudDrive

        api = self.get_api()
        if api is None:
            self.info.setText(t("Sign in first."))
            return
        path = parent.data(0, self.PATH) if parent is not None else ""
        folder = self._items.get(path) or DriveItem("", ROOT_ID, "root", "com.apple.CloudDocs", None, True)

        def fetch():
            drive = ICloudDrive(api)
            listed = drive.walk(folders=[folder])
            if path in drive.unread:
                raise RuntimeError(t("iCloud didn't let Skyfold read this folder."))
            return sorted((it for p, it in listed.items() if it.is_dir and p != path
                           and (p.rsplit("/", 1)[0] if "/" in p else "") == path),
                          key=lambda it: it.path.casefold()), path in drive.incomplete

        def done(answer) -> None:
            if not isValid(self):
                return
            children, incomplete = answer
            self.add_children(parent, children, incomplete=incomplete)

        def fail(msg: str) -> None:
            if not isValid(self):
                return
            if parent is None:
                self.info.setText(t("Couldn't read iCloud Drive: {error}", error=msg))
                self.info.setObjectName("ErrorText")
                self.info.style().unpolish(self.info)
                self.info.style().polish(self.info)
                self.retry.show()
                self.retry.setFocus()
            else:
                self.load_failed(parent, msg)

        self._tasks.append(run_async(fetch, done, fail))

    def _retry_top(self) -> None:
        self.retry.hide()
        self.info.setObjectName("Muted")
        self.info.style().unpolish(self.info)
        self.info.style().polish(self.info)
        self.info.setText(t("Reading your iCloud Drive folders…"))
        self._load(None)

    def load_failed(self, parent, msg: str) -> None:
        """A folder inside couldn't be read: say so in it, and read it again when it is opened again."""
        parent.setData(0, self.LOADED, False)
        if parent.childCount() and parent.child(0).data(0, self.PATH) is None:
            note = parent.child(0)  # (the "Loading…" line)
            note.setText(0, t("Couldn't read this folder. Close and open it again to try again."))
            note.setToolTip(0, plain_tip(msg))
        self.info.setText(t("Couldn't read iCloud Drive: {error}", error=msg))

    def add_children(self, parent, children, incomplete: bool = False) -> None:
        from ..ui_text import count_text, size_text

        self._updating = True
        path = parent.data(0, self.PATH) if parent is not None else ""
        if incomplete:
            self._incomplete.add(path)  # iCloud named fewer folders than it holds: Save never widens here
        else:
            self._incomplete.discard(path)
        if parent is not None:
            parent.takeChildren()
            parent.setData(0, self.LOADED, True)
            inherited = parent.checkState(0)
        else:
            inherited = Qt.PartiallyChecked
        for it in children:
            self._items[it.path] = it
            node = QTreeWidgetItem([it.path.rsplit("/", 1)[-1], ""])
            node.setData(0, self.PATH, it.path)
            node.setData(0, self.LOADED, False)
            node.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            node.setCheckState(0, inherited if inherited != Qt.PartiallyChecked else self._state_for(it.path))
            files, size = self.sizes.get(it.path, (0, 0))
            if files:
                node.setText(1, t("{files} files · {size}", files=count_text(files), size=size_text(size)))
                node.setFont(1, _number_font(D.PX['caption']))
                node.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            self._paint_item(node)
            node.addChild(QTreeWidgetItem([t("Loading…"), ""]))  # makes it expandable
            if parent is not None:
                parent.addChild(node)
            else:
                self.tree.addTopLevelItem(node)
        if parent is not None and inherited == Qt.PartiallyChecked and not incomplete:
            # the earlier choice inside may name folders that no longer exist: show what is real
            # (not from an incomplete list: the folders it left out may be the ones chosen)
            kids = [parent.child(i).checkState(0) for i in range(parent.childCount())]
            if kids and all(k == kids[0] for k in kids):
                parent.setCheckState(0, kids[0])
            elif not kids:
                parent.setCheckState(0, Qt.Unchecked)
        self._updating = False
        if parent is None:
            self.ok.setEnabled(True)
            self.info.setText(t("Open a folder to choose only some of the folders inside it.") if children
                              else t("There are no folders in your iCloud Drive."))
        self._update_ok()

    def _expand(self, item) -> None:
        if not item.data(0, self.LOADED):
            item.setData(0, self.LOADED, True)
            if item.childCount() and item.child(0).data(0, self.PATH) is None:  # (again, after a failed try)
                item.child(0).setText(0, t("Loading…"))
                item.child(0).setToolTip(0, "")
            self._load(item)

    # ticking -------------------------------------------------------------------------------
    def _changed(self, item, column: int) -> None:
        if self._updating or column != 0 or item.data(0, self.PATH) is None:
            return
        self._updating = True
        state = item.checkState(0)
        stack = [item.child(i) for i in range(item.childCount())]
        while stack:  # everything inside follows
            child = stack.pop()
            if child.data(0, self.PATH) is not None:
                child.setCheckState(0, state)
                stack.extend(child.child(i) for i in range(child.childCount()))
        parent = item.parent()
        while parent is not None:  # the folders above show "some"
            kids = [parent.child(i).checkState(0) for i in range(parent.childCount())
                    if parent.child(i).data(0, self.PATH) is not None]
            state = kids[0] if kids and all(k == kids[0] for k in kids) else Qt.PartiallyChecked
            path = parent.data(0, self.PATH)
            if path in self._incomplete and state != self._unseen_state(path):
                state = Qt.PartiallyChecked  # the folders the list left out are set otherwise
            parent.setCheckState(0, state)
            parent = parent.parent()
        self._updating = False
        self._update_ok()

    # an incomplete list ----------------------------------------------------------------------
    # When iCloud names fewer folders than a folder holds, the folders left out keep their current
    # setting: Save never adds one (never "all folders, also future ones"), and drops one only with
    # the whole folder around it.
    def _covered(self, path: str) -> bool:
        """Is everything in this folder synced now (so also the folders the list left out)?"""
        if self.initial is None:
            return True
        return bool(path) and any(path == s or path.startswith(s + "/") for s in self.initial)

    def _tops(self) -> list:
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def _unseen_state(self, path: str):
        """How the folders inside path that the list left out are set now."""
        if self._covered(path):
            return Qt.Checked
        return Qt.PartiallyChecked if any(s.startswith(path + "/") for s in self.initial or []) else Qt.Unchecked

    def _drops_unseen(self) -> bool:
        """Would saving now leave out folders that the incomplete list didn't show (and that are synced
        now)? A list of chosen folders can't say "all of it except this one"."""
        for path in self._incomplete:
            if not self._covered(path):
                continue
            if path == "":
                if not all(it.checkState(0) == Qt.Checked for it in self._tops()):
                    return True
                continue
            node = self._node(path)  # (unticked as a whole: all of it goes, which a list can say)
            if node is not None and node.checkState(0) == Qt.PartiallyChecked:
                return True
        return False

    def _node(self, path: str):
        stack = self._tops()
        while stack:
            it = stack.pop()
            if it.data(0, self.PATH) == path:
                return it
            stack.extend(it.child(i) for i in range(it.childCount()))
        return None

    def _update_ok(self) -> None:
        if not self._incomplete:  # (Save is enabled once the first list is in; a complete list never stops it)
            if self._noted:  # a folder read again, completely this time
                self._noted = False
                self.ok.setEnabled(True)
                self.info.setText(t("Open a folder to choose only some of the folders inside it."))
            return
        self._noted = True
        stuck = self._drops_unseen()
        self.ok.setEnabled(not stuck)
        self.info.setText(t("iCloud didn't list every folder, so this choice can't be saved now: it would leave out "
                            "folders that aren't shown. Try again later.") if stuck else
                          t("iCloud didn't list every folder. Folders that aren't shown keep their current setting."))

    def selection(self) -> list[str] | None:
        """None when every folder is checked (= all of iCloud Drive, including future folders)."""
        tops = self._tops()
        if not tops:
            return self.initial  # nothing to choose from: keep what was set
        partial_root = "" in self._incomplete
        if all(it.checkState(0) == Qt.Checked for it in tops) and (not partial_root or self.initial is None):
            return None
        out: list[str] = []

        def shown_below(it) -> list[str]:
            return [it.child(i).data(0, self.PATH) for i in range(it.childCount())
                    if it.child(i).data(0, self.PATH) is not None]

        def unseen(path: str, shown: list[str]) -> list[str]:
            """The earlier choices inside path that the (incomplete) list didn't show."""
            return [s for s in (self.initial or []) if (s.startswith(path + "/") if path else True)
                    and not any(s == k or s.startswith(k + "/") for k in shown)]

        def visit(it) -> None:
            path, state = it.data(0, self.PATH), it.checkState(0)
            if path is None:
                return
            if path in self._incomplete:  # its list left folders out
                if state == Qt.Unchecked:
                    return  # unticked as a whole
                if state == Qt.Checked and self._covered(path):
                    out.append(path)  # as it was: all of it
                    return
                for i in range(it.childCount()):  # never more than the folders shown and chosen
                    visit(it.child(i))
                out.extend(unseen(path, shown_below(it)))
                return
            if state == Qt.Unchecked:
                return
            if state == Qt.Checked:
                out.append(path)
            elif it.childCount() and it.child(0).data(0, self.PATH) is not None:
                for i in range(it.childCount()):
                    visit(it.child(i))
            else:  # "some" inside a folder that wasn't opened: keep the earlier choice there
                out.extend(s for s in (self.initial or []) if s.startswith(path + "/"))

        try:
            for it in tops:
                visit(it)
        finally:
            # The recursive closure holds itself and the dialog. Break the cycle here
            # so a later garbage collection on a Drive worker cannot destroy widgets.
            del visit
        if partial_root:
            out.extend(unseen("", [it.data(0, self.PATH) for it in tops]))
        return list(dict.fromkeys(out))


# pending deletions ------------------------------------------------------------------
def _room_for(window: QWidget) -> int:
    """The tallest the inside of a window can be on its screen (above the taskbar, below the title bar)."""
    from PySide6.QtGui import QGuiApplication

    screen = window.screen() or QGuiApplication.primaryScreen()
    if screen is None:
        return 1 << 20
    title = window.frameGeometry().height() - window.height() if window.isVisible() else 0
    return screen.availableGeometry().height() - max(title, 32)


class _FitScroll(QScrollArea):
    """Scrolls its content only when the window can't be tall enough for it: it asks for the whole
    height of the content (at its width), and can give way to a small part of it."""

    LEAST = D.COMPONENT["least"]

    def __init__(self, content: QWidget) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.setWidget(content)
        self.viewport().setAutoFillBackground(False)
        content.setAutoFillBackground(False)

    # (Qt may still ask while the window is being taken down, when the content is already gone)
    def _content_height(self) -> int:
        w = self.widget()
        if w is None:
            return 0
        lay = w.layout()
        width = self.viewport().width() if self.isVisible() else w.sizeHint().width()
        if lay is not None and lay.hasHeightForWidth():
            return lay.totalHeightForWidth(max(width, 1))
        return w.sizeHint().height()

    def sizeHint(self) -> QSize:  # noqa: N802
        w = self.widget()
        return super().sizeHint() if w is None else QSize(w.sizeHint().width(), self._content_height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(super().minimumSizeHint().width(), min(self.LEAST, self._content_height()))


@_own_title()
class PendingDialog(OwnTitleBar, _Dialog):
    """The deletion question, compact as in the 1.1 design: what was deleted where (as a title), a
    short explanation, the photos themselves in a small strip (or the first names), the whole list
    on request, and the two answers. Keeping is the highlighted answer: the safe one."""

    GLASS = True

    decided = Signal(str, list)  # "approve"|"reject", ids
    STRIP = D.COMPONENT["strip"]

    def __init__(self, pending, palette: dict[str, str], root: Path | None = None, limit: int | None = None) -> None:
        super().__init__(t("Confirm deletion – {app}", app=APP_NAME))
        self.c, self.root, self.limit = palette, root, limit
        self.setMinimumWidth(D.METRIC['folder_dialog'])
        self.resize(*_fit_screen(*D.WINDOW["message"]))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(D.SPACE['xl'], D.METRIC['mini_action'], D.SPACE['xl'], D.METRIC['lead'])
        lay.setSpacing(0)
        outer.addWidget(body, 1)
        self._icon = QLabel()  # (kept for apply_palette; the title says it all)
        self._thumbs = None
        self._counts: dict[str, SimpleNamespace] = {}  # a picture's path -> its question's names and "+N"
        self._strips: dict[str, QLabel] = {}
        self._one = bool(pending.to_pc) != bool(pending.to_cloud)  # one question: answers in the footer
        self._answers = QHBoxLayout()
        self._answers.setSpacing(D.SPACE['s'])

        drive = getattr(pending, "service", "photos") == "drive"
        if pending.to_pc:
            self._section(lay, pending, pending.to_pc,
                          t("{n} files or folders were deleted in iCloud Drive",
                            n=getattr(pending, "files_to_pc", 0) or len(pending.to_pc)) if drive
                          else t("{n} photos were deleted in iCloud", n=len(pending.to_pc)),
                          t("Delete them on this PC too? They go to the Recycle Bin, where they can be restored."),
                          t("Delete on this PC too"), t("Keep on this PC"), pictures=not drive)
        if pending.to_cloud:
            self._section(lay, pending, pending.to_cloud,
                          t("{n} files or folders were deleted on this PC",
                            n=getattr(pending, "files_to_cloud", 0) or len(pending.to_cloud)) if drive
                          else t("{n} photos were deleted on this PC", n=len(pending.to_cloud)),
                          t("Delete them in iCloud too? In folders others share with you, files are deleted "
                            "for everyone and do not go to your Recently Deleted.") if drive
                          else t("Delete them in iCloud too? They go to Recently Deleted, where they stay for 30 days."),
                          t("Delete in iCloud too"), t("Bring them back to this PC"), pictures=False)

        # the footer band, as in the design: "Decide later" quietly on the left
        foot = QWidget()
        foot.setObjectName("Footer")
        foot.setAttribute(Qt.WA_StyledBackground, True)
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(D.SPACE['xl'], D.SPACE['m'], D.SPACE['xl'], D.SPACE['m'])
        later = QPushButton(t("Decide later"))
        later.setObjectName("Link")
        later.setCursor(Qt.PointingHandCursor)
        later.clicked.connect(self.reject)
        fl.addWidget(later)
        fl.addStretch(1)
        fl.addLayout(self._answers)
        outer.addWidget(foot)
        # never narrower than its answers (German ones are longer), up to the screen
        foot.ensurePolished()
        for b in foot.findChildren(QPushButton):
            b.ensurePolished()
        screen = self.screen() or QApplication.primaryScreen()
        room = screen.availableGeometry().width() - 32 if screen is not None else 10_000
        self.setMinimumWidth(max(self.minimumWidth(), min(foot.sizeHint().width(), room)))
        self.adjustSize()
        self._fit(shrink=True)
        self._step_mode()

    def _fit(self, shrink: bool = False) -> None:
        """Tall enough for the wrapped lines at this width, measured with the real fonts, but never
        taller than the screen: then the text and lists scroll and the answers stay in view."""
        for w in self.findChildren(QWidget):
            w.ensurePolished()
        # a list just shown or hidden: the layouts inside the scroll areas measure it now, not at the
        # next event (their old size made the window stay as it was and the list stay out of view)
        for s in self.findChildren(_FitScroll):
            inner = s.widget().layout()
            if inner is not None:
                for w in s.widget().findChildren(QWidget):
                    if w.layout() is not None:
                        w.layout().invalidate()
                inner.invalidate()
                inner.activate()
            s.updateGeometry()
        lay = self.layout()
        lay.invalidate()
        lay.activate()
        room = _room_for(self)
        self.setMaximumHeight(max(room, self.minimumSizeHint().height()))
        need = lay.totalHeightForWidth(self.width()) if lay.hasHeightForWidth() else lay.sizeHint().height()
        need = min(need, self.maximumHeight())
        if need > self.height() or (shrink and need < self.height()):
            self.resize(self.width(), need)
        if self.isVisible():  # a few pixels the estimate missed: grown by, not scrolled, while there is room
            lay.activate()
            hidden = max((s.verticalScrollBar().maximum() for s in self.findChildren(_FitScroll) if s.isVisible()),
                         default=0)
            if hidden and self.height() < room:
                self.resize(self.width(), min(room, self.height() + hidden))
        if self.isVisible():  # a taller window may now reach below the screen: move it up
            screen = self.screen()
            if screen is not None:
                avail, frame = screen.availableGeometry(), self.frameGeometry()
                if frame.bottom() > avail.bottom():
                    self.move(self.x(), max(avail.top(), self.y() - (frame.bottom() - avail.bottom())))

    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        self._fit()

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette

    def _section(self, lay, pending, ids, title, question, yes, no, pictures: bool) -> None:
        holder = QWidget()
        hold = QVBoxLayout(holder)
        hold.setContentsMargins(0, 0, 0, 0)
        hold.setSpacing(0)
        lay.addWidget(holder, 1)
        lay = hold
        self._holders = getattr(self, "_holders", []) + [holder]
        self._titles = getattr(self, "_titles", [])
        if getattr(self, "_sections", 0):  # a second question: set it clearly apart from the first
            lay.addSpacing(D.METRIC['lead'])
            sep = QFrame()
            sep.setObjectName("Sep")
            sep.setProperty("between", True)
            lay.addWidget(sep)
            lay.addSpacing(D.SPACE['l'])
        self._sections = getattr(self, "_sections", 0) + 1
        # what the question is about scrolls when the screen is short; the answers stay in view
        outer_lay, content = lay, QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(D.SPACE['s'])
        head = _label(title, "Title", True)
        head.setProperty("plain", title)
        self._titles.append(head)
        lay.addWidget(head)
        why = t("More than your limit ({n}) at once, so Skyfold asks first.", n=self.limit) if self.limit else \
            t("More than your limit at once, so Skyfold asks first.")
        lay.addWidget(_label(why + " " + question, "Lead", True))

        names = [pending.names.get(i, i) for i in ids]
        shown = False
        if pictures and self.root is not None:
            from .panel_parts import Thumbs

            strip = QHBoxLayout()
            strip.setContentsMargins(0, D.METRIC['inset'], 0, D.SPACE['xxs'])
            strip.setSpacing(D.SPACE['xs'])
            if self._thumbs is None:
                self._thumbs = Thumbs(self)
                self._thumbs.ready.connect(self._shot_ready)
            for name in names[:self.STRIP]:
                path = str(Path(self.root) / name)
                if not Thumbs.wanted(path):
                    continue
                shot = QLabel()
                shot.setFixedSize(D.METRIC['media'], D.METRIC['media'])
                shot.setToolTip(plain_tip(name))
                shot.hide()  # shown once its picture is read
                strip.addWidget(shot)
                self._strips[path] = shot
                self._thumbs.request(path)
                shown = True
            more = _label("", "Mono")
            more.hide()
            strip.addWidget(more, 0, Qt.AlignVCenter)
            strip.addStretch(1)
            if shown:
                lay.addLayout(strip)
        # Files, photos no longer on this PC, and until the first picture is really there: the first names.
        first = names[:3]
        text = "\n".join(first) + ("\n" + t("… and {n} more", n=len(names) - 3) if len(names) > 3 else "")
        said = _label(text, "Mono", True)
        lay.addWidget(said)
        if shown:
            count = SimpleNamespace(total=len(names), arrived=0, more=more, said=said)
            for name in names[:self.STRIP]:
                self._counts[str(Path(self.root) / name)] = count

        # the whole list, on request: every item the answer covers (a list view holds thousands)
        lst = QListWidget()
        lst.setUniformItemSizes(True)
        lst.addItems(names)
        lst.setTextElideMode(Qt.ElideMiddle)
        lst.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lst.setMinimumHeight(D.METRIC['column'])
        # The global help handler offers the full name only when this list elides it.
        lst.setProperty("tipForClippedItems", True)
        lst.hide()
        toggle = QPushButton(t("Show the list"))
        toggle.setObjectName("Link")
        toggle.setCursor(Qt.PointingHandCursor)

        def flip() -> None:
            lst.setVisible(not lst.isVisible())
            toggle.setText(t("Hide the list") if lst.isVisible() else t("Show the list"))
            self._fit(shrink=True)

            def settle() -> None:  # once Qt has laid the list out: measure again, then show it
                self._fit(shrink=True)
                if lst.isVisible():  # (where the window can't grow enough, the text scrolls to the list)
                    area = next((a for a in self.findChildren(_FitScroll) if a.isAncestorOf(lst)), None)
                    if area is not None:
                        area.ensureWidgetVisible(lst, 0, 0)

            QTimer.singleShot(0, self, settle)

        toggle.clicked.connect(flip)
        lay.addWidget(toggle, 0, Qt.AlignLeft)
        lay.addWidget(lst, 1)
        area = _FitScroll(content)
        area.setAccessibleName(title)
        outer_lay.addWidget(area, 1)

        row = self._answers if self._one else QHBoxLayout()
        row.setSpacing(D.SPACE['s'])  # (the two answers never touch)
        if not self._one:
            row.setContentsMargins(0, D.METRIC['glyph'], 0, 0)
        b_no = QPushButton(no)
        b_yes = QPushButton(yes)
        b_yes.setObjectName("Danger")
        b_no.setObjectName("Primary")  # keeping: the safe answer is the highlighted one
        # after an answer: which one was sent, in words (both buttons said "Done" before, whichever was
        # pressed; design review, finding 24)
        sent = _label("", "Muted", True)
        sent.hide()
        self._open_sections = getattr(self, "_open_sections", 0) + 1
        b_no.clicked.connect(lambda: self._decide("reject", ids, (b_no, b_yes), sent, no))
        b_yes.clicked.connect(lambda: self._decide("approve", ids, (b_no, b_yes), sent, yes))
        if not self._one:
            row.addStretch(1)
        row.addWidget(sent, 0, Qt.AlignVCenter)
        row.addWidget(b_yes)
        row.addWidget(b_no)
        if not self._one:
            outer_lay.addLayout(row)

    def _shot_ready(self, path: str, img) -> None:
        shot = self._strips.get(path)
        if shot is None or img.isNull():
            return
        from .panel_parts import rounded

        shot.setPixmap(rounded(img, 56, 6, max(1.0, self.devicePixelRatioF())))
        shot.show()
        count = self._counts.pop(path, None)
        if count is not None:
            count.arrived += 1
            count.said.hide()  # the pictures say it now
            count.more.setText("+" + str(count.total - count.arrived))
            count.more.setVisible(count.total > count.arrived)
        self._fit()  # (the strip appears after the window opened: room for it)
        # Once more when Qt has laid the pictures out: measured too early, "Show the list" stayed hidden.
        if not getattr(self, "_refit", False):
            self._refit = True

            def again() -> None:
                self._refit = False
                self._fit()

            QTimer.singleShot(0, self, again)

    def _decide(self, decision: str, ids: list, buttons: tuple = (), sent: QLabel | None = None,
                answer: str = "") -> None:
        self.decided.emit(decision, list(ids))
        for b in buttons:
            b.setEnabled(False)
            if sent is not None:
                b.hide()
        if sent is not None:
            sent.setText(t("Answer sent: {answer}", answer=answer))
            sent.setAccessibleName(sent.text())
            sent.show()
        elif buttons:
            buttons[0].setText(t("Done"))
        self._open_sections = getattr(self, "_open_sections", 1) - 1
        if self._open_sections <= 0:
            self.accept()
        elif getattr(self, "_stepping", False):
            self._next_step()

    def _step_mode(self) -> None:
        """Two questions on a screen too short for both (1366x768 at 200 %): one at a time, "1 of 2" and
        "2 of 2", each with its answers and Decide later in view (design review, finding 3)."""
        holders = getattr(self, "_holders", [])
        if len(holders) != 2 or self._one:
            return
        self.layout().activate()
        if self.minimumSizeHint().height() <= _room_for(self):
            return
        self._stepping = True
        for n, head in enumerate(self._titles, 1):
            head.setText(t("{n} of {total}", n=n, total=2) + " · " + head.property("plain"))
        for sep in holders[1].findChildren(QFrame):
            if sep.property("between"):
                sep.hide()
        holders[1].hide()
        self._fit(shrink=True)

    def _next_step(self) -> None:
        self._holders[0].hide()
        self._holders[1].show()
        self._fit(shrink=True)
        first = next((b for b in self._holders[1].findChildren(QPushButton) if b.objectName() == "Primary"), None)
        if first is not None:
            first.setFocus()


# first run: where should the gallery live? -------------------------------------------
class LayoutPicture(QWidget):
    """A tiny drawing of how the photos folder will look: grey lines for photos, accent lines for
    folders, indented as in File Explorer."""

    LINES = {"flat": [("", 0, 0.78), ("", 0, 0.62), ("", 0, 0.70)],
             "year": [("f", 0, 0.32), ("", 10, 0.62), ("", 10, 0.70)],
             "year_month": [("f", 0, 0.32), ("f2", 10, 0.30), ("", 20, 0.66)]}

    def __init__(self, key: str, palette: dict[str, str]) -> None:
        super().__init__()
        self.key, self.c = key, palette
        self.setFixedHeight(D.METRIC['caption_hit'])
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.c["tile"]))
        p.drawRoundedRect(r, D.RADIUS['control'], D.RADIUS['control'])
        y = 10.0
        for kind, indent, frac in self.LINES.get(self.key, self.LINES["flat"]):
            if kind:
                col = QColor(self.c["accent"])
                if kind == "f2":
                    col.setAlphaF(0.55)
            else:
                col = QColor(self.c["muted2"] if "muted2" in self.c else self.c["muted"])
                col.setAlphaF(0.55)
            p.setBrush(col)
            x = 12 + indent
            p.drawRoundedRect(QRectF(x, y, (r.width() - 24) * frac, D.METRIC["compact_pad"]),
                              D.QT["curves"]["meter"], D.QT["curves"]["meter"])
            y += 10


class LayoutOption(QFrame):
    """A selectable card: a little picture of the folder layout, its name and an example path."""

    clicked = Signal()

    def __init__(self, title: str, example: str, key: str = "flat", palette: dict[str, str] | None = None) -> None:
        super().__init__()
        self.setObjectName("Option")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)  # Tab reaches it; Space or Enter chooses it
        _as_control(self, "radio")  # a screen reader hears a radio button, and whether it is the chosen one
        self.setAccessibleName(f"{title}: {example}")
        col = QVBoxLayout(self)
        col.setContentsMargins(D.SPACE['m'], D.SPACE['m'], D.SPACE['m'], D.SPACE['m'])
        col.setSpacing(D.SPACE['xs'])
        from .theme import palette as _palette

        self.picture = LayoutPicture(key, palette or _palette("system"))
        col.addWidget(self.picture)
        col.addSpacing(D.METRIC['inset'])
        name = _label(title, "OptionTitle", True)
        col.addWidget(name)
        ex = _label(example, "Mono")
        col.addWidget(ex)
        self.dot = QLabel()  # (kept for older callers; the card's border shows the choice)
        self.dot.hide()
        self.set_selected(False)

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.picture.c = palette
        self.picture.update()

    def set_selected(self, on: bool) -> None:
        was = bool(self.property("selected"))
        self.setProperty("selected", on)
        self.dot.setObjectName("DotOn" if on else "DotOff")
        for w in (self, self.dot):
            w.style().unpolish(w)
            w.style().polish(w)
        if was != on:
            _checked_changed(self)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        self.clicked.emit()
        super().mousePressEvent(e)

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit()
            return
        super().keyPressEvent(e)


class StepDots(QWidget):
    """Where you are in first run: three short bars, the steps done and the current one in the accent."""

    def __init__(self, palette: dict[str, str], steps: int = 3, current: int = 0) -> None:
        super().__init__()
        self.c, self.steps, self.current = palette, steps, current
        self.setFixedSize(steps * 22 + (steps - 1) * 6, D.SPACE['xs'])
        self.setAccessibleName(t("Step {n} of {total}", n=current + 1, total=steps))

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        self.update()

    def set_current(self, n: int) -> None:
        self.current = n
        self.setAccessibleName(t("Step {n} of {total}", n=n + 1, total=self.steps))
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        for i in range(self.steps):
            p.setBrush(QColor(self.c["accent"] if i <= self.current else self.c["track"]))
            p.drawRoundedRect(QRectF(i * 28, 0, 22, 4), D.RADIUS['progress'], D.RADIUS['progress'])


class Hero(QWidget):
    """The top of first run and signing in: the app's mark, a large title, one line about it and the
    step bars, over a soft glow of the accent. On a short screen the large mark steps aside (the title
    bar already shows it) and the gaps shrink, so the title and the form keep their room (design review,
    finding 8: at 1366x768 and 200 % the mark covered the title)."""

    SHORT = D.COMPONENT["short"]  # a work area lower than this (logical px): the compact top

    def __init__(self, palette: dict[str, str], step: int) -> None:
        super().__init__()
        self.c = palette
        lay = QVBoxLayout(self)
        lay.setSpacing(0)
        logo = _logo(50)
        logo.setFixedSize(D.METRIC['large_media'], D.METRIC['large_media'])
        logo.setAlignment(Qt.AlignCenter)
        logo.setObjectName("HeroLogo")
        self.logo = logo
        lay.addWidget(logo, 0, Qt.AlignHCenter)
        self._logo_gap = QWidget()
        self._logo_gap.setFixedHeight(tokens.SPACE["l"])
        lay.addWidget(self._logo_gap)
        self.title = _label("", "HeroBig", True)
        self.title.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.title)
        lay.addSpacing(D.METRIC['inset'])
        self.text = _label("", "Lead", True)
        self.text.setAlignment(Qt.AlignCenter)
        self.text.setContentsMargins(D.SPACE['xl'], 0, D.SPACE['xl'], 0)
        lay.addWidget(self.text)
        lay.addSpacing(D.SPACE['l'])
        self.dots = StepDots(palette, 3, step)
        lay.addWidget(self.dots, 0, Qt.AlignHCenter)
        self.set_compact(self._short_screen())

    @classmethod
    def _short_screen(cls) -> bool:
        from PySide6.QtGui import QGuiApplication

        screen = QGuiApplication.primaryScreen()
        return screen is not None and screen.availableGeometry().height() < cls.SHORT

    def set_compact(self, on: bool) -> None:
        self.compact = on
        self.logo.setVisible(not on)
        self._logo_gap.setVisible(not on)
        sp = tokens.SPACE
        if on:
            self.layout().setContentsMargins(sp["xl"], sp["m"], sp["xl"], sp["s"])
        else:
            self.layout().setContentsMargins(D.METRIC['tab'], D.METRIC['list_row'], D.METRIC['tab'], D.METRIC['glyph'])

    def set_text(self, title: str, text: str, step: int) -> None:
        self.title.setText(title)
        self.text.setText(text)
        self.dots.set_current(step)

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        from PySide6.QtGui import QRadialGradient

        p = QPainter(self)
        g = QRadialGradient(self.width() / 2, 0, max(self.width() * 0.6, 1))
        glow = QColor(self.c["accent"])
        glow.setAlphaF(0.16)
        g.setColorAt(0, glow)
        glow.setAlphaF(0.0)
        g.setColorAt(0.7, glow)
        p.fillRect(self.rect(), g)


@_own_title()
class FolderSetupDialog(OwnTitleBar, _Dialog):
    """First run, as in the 1.1 design: step 1 where the photos go (the folder and its layout as three
    pictures), step 2 the plain-language agreement; signing in is step 3, in its own window."""

    GLASS = True

    def __init__(self, current: str, palette: dict[str, str]) -> None:
        super().__init__(t("Welcome – {app}", app=APP_NAME))
        self.c = palette
        self.setFixedWidth(_fit_screen(D.WINDOW["setup_width"], 0)[0])
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.hero = Hero(palette, 0)
        outer.addWidget(self.hero)
        # the steps scroll when the screen is small; the buttons always stay visible
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFocusPolicy(Qt.NoFocus)  # (no empty Tab stop)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._steps_scroll = scroll
        self.steps = QStackedWidget()
        body = QWidget()
        body.setObjectName("Root")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(D.METRIC['tab'], D.METRIC['inset'], D.METRIC['tab'], D.METRIC['icon'])
        bl.addWidget(self.steps)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        self._body = body

        # step 1: the folder and its layout
        one = QWidget()
        lay = QVBoxLayout(one)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(D.SPACE['s'])
        row = QHBoxLayout()
        row.setSpacing(D.SPACE['s'])
        self.path = _IconField(current or default_photos_dir())
        self.path.setObjectName("PathField")
        self.path.setAccessibleName(t("Photos folder"))
        from .theme import service_color

        self.path.addAction(glyph("folder", service_color(palette, "photo") or palette["accent"], D.SPACE['l']),
                            QLineEdit.LeadingPosition)
        self.path.textChanged.connect(self._validate)
        browse = QPushButton(t("Browse…"))
        browse.setCursor(Qt.PointingHandCursor)
        browse.clicked.connect(self._browse)
        row.addWidget(self.path, 1)
        row.addWidget(browse)
        lay.addLayout(row)
        self.msg = _label("", None, True)
        self.msg.hide()
        lay.addWidget(self.msg)
        lay.addSpacing(D.SPACE['s'])
        lay.addWidget(_label(t("Layout"), "ListHead"))
        self.layout_choice = "flat"
        self.options: dict[str, LayoutOption] = {}
        examples = {
            "flat": (t("One folder"), "IMG_4411.HEIC"),
            "year": (t("By year"), "2025\\IMG_4411.HEIC"),
            "year_month": (t("By year and month"), "2025\\11\\IMG_4411.HEIC"),
        }
        group = _Group()  # the three cards are one choice: a radio group for screen readers
        _as_control(group, "group")
        group.setAccessibleName(t("Layout"))
        cards = QHBoxLayout(group)
        cards.setContentsMargins(0, 0, 0, 0)
        cards.setSpacing(D.SPACE['s'])
        for key, (title, example) in examples.items():
            opt = LayoutOption(title, example, key, palette)
            opt.clicked.connect(lambda k=key: self._pick_layout(k))
            self.options[key] = opt
            cards.addWidget(opt, 1)
        lay.addWidget(group)
        self.layout_group = group
        self._pick_layout("flat")
        lay.addWidget(_label(t("An empty folder works best. Folder and layout can be changed later in Settings."),
                             "Hint", True))
        lay.addStretch(1)
        self.steps.addWidget(one)

        # step 2: before you start
        two = QWidget()
        lay2 = QVBoxLayout(two)
        lay2.setContentsMargins(0, 0, 0, 0)
        lay2.setSpacing(D.SPACE['s'])
        warn = SoftCard()
        warn.setObjectName("SetCard")
        wl = QHBoxLayout(warn)
        wl.setContentsMargins(D.SPACE['l'], D.METRIC['glyph'], D.SPACE['l'], D.SPACE['l'])
        wl.setSpacing(D.METRIC['glyph'])
        from .glow import GlowTile

        wl.addWidget(GlowTile("shield", palette, palette["warn"], size=D.SIZE["icon_button"], icon=D.METRIC["tab_glyph"]), 0, Qt.AlignTop)
        wl.addWidget(_label(
            t("Skyfold is free software without any warranty (GNU GPL v3). You use it at your own risk, and its "
              "authors are not liable for lost or changed files. Keep your own backup of anything important."),
            "Lead", True), 1)
        lay2.addWidget(warn)
        agree_card = SoftCard()
        agree_card.setObjectName("SetCard")
        al = QHBoxLayout(agree_card)
        al.setContentsMargins(D.SPACE['m'], D.SPACE['s'], D.SPACE['l'], D.SPACE['s'])
        self.agree = Toggle(t("I understand and accept this"), palette)
        self.agree.setCursor(Qt.PointingHandCursor)
        self.agree.toggled.connect(lambda _on: self._validate())
        al.addWidget(self.agree)
        lay2.addWidget(agree_card)
        lay2.addStretch(1)
        self.steps.addWidget(two)

        # the footer band: a quiet Later / Back on the left, Continue on the right
        foot = QWidget()
        foot.setObjectName("Footer")
        foot.setAttribute(Qt.WA_StyledBackground, True)
        btns = QHBoxLayout(foot)
        btns.setContentsMargins(D.METRIC['tab'], D.METRIC['glyph'], D.METRIC['tab'], D.METRIC['glyph'])
        self.back = QPushButton(t("Later"))
        self.back.setObjectName("Link")
        self.back.setCursor(Qt.PointingHandCursor)
        self.back.clicked.connect(self._back)
        self.ok = QPushButton(t("Continue"))
        self.ok.setObjectName("Primary")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._next)
        btns.addWidget(self.back)
        btns.addStretch(1)
        btns.addWidget(self.ok)
        outer.addWidget(foot)
        self._show_step(0)

    def _show_step(self, n: int) -> None:
        self.steps.setCurrentIndex(n)
        if n == 0:
            self.hero.set_text(t("Where should your photos go?"),
                               t("Choose a folder on a drive with enough space. Skyfold keeps it in step with iCloud."), 0)
            self.back.setText(t("Later"))
        else:
            self.hero.set_text(t("Before you start"), t("Skyfold syncs both ways, deletions included."), 1)
            self.back.setText(t("Back"))
        if self.agree.parentWidget() is self.back.parentWidget():
            self.agree.setVisible(n == 1)
        self._steps_scroll.verticalScrollBar().setValue(0)
        if n == 1 and self.agree.parentWidget() is not self.back.parentWidget():
            self._steps_scroll.ensureWidgetVisible(self.agree, 0, D.SPACE["s"])
        self._validate()

    def _back(self) -> None:
        if self.steps.currentIndex() == 0:
            self.reject()
        else:
            self._show_step(0)

    def _next(self) -> None:
        if self.steps.currentIndex() == 0:
            error, _warning = check_photos_dir(self.path.text())
            if error is None:
                self._show_step(1)
            return
        self._accept()

    def _fit(self) -> None:
        # Called by _own_title after the caption is in the layout. Ask for the height
        # at the actual width, including wrapped hints in either language.
        self.ensurePolished()
        self._body.adjustSize()  # Activate both stacked page layouts before measuring wrapped text.
        foot = self.back.parentWidget()
        chrome = self.title_bar.height() + foot.sizeHint().height()
        margins = self._body.layout().contentsMargins()
        body = max(self._body.heightForWidth(self.width()),
                   self.steps.sizeHint().height() + margins.top() + margins.bottom())
        want = chrome + self.hero.heightForWidth(self.width()) + body
        self.setFixedHeight(_fit_screen(0, want)[1])

        # On a short display keep consent beside Continue instead of below the fold.
        # The warning stays at the top and can still be scrolled independently.
        card = self.agree.parentWidget()
        if card is foot:
            return
        available = self.height() - chrome - self.hero.heightForWidth(self.width())
        need = foot.sizeHint().width() + self.agree.sizeHint().width() + D.SPACE["xl"]
        if available < self.steps.widget(1).sizeHint().height() and need <= self.width():
            card.hide()
            foot.layout().insertWidget(1, self.agree, 0, Qt.AlignVCenter)
            foot.layout().insertStretch(1, 1)
            self.agree.setVisible(self.steps.currentIndex() == 1)
            QWidget.setTabOrder(self.agree, self.ok)

    @classmethod
    def usual_size(cls, palette: dict[str, str]) -> QSize:
        """The window's size with nothing to say about the folder: signing in opens just as large."""
        import shiboken6

        dlg = cls("", palette)
        dlg.msg.hide()
        dlg._had_msg = False
        dlg._fit()
        size = dlg.size()
        shiboken6.delete(dlg)  # (never shown; not left among the app's windows)
        return size

    def chosen_path(self) -> str:
        return str(Path(self.path.text().strip()).expanduser())

    def chosen_layout(self) -> str:
        return self.layout_choice

    def _pick_layout(self, key: str) -> None:
        self.layout_choice = key
        for k, opt in self.options.items():
            opt.set_selected(k == key)

    def _browse(self) -> None:
        start = self.path.text() if Path(self.path.text()).exists() else str(Path.home() / "Pictures")
        d = QFileDialog.getExistingDirectory(self, t("Choose a folder for photos"), start)
        if d:
            self.path.setText(str(Path(d)))

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        key = getattr(self, "_msg_key", None)
        if key:
            self.msg.setStyleSheet(f"color: {palette[key]};")

    def _validate(self) -> bool:
        error, warning = check_photos_dir(self.path.text())
        text = error or warning or ""
        self._msg_key = "err_text" if error else "warn_text"
        self.msg.setStyleSheet(f"color: {self.c[self._msg_key]};")
        self.msg.setText(text)
        self.msg.setVisible(bool(text))
        on_agreement = getattr(self, "steps", None) is not None and self.steps.currentIndex() == 1
        self.ok.setEnabled(error is None and (self.agree.isChecked() or not on_agreement))
        if bool(text) != getattr(self, "_had_msg", False):
            self._had_msg = bool(text)
            if self.title_bar is not None:
                self._fit()
        return error is None and self.agree.isChecked()

    def _accept(self) -> None:
        if not self._validate():
            return
        p = Path(self.chosen_path())
        try:
            p.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._msg_key = "err_text"
            self.msg.setStyleSheet(f"color: {self.c['err_text']};")
            self.msg.setText(t("Can't create the folder: {error}", error=exc))
            self.msg.show()
            return
        self.accept()


# Find My ------------------------------------------------------------------------------------
class DeviceRow(SoftCard):
    """One device as a row: its icon, the name, the battery and when it was located on a quieter line,
    and its two actions as small buttons."""

    def __init__(self, dev, palette: dict[str, str], get_api) -> None:
        super().__init__(bare=True)
        from .panel_parts import TintTile

        self.setObjectName("Device")
        self.setMinimumHeight(D.METRIC['preview'])
        self.dev, self.c, self.get_api = dev, palette, get_api
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, D.SPACE['m'], 0, D.SPACE['m'])
        lay.setSpacing(D.SPACE['s'])
        self._tile = TintTile(36, 9)
        tl = QVBoxLayout(self._tile)
        tl.setContentsMargins(0, 0, 0, 0)
        icon = QLabel()
        icon.setAlignment(Qt.AlignCenter)
        tl.addWidget(icon)
        self._icon = icon
        col = QVBoxLayout()
        col.setSpacing(D.METRIC['hairline'])
        name = _label(dev.name, "SetTitle", True)
        name.setTextFormat(Qt.PlainText)  # (names come from iCloud: never read as markup)
        plain, rich = self._details(dev)
        detail = _label(rich, "SetSub", True)
        detail.setTextFormat(Qt.RichText)
        detail.setTextInteractionFlags(Qt.NoTextInteraction)
        col.addWidget(name)
        col.addWidget(detail)
        lay.addWidget(self._tile, 0, Qt.AlignVCenter)
        lay.addLayout(col, 1)
        self.setAccessibleName(f"{dev.name}, {plain}")
        self.map_btn = QPushButton(t("Map"))
        self.map_btn.setToolTip(t("Opens Google Maps in your browser with the device's last location."))
        self.map_btn.setAccessibleName(f"{t('Map')}: {dev.name}")
        self.map_btn.setEnabled(dev.lat is not None and dev.lon is not None)
        self.map_btn.clicked.connect(self._map)
        self.sound_btn = QPushButton(t("Play sound"))
        self.sound_btn.setAccessibleName(f"{t('Play sound')}: {dev.name}")
        self.sound_btn.setEnabled(dev.can_sound)
        self.sound_btn.clicked.connect(self._sound)
        for btn in (self.map_btn, self.sound_btn):
            btn.setCursor(Qt.PointingHandCursor)
            btn.setIconSize(QSize(D.METRIC['glyph'], D.METRIC['glyph']))
            btn.setStyleSheet(f"min-height: {D.METRIC['compact_row']}px; max-height: {D.METRIC['compact_row']}px; padding: 0 {D.SPACE['m']}px;")  # small, as in the design
            lay.addWidget(btn, 0, Qt.AlignVCenter)
        self.apply_palette(palette)

    @staticmethod
    def _details(dev) -> tuple[str, str]:
        """The quieter line: model, battery, online and when it was located (numbers and times in
        Cascadia Mono). Returns it as plain text (screen readers) and as markup."""
        import html

        mono = f"<span style=\"font-family:{D.stack('mono')}\">{{}}</span>"
        plain: list[str] = []
        rich: list[str] = []
        if dev.model:
            plain.append(dev.model)
            rich.append(html.escape(dev.model))
        if dev.battery is not None:
            pct = f"{round(dev.battery * 100)}%"
            extra = " " + t("charging") if getattr(dev, "charging", False) else ""
            plain.append(pct + extra)
            rich.append(mono.format(pct) + html.escape(extra))
        state = t("online") if dev.online else t("offline")
        plain.append(state)
        rich.append(html.escape(state))
        if dev.located_at:
            from ..worker import fmt_time

            when = fmt_time(dev.located_at)
            plain.append(t("located {when}", when=when))
            rich.append(html.escape(t("located {when}", when="\x00")).replace("\x00", mono.format(html.escape(when))))
        return " · ".join(plain), " · ".join(rich)

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        self._tile.set_fill(None)  # the glyph stands bare (D24)
        self._icon.setPixmap(glyph("device", palette["accent_fg"], D.METRIC['icon']).pixmap(QSize(D.METRIC['icon'], D.METRIC['icon'])))
        self.map_btn.setIcon(glyph("pin", palette["text"], D.METRIC['glyph']))
        self.sound_btn.setIcon(glyph("bell", palette["text"], D.METRIC['glyph']))

    def _map(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        d = self.dev
        QDesktopServices.openUrl(QUrl(f"https://www.google.com/maps/search/?api=1&query={d.lat},{d.lon}"))

    def _sound(self) -> None:
        from shiboken6 import isValid

        from .. import extras

        api = self.get_api()
        if api is None:
            return
        self.sound_btn.setEnabled(False)
        self.sound_btn.setText(t("Sending…"))

        def done(_r) -> None:
            if isValid(self) and self.isVisible():
                self.sound_btn.setText(t("Sound sent ✓"))
                self.sound_btn.setAccessibleName(t("Sound request sent: {device}", device=self.dev.name))
                # after a short pause it can be sent again (a lost phone may need a second ring;
                # design review, finding 30)
                QTimer.singleShot(self.SOUND_PAUSE_MS, self, self._sound_again)

        def fail(msg: str) -> None:
            if not isValid(self) or not self.isVisible():
                return
            self.sound_btn.setEnabled(True)
            self.sound_btn.setText(t("Play sound"))
            warn(self, t("Find My"), msg)

        device_id = self.dev.id
        self._task = run_async(lambda: extras.play_sound(api, device_id), done, fail)

    SOUND_PAUSE_MS = 8000

    def _sound_again(self) -> None:
        self.sound_btn.setEnabled(True)
        self.sound_btn.setText(t("Play sound"))
        self.sound_btn.setAccessibleName(f"{t('Play sound')}: {self.dev.name}")


class _Progress(QObject):
    moved = Signal(int, int)  # bytes so far, total (emitted from the download thread)


def _current_palette() -> dict[str, str]:
    """The theme the app shows now (for a window that isn't handed one): told apart by the window
    colour the app's palette was set to (theme.qpalette)."""
    from .theme import DARK, LIGHT, OLED, OLED_STEALTH, STEALTH, palette

    bg = QApplication.palette().color(QPalette.Window).name().lower() if QApplication.instance() else ""
    for c in (OLED, OLED_STEALTH, STEALTH, DARK, LIGHT):
        if bg == c["bg"].lower():
            return c
    return palette("system")


class _GlowHead(QWidget):
    """The top of a compact window: a soft glow of the accent behind the mark (as Hero's)."""

    def __init__(self, palette: dict[str, str]) -> None:
        super().__init__()
        self.c = palette

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        from PySide6.QtGui import QRadialGradient

        p = QPainter(self)
        # around the mark, gone before the bottom edge (no visible seam with the body under it)
        g = QRadialGradient(50, 50, max(self.height(), 1))
        glow = QColor(self.c["accent"])
        glow.setAlphaF(0.16)
        g.setColorAt(0, glow)
        glow.setAlphaF(0.0)
        g.setColorAt(0.55, glow)
        p.fillRect(self.rect(), g)


@_own_title()
class UpdateDialog(OwnTitleBar, _Dialog):
    """A newer Skyfold: what's new (the release notes) and Update now / Later. As in the 1.1 design:
    the mark, a large title and the versions in Cascadia Mono, the notes readable on a card, and the
    footer band ("Later" quietly on the left)."""

    GLASS = True
    ready = Signal(object)  # the unpacked new version: the controller installs it and quits

    def cancel_download(self) -> None:
        """Quit: a download still running ends at its next block (its folder is removed)."""
        self._cancel = True

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        self.notes.style_notes(palette)

    def __init__(self, rel, can_install: bool, palette: dict[str, str] | None = None) -> None:
        import html

        super().__init__(t("Update – {app}", app=APP_NAME))
        self.c = palette or _current_palette()
        self.rel = rel
        self.can_install = can_install
        self._task: Any = None
        self._cancel = False
        self.setMinimumWidth(D.METRIC['dialog'])
        self.resize(*_fit_screen(*D.WINDOW["update"]))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        head = _GlowHead(self.c)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(D.SPACE['xl'], D.SPACE['xl'], D.SPACE['xl'], D.SPACE['s'])
        hl.setSpacing(D.SPACE['l'])
        logo = _logo(44)
        logo.setFixedSize(D.METRIC['header'], D.METRIC['header'])
        hl.addWidget(logo, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(D.SPACE['xxs'])
        title = _label(t("Skyfold {version} is available", version=rel.version), "Title", True)
        title.setTextFormat(Qt.PlainText)
        col.addWidget(title)
        mono = f"<span style=\"font-family:{D.stack('mono')}\">{{}}</span>"
        have = _label(html.escape(t("You have version {version}.", version="\x00")).replace(
            "\x00", mono.format(html.escape(VERSION))), "Lead", True)
        have.setTextFormat(Qt.RichText)
        have.setTextInteractionFlags(Qt.NoTextInteraction)
        have.setAccessibleName(t("You have version {version}.", version=VERSION))
        col.addWidget(have)
        hl.addLayout(col, 1)
        outer.addWidget(head)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(D.SPACE['xl'], D.SPACE['s'], D.SPACE['xl'], D.SPACE['l'])
        lay.setSpacing(D.SPACE['xs'])
        outer.addWidget(body, 1)
        lay.addWidget(_label(t("What's new"), "GroupLabel"))
        lay.addSpacing(D.SPACE['xs'])
        card = SoftCard(bare=True)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(0, 0, 0, 0)
        self.notes = _ReleaseNotes()
        # links in the release notes: only https pages open (in the browser); a file or network
        # path written into them (the notes aren't covered by the build attestation) never does
        self.notes.setOpenExternalLinks(False)
        self.notes.setOpenLinks(False)
        self.notes.anchorClicked.connect(
            lambda u: u.scheme() == "https" and _open_url(u.toString()))
        self.notes.setAccessibleName(t("What's new"))
        from ..updater import whats_new

        self.notes.setMarkdown(whats_new(rel.notes) or t("No description for this version."))
        self.notes.style_notes(self.c)
        cl.addWidget(self.notes)
        lay.addWidget(card, 1)
        lay.addSpacing(D.SPACE['s'])
        self.status = _label(
            t("Skyfold downloads the new version, checks it, closes and starts again. Your settings and "
              "synced files stay as they are.") if can_install else
            t("Download the new version from GitHub. Close Skyfold and replace only Skyfold.exe and _internal. "
              "Keep your data folder."),
            "Hint", True)
        lay.addWidget(self.status)
        fl = _footer_band(outer)
        self.later = _quiet_button(t("Later"))
        self.later.setAutoDefault(False)
        self.later.clicked.connect(self.reject)
        self.go = QPushButton(t("Update now") if can_install else t("Open download page"))
        self.go.setObjectName("Primary")
        self.go.setDefault(True)
        self.go.clicked.connect(self._go)
        fl.addWidget(self.later)
        fl.addStretch(1)
        fl.addWidget(self.go)

    def _go(self) -> None:
        from .. import updater

        if not self.can_install:
            _open_url(self.rel.page)
            self.accept()
            return
        self.go.setEnabled(False)
        self.status.setObjectName("Hint")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setText(t("Downloading…"))
        progress = _Progress()
        progress.moved.connect(self._moved, Qt.QueuedConnection)
        self._progress = progress

        def done(new) -> None:
            self._progress = None
            if self._cancel:
                updater.discard(new)
                return
            self.status.setText(t("Installing… Skyfold closes and starts again."))
            self.ready.emit(new)

        def fail(msg: str) -> None:
            self._progress = None
            if self._cancel:
                return
            log.warning("Update failed: %s", msg)
            self._failed(t("The update couldn't be done: {error}", error=msg))

        from .. import provenance

        self._task = run_async(lambda: updater.download(self.rel, progress=progress.moved.emit,
                                                        cancelled=lambda: self._cancel,
                                                        verify=provenance.verify), done, fail)

    def install_failed(self, msg: str) -> None:
        """The new version couldn't be handed over: the window can try again."""
        self._failed(msg)

    def _failed(self, msg: str) -> None:
        """A failure in the error colour (not a quiet hint), and the buttons say what they do now."""
        self.status.setText(msg)
        self.status.setObjectName("ErrorText")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.go.setText(t("Try again"))
        self.later.setText(t("Close"))
        self.go.setEnabled(True)

    def _moved(self, done: int, total: int) -> None:
        if total and not self._cancel and self.sender() is self._progress and not self.go.isEnabled():
            self.status.setText(t("Downloading… {pct}%", pct=round(100 * done / total)))

    def reject(self) -> None:
        self._cancel = True
        super().reject()


@_own_title()
class FindMyDialog(OwnTitleBar, _Dialog):
    """Your Apple devices with battery, last location (opens a map) and 'play sound': each device a
    card, a compact header with Refresh, and the footer band."""

    GLASS = True
    signInAgain = Signal()

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette  # rows made later (Refresh) take the new colours too
        self.refresh_btn.setIcon(glyph("sync", palette["text"], D.METRIC['glyph']))

    def __init__(self, palette: dict[str, str], get_api) -> None:
        super().__init__(t("Find My – {app}", app=APP_NAME))
        self.setAttribute(Qt.WA_DeleteOnClose)
        self._closed = False
        self.c, self.get_api = palette, get_api
        self.setMinimumWidth(D.METRIC['medium_dialog'])
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(D.SPACE['xl'], D.METRIC['mini_action'], D.SPACE['xl'], D.SPACE['l'])
        lay.setSpacing(D.SPACE['xs'])
        outer.addWidget(body, 1)
        head = QHBoxLayout()
        head.setSpacing(D.SPACE['m'])
        head.addWidget(_label(t("Find My"), "Title"), 1)
        lead = _label(t("The location opens in Google Maps in your browser. "
                        "Lost device? Use iCloud.com for Lost Mode or erasing."), "Lead", True)
        self.refresh_btn = QPushButton(t("Refresh"))
        self.refresh_btn.setIconSize(QSize(D.METRIC['glyph'], D.METRIC['glyph']))
        self.refresh_btn.setCursor(Qt.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.load)
        head.addWidget(self.refresh_btn, 0, Qt.AlignTop)
        # Reserve all wrapped lines at the narrowest supported width. Otherwise Qt
        # can squeeze this introduction instead of scrolling the devices.
        lead.ensurePolished()
        text_width = self.minimumWidth() - 2 * D.SPACE["xl"]
        lead.setMinimumHeight(lead.heightForWidth(text_width))
        lay.addLayout(head)
        lay.addWidget(lead)
        lay.addSpacing(D.SPACE['m'])
        self.info = _label(t("Locating your devices…"), "Muted", True)
        lay.addWidget(self.info)
        self.signin_btn = QPushButton(t("Sign in again"))
        self.signin_btn.setObjectName("Primary")
        self.signin_btn.clicked.connect(self._sign_in_again)
        self.signin_btn.hide()
        lay.addWidget(self.signin_btn, 0, Qt.AlignLeft)
        self.card = QWidget()
        self.card.setObjectName("Root")
        self.rows = QVBoxLayout(self.card)
        self.rows.setContentsMargins(0, 0, 0, D.SPACE['xxs'])
        self.rows.setSpacing(D.SPACE['xs'])
        self.card.hide()
        self._devices_scroll = QScrollArea()
        self._devices_scroll.setWidgetResizable(True)
        self._devices_scroll.setAccessibleName(t("Your devices"))
        self._devices_scroll.setFrameShape(QFrame.NoFrame)
        self._devices_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._devices_scroll.setWidget(self.card)
        self._devices_scroll.setMaximumHeight(_fit_screen(0, D.WINDOW["device_height"])[1] - D.WINDOW["device_chrome"])
        self._devices_scroll.hide()
        lay.addWidget(self._devices_scroll)
        lay.addStretch(1)
        fl = _footer_band(outer)
        web = _quiet_button(t("Open iCloud.com"))
        web.clicked.connect(lambda: _open_url("https://www.icloud.com"))
        close = QPushButton(t("Close"))
        close.setObjectName("Primary")
        close.clicked.connect(self.accept)
        fl.addWidget(web)
        fl.addStretch(1)
        fl.addWidget(close)
        self.apply_palette(palette)
        self.load()

    def _sign_in_again(self) -> None:
        self.signInAgain.emit()
        self.accept()

    def done(self, result: int) -> None:
        self._closed = True
        super().done(result)

    def load(self) -> None:
        from .. import extras

        self.signin_btn.hide()
        api = self.get_api()
        if api is None:
            self.info.setText(t("Sign in first."))
            self.signin_btn.setText(t("Sign in"))
            self.signin_btn.show()
            return
        self.refresh_btn.setEnabled(False)
        self.info.setText(t("Locating your devices…"))
        self.info.show()

        def done(devs) -> None:
            if self._closed:
                return  # a reply for the previous window or account
            self.refresh_btn.setEnabled(True)
            while self.rows.count():
                w = self.rows.takeAt(0).widget()
                if w:
                    w.deleteLater()
            for d in devs:
                self.rows.addWidget(DeviceRow(d, self.c, self.get_api))
            self._shown_at = time.strftime("%H:%M")  # (said when a later refresh fails)
            self.card.setVisible(bool(devs))
            self._devices_scroll.setVisible(bool(devs))
            self.info.setVisible(not devs)
            self.info.setText(t("No devices found."))
            self.adjustSize()

        def fail(msg: str) -> None:
            if self._closed:
                return
            self.refresh_btn.setEnabled(True)
            text = msg
            if self._devices_scroll.isVisibleTo(self) and getattr(self, "_shown_at", None):
                # the devices below are still the earlier answer: how old first, then why (design
                # review, finding 16)
                text = t("Last known at {time}", time=self._shown_at) + "\n" + \
                    t("Couldn't refresh: {error}", error=msg)
            self.info.setText(text)
            self.info.show()
            if msg == extras.sign_in_again_text():
                self.signin_btn.show()
            # as tall as the new text needs, never taller than the screen (the label was squeezed)
            self.adjustSize()
            room = _room_for(self)
            if self.height() > room:
                self.resize(self.width(), room)

        first, self._loaded = not getattr(self, "_loaded", False), True
        self._task = run_async(lambda: extras.devices(api, refresh=not first), done, fail)
