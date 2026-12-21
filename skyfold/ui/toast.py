"""Skyfold's own notifications: the Sky family's note (Skyshot's, DESIGN.md section 9).

* ``ToastCard`` - one note: 52 px of the family's glass, radius 14, a tile with a check or an "i" (or two
  of the new photos), a title, one line of detail and at most one button. It draws itself, shadow and all.
* ``Toasts`` - one note at a time, bottom right of the screen the pointer is on, above the taskbar;
  it fades in (140 ms), stays 2.4 s + 35 ms a character (7 s with a button; while the pointer is on it),
  fades out (240 ms); swiped to the right it goes. Quiet while Windows says so (Do Not Disturb / Focus,
  a full-screen game, video or presentation).

A note never takes the focus from the program the user is working in.
"""

from __future__ import annotations

import logging
import re
import os
import sys
from typing import Callable, Sequence

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRect, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QImage, QPainter, QPainterPath, \
    QPen, QPixmap
from PySide6.QtWidgets import QWidget

from . import tokens as D
from ..config import APP_NAME
from .glow import animations_on
from .theme import theme_kind
from .tokens import TOKENS

log = logging.getLogger(__name__)


# Windows: is now a good moment? -------------------------------------------------------------------
# SHQueryUserNotificationState (shellapi.h)
QUNS_NOT_PRESENT = 1  # screen saver, locked, or another user's session
QUNS_BUSY = 2  # a full-screen program, or presentation settings
QUNS_RUNNING_D3D_FULL_SCREEN = 3  # a full-screen game
QUNS_PRESENTATION_MODE = 4
QUNS_ACCEPTS_NOTIFICATIONS = 5
QUNS_QUIET_TIME = 6
QUNS_APP = 7
QUIET_STATES = {QUNS_NOT_PRESENT, QUNS_BUSY, QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE, QUNS_QUIET_TIME}

# Windows keeps the Do Not Disturb / Focus Assist profile in this notification-facility state
# (WNF_SHEL_QUIETHOURS_ACTIVE_PROFILE_CHANGED): 0 = off, 1 = priority only, 2 = alarms only.
_WNF_QUIET_HOURS = 0x0D83063EA3BF1C75


def notification_state() -> int | None:
    """What Windows says about showing notifications now (QUNS_*), None when it can't be asked."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        state = ctypes.c_int(0)
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0:  # S_OK
            return state.value
    except Exception:  # noqa: BLE001 - not knowing means "show as usual"
        pass
    return None


def do_not_disturb() -> bool:
    """True while Windows' Do Not Disturb (Windows 11) or Focus Assist (Windows 10) is on."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        ntdll = ctypes.windll.ntdll
        name = ctypes.c_ulonglong(_WNF_QUIET_HOURS)
        stamp = ctypes.c_ulong(0)
        value = ctypes.c_ulong(0)
        size = ctypes.c_ulong(ctypes.sizeof(value))
        ntdll.NtQueryWnfStateData.restype = ctypes.c_long
        status = ntdll.NtQueryWnfStateData(ctypes.byref(name), None, None, ctypes.byref(stamp),
                                           ctypes.byref(value), ctypes.byref(size))
        return status == 0 and size.value >= 1 and value.value != 0
    except Exception:  # noqa: BLE001 - an older or newer Windows without it: not quiet
        return False


_SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


def fullscreen_app() -> bool:
    """True while the program in front covers its whole screen (a film, a game, a slide show), also
    the borderless kind Windows doesn't always report as busy. Maximised windows don't count."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = wintypes.HWND
        hwnd = user32.GetForegroundWindow()
        if not hwnd or user32.IsZoomed(hwnd) or not user32.IsWindowVisible(hwnd):
            return False
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == os.getpid():  # one of Skyfold's own windows
            return False
        cls = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, cls, 64)
        if cls.value in _SHELL_CLASSES:  # the desktop or the taskbar
            return False

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD)]

        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False
        user32.MonitorFromWindow.restype = wintypes.HMONITOR
        mon = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not mon or not user32.GetMonitorInfoW(mon, ctypes.byref(info)):
            return False
        m = info.rcMonitor
        return rect.left <= m.left and rect.top <= m.top and rect.right >= m.right and rect.bottom >= m.bottom
    except Exception:  # noqa: BLE001
        return False


def quiet_reason() -> str | None:
    """Why no card should appear now (for the log), or None when one may."""
    state = notification_state()
    if state in QUIET_STATES:
        return f"Windows notification state {state}"
    if do_not_disturb():
        return "Do Not Disturb"
    if fullscreen_app():
        return "a full-screen program"
    return None


# The note ------------------------------------------------------------------------------------------
_NOTE = {k: v for k, v in TOKENS["size"]["note"].items() if not k.startswith("$")}
_MOTION = TOKENS["motion"]
_SHADOW = TOKENS["glass"]["drawn"]  # the note's own shadow, contact line and hairline (Skyshot's)
H = _NOTE["height"]  # 52
TILE = _NOTE["tile"]  # 30
TILE_RADIUS = _NOTE["tile_radius"]  # 8
RADIUS = TOKENS["radius"]["note"]  # 14 (Skyshot's)
MAX_DETAIL = _NOTE["max_detail_width"]  # 380
BOTTOM_GAP = _NOTE["bottom_gap"]  # 26 above the taskbar's edge
FADE_IN, FADE_OUT = _MOTION["note_in_ms"], _MOTION["note_out_ms"]  # 140, 240
HOLD_MS, PER_CHAR_MS = _MOTION["note_hold_ms"], _MOTION["note_hold_per_char_ms"]  # 2400, 35
BUTTON_HOLD_MS = _NOTE["hold_with_button_ms"]  # 7000
M = D.METRIC['field']  # room around the note for its own shadow (Skyshot's)
TEXT_SLACK = D.METRIC['inset']  # room for the text's own rounding on a scaled screen
EDGE = TOKENS["note_result_card"]["inset"]  # 18: from the work area's bottom-right corner (as Skyshot's card)
LEFT = D.SPACE['m']  # the tile's distance from the note's left edge
BUTTON_H = D.METRIC['list_row']
SWIPE = D.COMPONENT["swipe"]  # a swipe to the right this far dismisses the note
GONE_MS = 50  # a note taken away: Windows draws the screen without it before the next window's snapshot
LINGER_MS = 1500  # after the pointer leaves the note, it stays this much longer

TIMEOUT_MS = 6000  # (kept for callers: a note's time comes from its text, see hold_ms)

Action = tuple[str, Callable[[], None]]  # (button text, what it does)


def hold_ms(detail: str, button: bool = False) -> int:
    """How long a note stays: 2.4 s + 35 ms a character of its detail (at most 120); 7 s with a button."""
    if button:
        return BUTTON_HOLD_MS
    return HOLD_MS + min(len(detail), 120) * PER_CHAR_MS


def _fonts() -> tuple[QFont, QFont]:
    title = QFont()
    title.setFamilies(D.FONT["text"])
    title.setPixelSize(TOKENS["type"]["label"]["size"])  # 13 semibold
    title.setWeight(QFont.DemiBold)
    detail = QFont()
    detail.setFamilies(D.FONT["text"])
    detail.setPixelSize(TOKENS["type"]["caption"]["size"])  # 12
    return title, detail


BACKSLASH = chr(92)


def fit(text: str, font: QFont, width: int = MAX_DETAIL) -> str:
    """One line of detail that fits: a path loses its front ("…\\Photos\\IMG_0001.HEIC", so the file name
    shows), other text its end."""
    text = " ".join(str(text).split())
    fm = QFontMetrics(font)
    lead, sep, rest = text.partition(": ")
    if sep and (BACKSLASH in rest or "/" in rest) and fm.horizontalAdvance(text) > width:
        # ("Uploaded: Projects/…/Budget.xlsx": the words before the path stay, the path loses its front)
        room = width - fm.horizontalAdvance(lead + sep)
        if room > fm.horizontalAdvance("…") * 4:
            return lead + sep + fit(rest, font, room)
    path = bool(re.match(r"^([A-Za-z]:[\\/]|\\\\)", text)) or text.count("\\") + text.count("/") >= 2
    return fm.elidedText(text, Qt.ElideLeft if path else Qt.ElideRight, width)


def _mark(icon: str, tone: str | None) -> str:
    """The tile's mark: a check when something is done, an "i" for information (an update, a warning,
    something that could not be done)."""
    return "info" if tone in ("warn", "err") or icon in ("download", "error", "trash") else "check"


def _tile_colour(c: dict[str, str], icon: str, tone: str | None) -> QColor:
    if tone in ("warn", "err"):
        return QColor(c[tone])
    return QColor(c["ok"] if _mark(icon, tone) == "check" else c["accent_fg"])


class ToastCard(QWidget):
    """One note: 52 px of the family's glass with radius 14 (Skyshot's), a 30 px tile with a check or
    an "i" in the status colour (or two of the new photos in its place), a title, one line of detail
    and at most one button. The window is larger than the note by the room for its own shadow."""

    clicked = Signal()  # the note itself (not its button) was clicked
    closeRequested = Signal()  # swiped away
    expired = Signal()  # its time is up
    grown = Signal()  # (kept for callers: a note never changes its height)

    def __init__(self, title: str, text: str, palette: dict[str, str], icon: str = "cloud",
                 tone: str | None = None, actions: Sequence[Action] = (), timeout: int = TIMEOUT_MS,
                 images: Sequence[str] = ()) -> None:
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setAttribute(Qt.WA_Hover)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.NoFocus)
        from .backdrop import glass_supported
        from .glass import NOTE_CALM_SCALE, NOTE_TINT, Glass, supported

        self.glass = glass_supported() and supported()  # Windows 11 with transparency effects
        self._glass = Glass(NOTE_TINT, NOTE_CALM_SCALE)  # (Skyshot's note: a lighter tint than a window's)
        self.setWindowTitle(f"{APP_NAME}: {title}")
        self.setAccessibleName(title)
        self.setAccessibleDescription(text)
        self.title, self.text, self.icon, self.tone = title, text, icon, tone
        self.actions = list(actions)[:1]  # at most one button
        self.buttons = self.actions  # (callers ask whether a note has a button)
        self.hovered = False  # the pointer is on the note itself (not on the room for its shadow)
        self._left = -1  # what was left of its time when the pointer came onto it
        self.hot = False  # the pointer is on the button
        self.leaving = False
        self.inside: QRect | None = None  # the work area: nothing is drawn (or clicked) outside it
        self._press: QPoint | None = None
        self._dragged = 0
        self._shots: list[QPixmap] = []
        self._wanted = list(images[:2])
        self.c = palette
        self._title_font, self._detail_font = _fonts()
        self.detail = fit(text, self._detail_font)
        self.timeout = hold_ms(self.detail, bool(self.actions))
        self.resize(self.note_width() + 2 * M, H + 2 * M)
        if self._wanted:
            from .panel_parts import Thumbs

            self._thumbs = Thumbs(self)
            self._thumbs.ready.connect(self._shot_ready)
            for path in self._wanted:
                self._thumbs.request(path)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.expired)
        self._anim: QVariantAnimation | None = None
        self._move: QVariantAnimation | None = None

    # measuring ------------------------------------------------------------------------------------
    def _lead(self) -> int:
        """The width of what is left of the text: the tile, or the two pictures that take its place."""
        return TILE + 12 if self._wanted else TILE

    def text_x(self) -> int:
        return LEFT + self._lead() + 12

    def _button_width(self) -> int:
        if not self.actions:
            return 0
        label = fit(self.actions[0][0], self._detail_font, MAX_DETAIL // 2)  # (a long label never makes the note run off)
        return QFontMetrics(self._detail_font).horizontalAdvance(label) + 28

    def note_width(self) -> int:
        """As wide as its text (Skyshot's measure): tile, text, 18 to the edge, and the button."""
        tw = max(QFontMetrics(self._title_font).horizontalAdvance(fit(self.title, self._title_font)),
                 QFontMetrics(self._detail_font).horizontalAdvance(self.detail))
        button = 10 + self._button_width() if self.actions else 0
        # (+ a little: text measured here is painted on a scaled screen, where it comes out a hair wider;
        # without it "Saved" was cut to "Sav…")
        return self.text_x() + tw + TEXT_SLACK + _NOTE["padding_x"] + button

    def note_rect(self) -> QRectF:
        return QRectF(M, M, self.width() - 2 * M, H)

    def button_rect(self) -> QRectF:
        r = self.note_rect()
        bw = self._button_width()
        return QRectF(r.right() - 12 - bw, r.top() + (H - BUTTON_H) / 2, bw, BUTTON_H)

    # pictures ---------------------------------------------------------------------------------------
    def _shot_ready(self, path: str, img: QImage) -> None:
        if path not in self._wanted or img.isNull():
            return
        from .panel_parts import rounded

        self._shots.append(rounded(img, 26, 6, max(1.0, self.devicePixelRatioF())))
        self.update()

    # look ------------------------------------------------------------------------------------------
    def set_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802 - Qt naming
        c = self.c
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.note_rect().translated(self._dragged, 0)
        light = theme_kind(c) == "light"
        if self.inside is not None:
            # The room for the shadow reaches past the work area (over the taskbar, onto the next
            # screen). Nothing is drawn there, so those pixels stay fully clear and a click on the
            # taskbar under them still reaches the taskbar.
            p.setClipRect(QRect(self.mapFromGlobal(self.inside.topLeft()), self.inside.size()))
        # a soft shadow that fades out with no visible edge, and a thin contact line (Skyshot's)
        p.setPen(Qt.NoPen)
        steps, step, dy = _SHADOW["shadow_steps"], _SHADOW["shadow_step"], _SHADOW["shadow_offset_y"]
        for i in range(steps, 0, -1):
            g = i * float(step)
            a = max(1, round(_SHADOW["shadow_max_alpha"] * (1 - i / (steps + 1)) ** 2))
            p.setBrush(QColor(*D.LAYER['black'][:3], a))
            p.drawRoundedRect(r.adjusted(-g, -g + dy, g, g + dy), RADIUS + g, RADIUS + g)
        p.setPen(QPen(QColor(*D.LAYER['black'][:3], _SHADOW['hairline_alpha'] if light else _SHADOW['contact_line_alpha']), D.STROKE["hairline"]))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), RADIUS + 1, RADIUS + 1)
        card = QPainterPath()
        card.addRoundedRect(r, RADIUS, RADIUS)
        img = None
        if self.glass:
            from .glass import kind_of

            rest = self.note_rect()  # (swiped past the screen's edge it would have none: the glass where it rests)
            img = self._glass.image(QRect(self.mapToGlobal(rest.topLeft().toPoint()), rest.size().toSize()), kind_of(c))
        p.save()
        p.setClipPath(card)
        if img is not None:
            p.drawImage(r, img, QRectF(img.rect()))
        else:
            p.fillRect(r, QColor(c["surface"]))
        p.restore()
        # one hairline that follows the corners
        hair = _SHADOW["hairline_alpha"]
        p.setPen(QPen(QColor(*D.LAYER['black'][:3], hair) if light else QColor(*D.LAYER['white_20'][:3], hair), D.STROKE["hairline"]))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), RADIUS - 0.5, RADIUS - 0.5)
        self._paint_lead(p, r)
        self._paint_text(p, r)
        if self.actions:
            self._paint_button(p)
        p.end()

    def _paint_lead(self, p: QPainter, r: QRectF) -> None:
        top = r.top() + (H - TILE) / 2
        if self._shots:  # two of the new photos in the tile's place, the second a little behind
            for i, pm in reversed(list(enumerate(self._shots[:2]))):
                x = r.left() + LEFT + (16 if i else 0)
                y = top + (4 if i else 0)
                p.drawPixmap(QRectF(x, y, 26, 26), pm, QRectF(pm.rect()))
            return
        colour = _tile_colour(self.c, self.icon, self.tone)
        tile = QRectF(r.left() + LEFT, top, TILE, TILE)
        # the mark stands bare in its colour, without a tile, at the notification cards' 20 px (D24)
        from .icons import glyph

        name = {"check": "check"}.get(_mark(self.icon, self.tone), "error" if self.tone == "err" else "info")
        g = 20
        glyph(name, colour.name(), g).paint(p, int(tile.center().x() - g / 2), int(tile.center().y() - g / 2), g, g)

    def _paint_text(self, p: QPainter, r: QRectF) -> None:
        tf, df = QFontMetrics(self._title_font), QFontMetrics(self._detail_font)
        x = r.left() + self.text_x()
        right = (self.button_rect().left() - 10 + self._dragged) if self.actions else r.right() - _NOTE["padding_x"]
        width = max(0.0, right - x)
        title = tf.elidedText(self.title, Qt.ElideRight, int(width) + TEXT_SLACK)
        p.setPen(QColor(self.c["text"]))
        p.setFont(self._title_font)
        if not self.detail:
            p.drawText(QRectF(x, r.top(), width, H), Qt.AlignLeft | Qt.AlignVCenter, title)
            return
        top = r.top() + (H - tf.height() - df.height()) / 2
        p.drawText(QRectF(x, top, width, tf.height()), Qt.AlignLeft | Qt.AlignVCenter, title)
        p.setPen(QColor(self.c["muted"]))
        p.setFont(self._detail_font)
        p.drawText(QRectF(x, top + tf.height(), width, df.height()), Qt.AlignLeft | Qt.AlignVCenter,
                   fit(self.text, self._detail_font, int(width)))

    def _paint_button(self, p: QPainter) -> None:
        b = self.button_rect().translated(self._dragged, 0)
        radius = TOKENS["radius"]["control"]
        fill, text, edge = D.action_colors(self.c, "primary", hot=self.hot,
                                           down=self.hot and self._press is not None and not self._dragged)
        stroke = D.STROKE["hairline"]
        inset = stroke / 2
        p.setPen(QPen(QColor(edge), stroke))
        p.setBrush(QColor(fill))
        p.drawRoundedRect(b.adjusted(inset, inset, -inset, -inset), radius, radius)
        p.setPen(QColor(text))
        p.setFont(self._detail_font)
        p.drawText(b, Qt.AlignCenter, fit(self.actions[0][0], self._detail_font, MAX_DETAIL // 2))

    # time ------------------------------------------------------------------------------------------
    def start_timer(self, ms: int | None = None) -> None:
        if not self.hovered:
            self._timer.start(self.timeout if ms is None else ms)

    def remaining(self) -> int:
        return self._timer.remainingTime() if self._timer.isActive() else -1

    def restart(self, title: str, text: str) -> None:
        """Another note of the same kind while this one shows: it takes the newer words and starts over."""
        self.title, self.text = title, text
        self.setAccessibleDescription(text)
        self.detail = fit(text, self._detail_font)
        self.timeout = hold_ms(self.detail, bool(self.actions))
        if self.hovered:
            self._left = self.timeout  # (the new words get their whole time once the pointer leaves)
        old = self.width()
        self.resize(self.note_width() + 2 * M, H + 2 * M)
        if self.width() != old:
            self.move(self.x() + old - self.width(), self.y())  # (its right edge stays in the corner)
        self.update()
        self.start_timer()
        self.announce()  # (a screen reader hears the newer words too)

    # the pointer ------------------------------------------------------------------------------------
    def showEvent(self, e) -> None:  # noqa: N802
        if self.glass:  # the screen under the note, before it shows
            self._glass.take(QRect(self.pos(), self.size()))
        super().showEvent(e)

    def hideEvent(self, e) -> None:  # noqa: N802
        self._glass.forget()
        super().hideEvent(e)

    def _hover(self, on: bool) -> None:
        """The note stays while the pointer is on it, and keeps the rest of its time (at least a moment
        more) when the pointer leaves. Only the note counts, not the clear room around it."""
        if on == self.hovered:
            return
        self.hovered = on
        if on:
            self._left = self.remaining()
            self._timer.stop()
            self.setCursor(Qt.PointingHandCursor)  # (a click always leads somewhere: the panel, at least)
        else:
            self.hot = False
            self.unsetCursor()
            self.update()
            if not self.leaving:
                self._timer.start(max(self._left, LINGER_MS))

    def enterEvent(self, e) -> None:  # noqa: N802
        self._hover(self.note_rect().contains(e.position()))
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:  # noqa: N802
        self._hover(False)
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton and self.note_rect().contains(e.position()):
            self._press = e.globalPosition().toPoint()
            if self.actions and self.button_rect().contains(e.position()):
                self.hot = True
                self.update()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        if self._press is None:
            self._hover(self.note_rect().contains(e.position()))
        hot = bool(self.actions) and self.button_rect().contains(e.position())
        if hot != self.hot:
            self.hot = hot
            self.update()
        if self._press is not None:
            dx = max(0, e.globalPosition().toPoint().x() - self._press.x())  # (only to the right)
            if dx != self._dragged:
                self._dragged = dx
                self.setWindowOpacity(max(0.2, 1.0 - dx / (3 * SWIPE)))
                self.update()
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton and self._press is not None:
            dragged, self._press = self._dragged, None
            self.update()
            if dragged >= SWIPE:
                self.closeRequested.emit()  # swiped away
            elif dragged > 4:  # not far enough: back in place
                self._dragged = 0
                self.setWindowOpacity(1.0)
                self.update()
            elif self.actions and self.button_rect().contains(e.position()):
                self.actions[0][1]()
            else:
                self.clicked.emit()
        super().mouseReleaseEvent(e)

    def announce(self) -> None:
        """Tell screen readers a notification appeared (the note can't take the focus)."""
        try:
            from PySide6.QtGui import QAccessible, QAccessibleEvent

            QAccessible.updateAccessibility(QAccessibleEvent(self, QAccessible.Event.Alert))
        except Exception:  # noqa: BLE001 - no accessibility bridge
            pass

    def fade(self, to: float, duration: int, done: Callable[[], None] | None = None) -> None:
        """Fade to `to` (0..1), smoothly unless Windows' animation effects are off."""
        if self._anim is not None:
            self._anim.stop()
        start = self.windowOpacity()
        if not animations_on() or not self.isVisible() or duration <= 0:
            self.setWindowOpacity(to)
            if done:
                done()
            return
        anim = QVariantAnimation(self)
        anim.setDuration(duration)
        anim.setEasingCurve(QEasingCurve.OutCubic if to >= start else QEasingCurve.InCubic)
        anim.setStartValue(float(start))
        anim.setEndValue(float(to))
        anim.valueChanged.connect(lambda v: self.setWindowOpacity(float(v)))
        if done:
            anim.finished.connect(done)
        self._anim = anim
        anim.start()


# The one note on screen -----------------------------------------------------------------------------
class Toasts:
    """Shows one note at a time, in the bottom-right corner of the screen the pointer is on, 18 px from
    the work area's edges. A new note replaces the one showing; one of the same kind (the same title) is
    counted into it: the note takes the newer words and starts its time again."""

    def __init__(self, palette: dict[str, str], anchor: Callable[[], QRect | None] | None = None,
                 quiet: Callable[[], str | None] = quiet_reason) -> None:
        self.c = palette
        self._anchor = anchor  # (the tray icon: the screen when the pointer's is not known)
        self._quiet = quiet
        self.cards: list[ToastCard] = []

    def show(self, title: str, text: str, *, icon: str = "cloud", tone: str | None = None,
             actions: Sequence[Action] = (), on_click: Callable[[], None] | None = None,
             timeout: int = TIMEOUT_MS, images: Sequence[str] = ()) -> ToastCard | None:
        """A note, or None when Windows asks for quiet now. With two actions the click does the first
        (the obvious thing) and the button the second; with one, both do it."""
        why = self._quiet()
        if why:
            log.info("Notification not shown (%s): %s", why, title)
            return None
        same = next((n for n in self.visible() if n.title == title), None)
        # (counted into the one showing only when neither has a button: a note with a button gets a card
        # of its own, so a button never acts on the older note's files)
        if same is not None and not images and not actions and not same.actions:
            same.restart(title, text)
            return same
        made: list[ToastCard] = []

        def run(fn: Callable[[], None] | None) -> Callable[[], None]:
            def go() -> None:
                if made:
                    self.drop(made[0])  # at once, and what the click opens comes a moment later:
                if fn is not None:  # the panel's glass is the screen without the note
                    QTimer.singleShot(GONE_MS, lambda: self._act(fn))
            return go

        actions = list(actions)
        click = actions[0][1] if actions else on_click
        button = actions[-1:] if actions else []
        note = ToastCard(title, text, self.c, icon, tone, [(label, run(fn)) for label, fn in button], timeout, images)
        made.append(note)
        note.clicked.connect(run(click))
        note.closeRequested.connect(lambda: self.dismiss(note, swiped=True))
        note.expired.connect(lambda: self.dismiss(note))
        note.destroyed.connect(lambda *_: self._forget(note))
        gone = list(self.cards)  # one at a time: the one showing and any still fading out go at once,
        for old in gone:  # and the new one shows a moment later, its glass the screen without them
            self.drop(old)
        self.cards.append(note)
        if gone:
            QTimer.singleShot(GONE_MS, lambda: self._appear(note))
        else:
            self._appear(note)
        return note

    @staticmethod
    def _act(fn: Callable[[], None]) -> None:
        try:
            fn()
        except Exception:  # noqa: BLE001 - a button must never take the app down
            log.exception("Notification action failed")

    def _appear(self, note: ToastCard) -> None:
        if note.leaving or note not in self.cards:
            return  # (closed before its turn)
        note.move(self._position(note))
        note.inside = self._screen().availableGeometry()
        note.setWindowOpacity(0.0 if animations_on() else 1.0)
        note.show()
        note.raise_()
        note.fade(1.0, FADE_IN)
        note.announce()
        note.start_timer()

    def saved(self, palette: dict[str, str] | None = None) -> ToastCard | None:
        """The quiet "Saved" after a settings change (D18): a check, about a second and a half. Not kept
        in the bell's list: it only confirms what the user just did."""
        from ..i18n import t

        if palette is not None:
            self.c = palette
        if any(n.actions or n.tone in ("warn", "err") for n in self.visible()):
            return None  # (a note that asks for something, or a warning, is never replaced by this)
        note = self.show(t("Saved"), "", icon="cloud")
        if note is not None:
            note.timeout = _NOTE["saved_ms"]
            note.start_timer()
        return note

    def dismiss(self, note: ToastCard, swiped: bool = False) -> None:
        if note not in self.cards or note.leaving:
            return
        note.leaving = True
        note._timer.stop()
        note.fade(0.0, 120 if swiped else FADE_OUT, done=note.close)

    def drop(self, note: ToastCard) -> None:
        """Gone now, with no fade."""
        if note in self.cards:
            self.cards.remove(note)
        note.leaving = True
        note._timer.stop()
        if note._anim is not None:
            note._anim.stop()
        note.hide()
        note.close()

    def close_all(self) -> None:
        for note in list(self.cards):
            note.leaving = True
            note.close()
        self.cards.clear()

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        for note in self.cards:
            note.set_palette(palette)

    def visible(self) -> list[ToastCard]:
        return [n for n in self.cards if not n.leaving]

    def _forget(self, note: ToastCard) -> None:
        if note in self.cards:
            self.cards.remove(note)

    def _screen(self):
        screen = QGuiApplication.screenAt(QCursor.pos())
        if screen is None and self._anchor:
            a = self._anchor()
            screen = QGuiApplication.screenAt(a.center()) if a is not None and a.isValid() else None
        return screen or QGuiApplication.primaryScreen()

    def _position(self, note: ToastCard) -> QPoint:
        """The window's place: the note in the bottom-right corner of the work area, 18 px from its edges,
        where Skyshot puts its card (the owner's choice over the family's bottom centre, 2026-12-07)."""
        avail = self._screen().availableGeometry()
        x = avail.right() + 1 - EDGE - note.width() + M
        y = avail.bottom() + 1 - EDGE - H - M
        return QPoint(x, y)
