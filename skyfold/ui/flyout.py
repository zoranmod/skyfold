"""The panel that pops up above the tray icon, Windows 11 flyout style."""

from __future__ import annotations

import os
import time

import logging

from PySide6.QtCore import Property, QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import tokens as D
from ..config import APP_NAME
from ..i18n import t
from ..worker import fmt_time
from . import placement, tokens
from .icons import STATE_COLORS, glyph
from .panel_parts import (CenteredButton, LogoTile, RowScroll, SoftCard, StateBadge, Thumbs, TintTile, TwoLineLabel,
                          rounded, tint)
from .glow import GlowTile, HoverButton, animations_on
from .safe_text import plain_tip
from .settings_parts import ElidedLabel
from .storage_card import StorageCard, paint_parts
from .theme import OLED, monochrome, service_color, state_color

log = logging.getLogger(__name__)

STATE_TITLES = {
    "idle": t("Everything is in sync"),
    "syncing": t("Syncing…"),
    "paused": t("Paused"),
    "offline": t("Offline"),
    "error": t("Sync problem"),
    "auth": t("Sign-in required"),
    "setup": t("Choose a folder for your photos"),
}

ACTIVITY_GLYPH = {
    "download": "download",
    "trash": "trash",
    "cloud": "cloud",
    "local": "info",
    "info": "info",
    "error": "error",
    "upload": "upload",
    "move": "folder",  # a note moved to another folder
}


_IMAGE = {".heic", ".jpg", ".jpeg", ".png", ".gif", ".tif", ".tiff", ".webp", ".bmp", ".dng", ".raw"}
_VIDEO = {".mov", ".mp4", ".m4v", ".avi", ".mkv"}


def _open_url(url: str) -> None:
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    QDesktopServices.openUrl(QUrl(url))


def split_activity(text: str, kind: str = "") -> tuple[str, str]:
    """"Deleted in iCloud: 2026/11/IMG_1.HEIC" -> ("IMG_1.HEIC", "Deleted in iCloud · 2026/11").
    "Drive: uploaded: Work/Budget.xlsx" -> ("Budget.xlsx", "Uploaded · iCloud Drive/Work").
    Errors and messages that aren't about one file stay whole (title only)."""
    if kind in ("error", "info"):
        return text, ""
    head, sep, tail = text.rpartition(": ")
    tail = tail.strip()
    if sep and head and " → " in tail and chr(10) not in tail:  # a rename or move: the new name, and from where
        old, _, new = tail.partition(" → ")
        if head.startswith("Drive: "):
            head = head[len("Drive: "):]
        head = head[:1].upper() + head[1:]
        before = old if old.rsplit("/", 1)[0] != new.rsplit("/", 1)[0] else old.rsplit("/", 1)[-1]
        return new.rsplit("/", 1)[-1], head + " · " + t("was {old}", old=before)
    if not sep or not head or chr(10) in tail or len(tail) > 260 or " → " in tail:
        return text, ""
    name = tail.rsplit("/", 1)[-1]
    if "." not in name and "/" not in tail and not head.startswith("Drive: "):
        return text, ""
    folder = tail.rsplit("/", 1)[0] if "/" in tail else ""
    drive = head.startswith("Drive: ")
    if drive:
        head = head[len("Drive: "):]
        head = head[:1].upper() + head[1:]
        folder = t("iCloud Drive") + (f"/{folder}" if folder else "")
    return name, head + (f" · {folder}" if folder else "")


def file_glyph(name: str, kind: str) -> str:
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    if ext in _IMAGE or ext in _VIDEO:
        return "photo"
    if ext == ".html":
        return "note"
    if ext:
        return "file"
    return ACTIVITY_GLYPH.get(kind, "info")


def short_text(text: str, limit: int = 140) -> str:
    """At most about three lines in the panel; the rest is in the details/tooltip."""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def break_at_dots(text: str) -> str:
    """Let a long status line wrap only between its " · " parts, never inside "2,1 MB/s"."""
    nbsp = chr(0xA0)
    return " · ".join(part.replace(" ", nbsp).replace("/", "/\u2060") for part in text.split(" · "))


def fmt_bytes(n: int, base: int = 1000) -> str:
    """Human size of files on this PC (1 GB = 1000^3 bytes)."""
    from ..ui_text import size_text

    return size_text(n, base)


def storage_text(n: int) -> str:
    """iCloud storage the way Apple shows it: a "200 GB" plan is 200 x 1024^3 bytes, so Apple's
    GB here is 1024^3 (with 1000^3 the plan would read 214.7 GB). "88 GB", not "88.0 GB"."""
    return fmt_bytes(n, 1024).replace(",0 ", " ").replace(".0 ", " ")


def round_corners(widget: QWidget) -> None:
    """Ask Windows 11 DWM for native rounded corners and shadow on a frameless window."""
    from .backdrop import native_window

    if not native_window():  # (offscreen: no real window handle)
        return
    try:
        import ctypes

        hwnd = int(widget.winId())
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception:  # noqa: BLE001 - purely cosmetic
        pass


ARROWS_DEG_PER_MS = 0.36  # the small arrows by "Syncing…": one turn a second
RING_DEG_PER_MS = 0.576  # the arc in the status ring: a little faster

BADGE = D.SPACE['xxl']  # header badges (status, iCloud storage): small round buttons beside the gear


def _footer_when(ts: str) -> str:
    """When Skyfold last checked, short enough for the panel's footer: "just now", "5 min ago",
    "20:17" (today), "Sat 20:17" (this week), "18 Nov" (earlier). (The full date was cut off there.)"""
    from datetime import datetime

    try:
        dt = datetime.fromisoformat(ts).astimezone()
    except (TypeError, ValueError):
        return fmt_time(ts)
    now = datetime.now().astimezone()
    if (now - dt).total_seconds() < 3600:
        return fmt_time(ts)  # ("just now", "5 min ago")
    short = _short_time(ts)  # "20:17" / "Sat" / "18 Nov"
    if dt.date() != now.date() and (now.date() - dt.date()).days < 7:
        short += f" {dt:%H:%M}"
    return short


def _short_time(ts: str) -> str:
    """When an activity happened, short: now, 09:36 (today), Sat (this week), 18 Nov (earlier)."""
    from datetime import datetime

    from PySide6.QtCore import QDate, QLocale, QTime

    try:
        dt = datetime.fromisoformat(ts).astimezone()
    except (TypeError, ValueError):
        return fmt_time(ts)
    now = datetime.now().astimezone()
    secs = (now - dt).total_seconds()
    if secs < 60:
        return t("now")
    from ..i18n import language

    german = language() == "de"
    # the app's own language: "Sat", "18 Nov" / "Sa.", "18. Nov.", 24 h
    loc = QLocale(QLocale.German, QLocale.Germany) if german else QLocale(QLocale.English, QLocale.UnitedKingdom)
    if dt.date() == now.date():
        return loc.toString(QTime(dt.hour, dt.minute), "HH:mm")
    day = QDate(dt.year, dt.month, dt.day)
    if (now.date() - dt.date()).days < 7:
        return loc.toString(day, "ddd")
    short = "d. MMM" if german else "d MMM"
    return loc.toString(day, short if dt.year == now.year else short + " yyyy")


def _iso_key(ts: str):
    from datetime import datetime, timezone

    try:
        return datetime.fromisoformat(ts).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return datetime.min.replace(tzinfo=timezone.utc)


def _status_dot(color: str, dpr: float) -> QPixmap:
    """A 7 px dot in the state's colour inside a soft halo of the same colour (13 px in all)."""
    pm = QPixmap(round(13 * dpr), round(13 * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    halo = QColor(color)
    halo.setAlphaF(0.22)
    p.setBrush(halo)
    p.drawEllipse(QRectF(1.5, 1.5, 10, 10))
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(3, 3, 7, 7))
    p.end()
    return pm


class StatusDot(QWidget):
    """Filled circle in the state's colour with a white glyph: the whole sync status at a glance.
    Hover for the full text."""

    def __init__(self, palette: dict[str, str]) -> None:
        super().__init__()
        self.c = palette
        self.setFixedSize(BADGE, BADGE)
        self.state = "idle"

    def set_state(self, state: str) -> None:
        self.state = state
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        own = self.c is OLED or monochrome(self.c)  # (these two take the status colours from their palette)
        fill = state_color(self.c, self.state) if own else STATE_COLORS.get(self.state, D.INK['idle'])
        p.setBrush(QColor(fill))
        p.drawEllipse(1, 1, BADGE - 2, BADGE - 2)
        name = {"idle": "check", "syncing": "sync", "paused": "pause", "error": "error",
                "auth": "error", "offline": "cloud", "setup": "folder", "attention": "error"}.get(self.state, "check")
        g = 16
        glyph(name, self.c["accent_text"] if own else D.INK['paper'], g).paint(p, QRect((BADGE - g) // 2, (BADGE - g) // 2, g, g))


class StorageRing(QWidget):
    """iCloud storage as a ring that fills up, with the percentage inside. Hover for details."""

    def __init__(self, palette: dict[str, str]) -> None:
        super().__init__()
        self.setFixedSize(BADGE, BADGE)
        self.c = palette
        self.fraction = 0.0

    def set_fraction(self, f: float) -> None:
        self.fraction = max(0.0, min(1.0, f))
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = 3.2
        r = QRectF(w / 2 + 1, w / 2 + 1, BADGE - w - 2, BADGE - w - 2)
        p.setPen(QPen(QColor(self.c["track"]), w))
        p.drawEllipse(r)
        full = self.fraction >= 0.9
        warning = self.c["err"] if self.c is OLED or monochrome(self.c) else D.INK['alert']
        p.setPen(QPen(QColor(warning if full else self.c["accent"]), w, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(r, 90 * 16, -int(360 * 16 * self.fraction))
        p.setPen(QColor(self.c["text"]))
        f = p.font()
        f.setPixelSize(D.PX['micro'])
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.drawText(self.rect(), Qt.AlignCenter, f"{round(self.fraction * 100)}%")


class StorageBar(QFrame):
    """iCloud storage: "88 of 200 GB" beside one thin bar split into Photos / Drive / Other.
    Pointing at it shows what takes the room (storage_card.py); a click (or Enter) keeps that open. The only place in the panel that uses category colours."""

    def __init__(self, palette: dict[str, str], large: bool = False) -> None:
        super().__init__()
        self.c = palette
        self.large = large  # (Settings) "74 GB of 200 GB used" as a heading, the free space on the right
        self.parts: list[tuple[str, int, str]] = []  # (label, bytes, colour key)
        self.used = self.total = 0
        self.setObjectName("Storage")  # its focus frame is in the style sheet (room for it kept)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(D.METRIC['inset'], D.METRIC['marker'], D.METRIC['inset'], D.METRIC['marker'])
        lay.setSpacing(D.METRIC['inset'])
        head = QHBoxLayout()
        lay.addLayout(head)  # (first, so everything put in it belongs to this widget from the start)
        self.title = QLabel(t("iCloud storage"))
        self.title.setObjectName("Hint")
        self.amount = QLabel("")
        self.amount.setObjectName("Amount")
        self.big = QLabel("")
        self.big.setObjectName("StorageBig")
        self.card: StorageCard | None = None  # made at the first visit of the pointer
        self.shares: list[tuple[QLabel, QLabel]] = []
        self.bar = QWidget(self)
        self.bar.setFixedHeight(D.METRIC['inset'])
        self.bar.paintEvent = self._paint_bar  # type: ignore[method-assign]
        if large:
            head.setSpacing(D.SPACE["s"])
            head.addWidget(self.big, 0, Qt.AlignBaseline)
        head.addWidget(self.title, 0, Qt.AlignBaseline if large else Qt.Alignment())
        if large:
            head.addStretch(1)
        else:  # the panel: one line; the parts and what is free open with a click
            head.setSpacing(D.SPACE['m'])
            head.addWidget(self.bar, 1, Qt.AlignVCenter)
        head.addWidget(self.amount, 0, Qt.AlignBaseline if large else Qt.Alignment())
        if large:
            lay.addWidget(self.bar)
            columns = QHBoxLayout()  # each part under the bar: its name, and its size in the window's own text
            columns.setSpacing(D.SPACE["l"])
            lay.addLayout(columns)
            for _ in range(3):
                name, size = QLabel(""), QLabel("")
                name.setObjectName("Legend")
                name.setTextFormat(Qt.RichText)
                size.setObjectName("PartValue")
                pair = QHBoxLayout()
                pair.setSpacing(D.SPACE["s"])
                pair.addWidget(name)
                pair.addWidget(size)
                pair.addStretch(1)
                columns.addLayout(pair, 1)
                self.shares.append((name, size))
        self.legend = QLabel("")
        self.legend.setObjectName("Legend")
        self.legend.setTextFormat(Qt.RichText)
        lay.addWidget(self.legend)
        self.details = QLabel("")
        self.details.setObjectName("Legend")
        self.details.setWordWrap(True)
        lay.addWidget(self.details)
        self.details.hide()
        self.legend.hide()
        if large:
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(D.METRIC['gutter'])
            self.title.setObjectName("StorageHead")
            self.amount.setObjectName("SetSub")
            self.bar.setFixedHeight(D.SPACE['s'])
            self.setFocusPolicy(Qt.NoFocus)  # (nothing to open: everything is shown)
            self.setCursor(Qt.ArrowCursor)

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        self._render()

    def set(self, used: int, total: int, parts: list) -> None:
        """parts: (label, bytes, key) as iCloud reports them; grouped here into Photos / Drive / Other."""
        self.used, self.total = used, total
        photos = sum(p[1] for p in parts if len(p) > 2 and str(p[2]).lower() == "photos")
        drive = sum(p[1] for p in parts if len(p) > 2 and str(p[2]).lower() == "docs")
        other = max(0, used - photos - drive)
        self.parts = [(t("Photos"), photos, "c_photos"), (t("Drive"), drive, "c_drive"), (t("Other"), other, "c_other")]
        self._render()

    def _render(self) -> None:
        size = storage_text

        def mono(n: int) -> str:  # (the numbers in Cascadia Mono, the words around them in Inter)
            return f"<span style=\"font-family:{D.stack('mono')}\">{size(n)}</span>"

        heard = t("{used} of {total}", used=size(self.used), total=size(self.total))
        used, total = size(self.used), size(self.total)
        if used.rpartition(" ")[2] == total.rpartition(" ")[2]:  # "74 / 200 GB": the unit once
            used = used.rpartition(" ")[0]
        self.amount.setText(f"{used} / {total}")
        if self.large:
            self.big.setText(size(self.used))
            self.title.setText(t("of {total} used", total=mono(self.total)))
            for (name, value), (label, n, key) in zip(self.shares, self.parts):
                name.setText(f'<span style="color:{self.c[key]};font-size:{D.PT["dot"]}pt">●</span>&nbsp; {label}')
                value.setText(size(n))
            self.amount.setText(t("{free} free", free=mono(max(0, self.total - self.used))))
        self.legend.setText("&nbsp;&nbsp;&nbsp;&nbsp;".join(
            f'<span style="color:{self.c[key]};font-size:{D.PT['dot']}pt">●</span>&nbsp;{label}&nbsp;<b>{size(n)}</b>'
            for label, n, key in self.parts if n))
        pct = round(100 * self.used / self.total) if self.total else 0
        self.details.setText(t("{pct}% used · {free} available", pct=pct, free=size(max(0, self.total - self.used))))
        text = t("iCloud storage") + ": " + heard + ". " + ", ".join(
            f"{label} {size(n)}" for label, n, _ in self.parts if n)
        self.setAccessibleName(text)
        if self.card is not None:
            self.card.set(self.used, self.total, self.parts, self.c)
        self.bar.update()

    def _show_card(self) -> None:
        if self.large or not self.total or not self.details.isHidden() or not self.isVisible():
            return
        if self.card is None:
            self.card = StorageCard(self)
        self.card.set(self.used, self.total, self.parts, self.c)
        self.card.open_at(self)

    def _hide_card(self) -> None:
        if self.card is not None:
            self.card.hide()

    def enterEvent(self, e) -> None:  # noqa: N802 - at once, without the usual wait for a tooltip
        self._show_card()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:  # noqa: N802
        self._hide_card()
        super().leaveEvent(e)

    def hideEvent(self, e) -> None:  # noqa: N802
        self._hide_card()
        super().hideEvent(e)

    def _paint_bar(self, _e) -> None:
        p = QPainter(self.bar)
        p.setRenderHint(QPainter.Antialiasing)
        paint_parts(p, QRectF(self.bar.rect()), self.parts, self.total, self.c)
        p.end()

    def _toggle(self) -> None:
        if self.large:
            return
        self._hide_card()  # (a click opens the same below the bar, to stay)
        show = self.details.isHidden()
        self.details.setVisible(show)
        self.legend.setVisible(show)
        top = self.window()
        if hasattr(top, "_size_list"):
            QTimer.singleShot(0, top, top._size_list)

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton:
            self._toggle()
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._toggle()
            return
        super().keyPressEvent(e)


class _RowDetail(ElidedLabel):
    """A service row's quiet line: always one line, ending in "…" when there is no room for all of it
    (a line that wrapped made its row, and the whole panel, taller). The row's tooltip then has it whole."""

    def __init__(self) -> None:
        super().__init__("", Qt.ElideRight)

    def clipped(self) -> bool:
        return self.fontMetrics().horizontalAdvance(self.text()) > self.contentsRect().width()

    def _update_tip(self) -> None:
        pass  # (no tooltip of its own: the row has one, wherever the pointer is on it)


class ServiceRow(QAbstractButton):
    """One service: icon, name, its counts and when it was last checked, on one line. A coloured dot
    appears only when the service needs attention.

    The rows stand on the panel itself with a thin line between them, no card around them. Each paints
    its own hover and focus ring: one rounded shape, as wide as the panel's content.
    The colours come from the style sheet: qproperty-hoverFill and qproperty-ringColor."""

    def _get_hover_fill(self) -> QColor:
        return self._hover_fill

    def _set_hover_fill(self, c) -> None:
        self._hover_fill = QColor(c)
        self.update()

    def _get_ring_color(self) -> QColor:
        return self._ring_color

    def _set_ring_color(self, c) -> None:
        self._ring_color = QColor(c)
        self.update()

    hoverFill = Property(QColor, _get_hover_fill, _set_hover_fill)  # noqa: N815 - a style sheet name
    ringColor = Property(QColor, _get_ring_color, _set_ring_color)  # noqa: N815

    def __init__(self, glyph_name: str, name: str, palette: dict[str, str]) -> None:
        super().__init__()
        self._hover_fill = QColor(*D.LAYER['black_0'])
        self._ring_color = QColor(*D.LAYER['black_0'])
        self.setObjectName("Row")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)  # Tab reaches it; Enter or Space opens it, like a button
        self.glyph_name = glyph_name
        self.setMinimumHeight(D.COMPONENT['service_line'])
        lay = QHBoxLayout(self)
        lay.setContentsMargins(D.SPACE['xxs'], D.SPACE['xs'], D.SPACE['s'], D.SPACE['xs'])
        lay.setSpacing(D.SPACE['xs'])
        self.icon = GlowTile(glyph_name, palette, service_color(palette, glyph_name) or palette["muted"],
                             size=D.SIZE["icon_button"], icon=D.SIZE["icon_grid"])
        self.name = QLabel(name)
        self.name.setObjectName("RowTitle")
        self._checked = ""
        self.detail = _RowDetail()
        self.detail.setObjectName("Muted")
        self.dot = QLabel()  # only there while something is wrong: the counts get its room otherwise
        self.dot.setFixedSize(D.SPACE['s'], D.SPACE['s'])
        self.when = QLabel()  # when the service was last checked, short ("23:17"), as the activity's times
        self.when.setObjectName("ActWhen")
        lay.addWidget(self.icon, 0, Qt.AlignVCenter)
        lay.addWidget(self.name, 0, Qt.AlignVCenter)
        lay.addSpacing(D.SPACE['s'])
        lay.addWidget(self.detail, 1, Qt.AlignVCenter)
        lay.addWidget(self.dot, 0, Qt.AlignVCenter)
        lay.addWidget(self.when, 0, Qt.AlignVCenter)
        self.apply_palette(palette)

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        self.icon.set_palette(palette, service_color(palette, self.glyph_name) or palette["muted"])

    def set(self, detail: str, state: str | None, checked: str = "", when: str = "",
            shorter: str | tuple = "") -> None:
        """detail: the one quiet line; checked: when it was last checked (tooltip and screen readers);
        when: the same, short, shown at the right; shorter: the line in fewer words, one or more, the longest
        first (without the size, then without the videos): the first that fits is shown, so a count is never
        cut in the middle ("86.4 …")."""
        self._checked = checked
        self._detail_full = detail
        self._detail_short = (shorter,) if isinstance(shorter, str) else tuple(shorter)
        self.when.setText(when)
        self.when.setVisible(bool(when))
        self.detail.setText(detail)
        self._fit_detail()
        flag = f", {t('Sync problem')}" if state == "error" else ""  # (the dot alone is colour only)
        self.setAccessibleName(f"{self.name.text()}: {detail}" + (f", {checked}" if checked else "") + flag)
        if state in (None, "idle", "syncing"):  # nothing to flag: the row stays quiet
            self.dot.hide()
        else:
            self.dot.setStyleSheet(f"background: {state_color(self.c, state)}; border-radius: {D.RADIUS['menu_item']}px;")
            self.dot.show()

    def _fit_detail(self) -> None:
        """The whole line where it fits; else the shorter one (design review, finding 40)."""
        full = getattr(self, "_detail_full", None)
        if full is not None:
            self.detail.setText(full)
            for shorter in self._detail_short:
                if shorter and self.detail.clipped():
                    self.detail.setText(shorter)
        self._tip()

    def _tip(self) -> None:
        """The detail in full when it is cut short, then when the service was last checked."""
        full = getattr(self, "_detail_full", None) or self.detail.text()
        lines = [full] if self.detail.clipped() or full != self.detail.text() else []
        self.setToolTip(plain_tip("\n".join(lines + ([self._checked] if self._checked else []))))

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        self._fit_detail()  # (more or less room: the detail may be cut short now, or fit again)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.layout().sizeHint().expandedTo(self.minimumSize())

    def hover_shape(self) -> QPainterPath:
        """Where the hover and the focus ring go."""
        mine = QPainterPath()
        mine.addRoundedRect(QRectF(self.rect()), D.RADIUS["card"], D.RADIUS["card"])
        return mine

    def paintEvent(self, e) -> None:  # noqa: N802
        hover = self.underMouse() and self._hover_fill.alpha()
        ring = self.hasFocus() and self._ring_color.alpha()
        if not (hover or ring):
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = self.hover_shape()
        if hover:
            p.fillPath(path, self._hover_fill)
        if ring:  # 2 px inside the shape: a 4 px line along its edge, clipped to the inside half
            p.setClipPath(path)
            p.setPen(QPen(self._ring_color, D.STROKE["inner_focus"]))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        p.end()

    def enterEvent(self, e) -> None:  # noqa: N802 - the tile glows while the row is under the pointer
        self.icon.set_hot(True)
        super().enterEvent(e)
        self.update()

    def leaveEvent(self, e) -> None:  # noqa: N802
        self.icon.set_hot(self.hasFocus())
        super().leaveEvent(e)
        self.update()

    def focusInEvent(self, e) -> None:  # noqa: N802 - and while it has keyboard focus
        self.icon.set_hot(True)
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e) -> None:  # noqa: N802
        self.icon.set_hot(self.underMouse())
        super().focusOutEvent(e)
        self.update()

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            if not e.isAutoRepeat():
                self.click()
            return
        super().keyPressEvent(e)


def _our_note_page(p) -> bool:
    """A page Skyfold wrote for a note (in the Notes folder), not any .html file that came from
    iCloud Drive: only those open in the browser; anything else is shown in File Explorer."""
    try:
        from ..config import Settings
        from ..notes_engine import _is_our_page

        notes = Settings.load().notes_dir
        return bool(notes) and p.resolve().is_relative_to(type(p)(notes).resolve()) and _is_our_page(p)
    except Exception:  # noqa: BLE001 - when in doubt, Explorer
        return False


def reveal(target: str) -> None:
    """Show what an activity entry is about: a note page opens in the browser, a file is selected
    in Explorer, a folder opens. If the file is gone, its folder opens instead."""
    import subprocess
    from pathlib import Path

    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    p = Path(target)
    if p.is_file() and p.suffix.lower() == ".html" and _our_note_page(p):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
    elif p.is_file():
        subprocess.Popen([os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "explorer.exe"), "/select,", str(p)])
    else:
        while not p.exists() and p.parent != p:
            p = p.parent
        if p.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))


def pass_line(c: dict[str, str]) -> QColor:
    """The thin line between two sync passes, on the panel's glass and in the Activity window."""
    line = QColor(c["text"])
    line.setAlphaF(D.COMPONENT["line_alpha"])
    return line


class ActivityRow(QFrame):
    """Activity entry: glyph, the file name with what happened to it (and where) on a second muted line,
    and the time. Entries about a
    file or folder open it when clicked; errors open their details. The same event repeated right
    after itself is counted on one row ("×3") instead of filling the list."""

    errorClicked = Signal(object)

    def __init__(self, ts: str, kind: str, text: str, palette: dict[str, str], target: str = "",
                 area: str = "", pass_id: str = "") -> None:
        super().__init__()
        self.setObjectName("ActRow")
        self.ts, self.kind, self.target, self.message, self.count = ts, kind, target, text, 1
        self.area, self.pass_id = area, pass_id  # which part of iCloud, and the sync pass (the list's groups)
        self.group_start = True  # the newest entry of its sync pass: shows the time; a line above it
        self.divider = False  # a line above this row: another sync pass starts here (set by the panel)
        if target or kind == "error":
            self.setProperty("link", True)
            self.setCursor(Qt.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(D.SPACE['xxs'], D.METRIC['compact_pad'], D.SPACE['s'], D.METRIC['compact_pad'])
        lay.setSpacing(D.SPACE['xs'])
        self.tile = TintTile(32, 9)  # drawn smoothly (a style sheet's rounded corners are jagged)
        self.tile.setObjectName("FileTile")
        self.thumbed = False
        tl = QVBoxLayout(self.tile)
        tl.setContentsMargins(0, 0, 0, 0)
        self.icon = QLabel()
        self.icon.setAlignment(Qt.AlignCenter)
        tl.addWidget(self.icon)
        self.title_text, self.detail_text = split_activity(text, kind)
        self.text = QLabel(self)  # use the row's child geometry even before the first layout
        self.text.setObjectName("ActTitle")
        self.text.setMinimumWidth(0)
        self.text.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.detail = QLabel(self)  # what happened, and where: "Deleted in iCloud · iCloud Drive/Downloads"
        # (a child from the start: shown without a parent it would flash up as a window of its own)
        self.detail.setObjectName("Hint")
        self.detail.setMinimumWidth(0)
        self.detail.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.detail.setVisible(bool(self.detail_text))
        self.when = QLabel(fmt_time(ts))
        self.when.setObjectName("ActWhen")
        from .safe_text import plain

        plain(self.text, self.detail, self.when)  # (file and note names come from iCloud: never HTML)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(self.text)
        col.addWidget(self.detail)
        lay.addWidget(self.tile, 0, Qt.AlignVCenter)
        lay.addLayout(col, 1)
        lay.addWidget(self.when, 0, Qt.AlignVCenter)
        if target or kind == "error":
            self.setFocusPolicy(Qt.StrongFocus)  # Tab reaches it; Enter or Space opens it
        # The column can shrink without the row resizing (date, group boundary or scrollbar).
        self.text.installEventFilter(self)
        self._set_title()
        self.apply_palette(palette)
        self.refresh()
        # every row the same height, with or without its second line: the list is a whole number
        # of rows tall and the wheel moves one row at a time
        self.text.ensurePolished()
        self.detail.ensurePolished()
        self.setFixedHeight(max(42, self.text.fontMetrics().height() + self.detail.fontMetrics().height() + 10))

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() in (QEvent.Resize, QEvent.Show) and watched is self.text:
            self._set_title()
        return super().eventFilter(watched, event)

    def _set_title(self) -> None:
        title = self.title_text + (f"  (×{self.count})" if self.count > 1 else "")
        self.text.ensurePolished()
        width = self.text.contentsRect().width()
        self.text.setText(self.text.fontMetrics().elidedText(title.replace(chr(10), " "), Qt.ElideMiddle, width))
        if self.detail_text:
            self.detail.ensurePolished()
            # Both labels share the same column. Its second child may still have the old geometry.
            self.detail.setText(self.detail.fontMetrics().elidedText(self.detail_text, Qt.ElideMiddle, width))
        # The action comes first. A summary without a recorded target must not invent a path.
        action = self.detail_text.split(" · ", 1)[0] if self.detail_text and self.target else self.message
        tip = [action + (f"  (x{self.count})" if self.count > 1 else "")]
        if self.target:
            tip.append(self.target)
        if self.kind == "error":
            from ..error_help import short

            why = short(self.message)
            if why:
                tip.append(why)
        if self.kind == "error" and not self.target:
            tip.append(t("Click for details"))
        from .safe_text import plain_tip

        # Until the first layout we cannot tell whether the whole message fits.
        useful = (not self.text.isVisible() or self.target or self.detail_text
                  or self.kind == "error" or self.text.text() != title)
        self.setToolTip(plain_tip("\n".join(tip)) if useful else "")
        self.setAccessibleDescription("\n".join(x for x in (self.message, self.target, fmt_time(self.ts)) if x))

    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        if self.thumbed:
            self._draw_thumb()  # the photo itself is shown (in greys in Stealth)
            return
        if self.kind == "error":
            name, color = "error", palette["err_text"]
        else:
            name = ACTIVITY_GLYPH.get(self.kind) or file_glyph(self.title_text if self.detail_text else "", self.kind)
            color = self._service_colour(palette)
            if self._service_key() == "note" and self.kind not in ("trash", "error"):
                name = "note"  # a note changed: the note glyph, not an arrow (told by the service, not its
                # colour: in Stealth every service has the same grey)
        self.tile.set_fill(None)  # the bare glyph in the service's colour, no tile behind it (D24)
        self.icon.setPixmap(glyph(name, color, D.METRIC['lead']).pixmap(QSize(D.METRIC['lead'], D.METRIC['lead'])))

    def _service_key(self) -> str | None:
        """The service this entry is about: folder (Drive), note, bookmark, photo, or None."""
        known = {"drive": "folder", "notes": "note", "bookmarks": "bookmark", "photos": "photo"}.get(self.area)
        if known:
            return known
        where = f"{self.detail_text} {self.target}".lower()  # (entries from before 1.5 have no area)
        if "icloud drive" in where or self.message.lower().startswith("drive:"):
            return "folder"
        if "note" in where or "bilje" in where:
            return "note"
        if "bookmark" in where or "oznak" in where:
            return "bookmark"
        if Thumbs.wanted(self.target) or "photo" in where or "fotograf" in where:
            return "photo"
        return None

    def _service_colour(self, palette: dict[str, str]) -> str:
        """The colour of the service this entry is about (Photos pink, Drive blue, Notes amber...)."""
        key = self._service_key()
        return (service_color(palette, key) if key else None) or palette["muted"]

    def set_thumb(self, img: QImage) -> None:
        """The photo this entry is about, in place of the icon."""
        if img.isNull():
            return
        self.thumbed = True
        self._thumb = img
        self.tile.set_fill(None)
        self._draw_thumb()

    def _draw_thumb(self) -> None:
        img = getattr(self, "_thumb", None)
        if img is None:
            return
        if monochrome(getattr(self, "c", {})):  # Stealth: the photo in greys, like everything else
            img = img.convertToFormat(QImage.Format_Grayscale8)
        self.icon.setPixmap(rounded(img, 32, 8, max(1.0, self.devicePixelRatioF())))

    def set_group(self, start: bool, divider: bool, end: bool = True) -> None:
        """Entries of one sync pass go together, with a thin line above the pass (as in Activity) and
        the time on its newest entry only."""
        if (start, divider, end) != (self.group_start, self.divider, getattr(self, "group_end", True)):
            self.group_start, self.divider, self.group_end = start, divider, end
            self.refresh()
            self.update()

    def paintEvent(self, e) -> None:  # noqa: N802
        super().paintEvent(e)
        if self.divider:  # drawn inside the row, so every row keeps one height
            p = QPainter(self)
            p.fillRect(QRectF(D.SPACE["s"], 0, self.width() - 2 * D.SPACE["s"], D.METRIC["hairline"]), pass_line(self.c))
            p.end()

    def refresh(self) -> None:
        self.when.setText(_short_time(self.ts) if self.group_start else "")
        self.when.setAccessibleDescription(fmt_time(self.ts))
        self.when.setToolTip("" if self.toolTip() else fmt_time(self.ts))
        self.setAccessibleName(", ".join(x for x in (self.title_text, self.detail_text, self.when.text()) if x))

    def _activate(self) -> None:
        if self.target:
            reveal(self.target)
        elif self.kind == "error":
            self.errorClicked.emit(self)

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and (self.target or self.kind == "error"):
            self._activate()
            return
        super().keyPressEvent(e)

    def same_as(self, kind: str, text: str, target: str = "") -> bool:
        return self.kind == kind and self.message == text and (target or "") == (self.target or "")

    def bump(self, ts: str, target: str = "") -> None:
        self.count += 1
        self.ts = ts
        self.target = target or self.target
        self._set_title()
        self.refresh()

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802 - Qt naming
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self._activate()
        super().mouseReleaseEvent(e)


class Banner(QFrame):
    clicked = Signal()

    def __init__(self, kind: str, button: str) -> None:
        super().__init__()
        self.setObjectName({"warn": "Warn", "info": "Info"}.get(kind, "Err"))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(D.SPACE['m'], D.METRIC['gutter'], D.METRIC['gutter'], D.METRIC['gutter'])
        self.text = QLabel()
        self.text.setTextFormat(Qt.PlainText)
        self.text.setWordWrap(True)
        self.btn = QPushButton(button)
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.clicked.connect(self.clicked)
        lay.addWidget(self.text, 1)
        lay.addWidget(self.btn)


class Flyout(QWidget):
    syncNow = Signal()
    clearActivity = Signal()
    cancelSync = Signal()
    openFolder = Signal()
    togglePause = Signal()
    openSettings = Signal()
    login = Signal()
    reviewPending = Signal()
    setup = Signal()
    findMy = Signal()
    allActivity = Signal()  # the Activity window: the whole history with its numbers
    serviceClicked = Signal(str)  # "photos" | "drive" | "notes" | "bookmarks"
    folderClicked = Signal(str)  # the folder of "photos" | "drive" | "notes"
    openUpdate = Signal()

    WIDTH = D.METRIC['panel']

    def __init__(self, palette: dict[str, str]) -> None:
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.c = palette
        self.setObjectName("Root")
        self.setWindowTitle(APP_NAME)
        self.setAccessibleName(APP_NAME)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(self.WIDTH)
        self.setFocusPolicy(Qt.StrongFocus)
        from .backdrop import glass_supported

        from .glass import Glass, supported

        # Windows 11 with transparency effects: the panel is the family's drawn glass (glass.py)
        self.glass = glass_supported() and supported()
        self._glass = Glass()
        if self.glass:
            self.setAttribute(Qt.WA_TranslucentBackground)
        self.state = "idle"
        self.state_text = ""  # the worker's own words for this state (the card may show progress instead)
        self._progress_args: tuple | None = None  # the last progress shown for that state and text
        self.paused = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QWidget()
        body.setObjectName("Root")
        self._body = body
        self._scroll = QScrollArea()  # a small screen scrolls the content; the buttons never leave it
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)  # as tall as the panel's own sizing says
        self._scroll.setFocusPolicy(Qt.NoFocus)
        self._scroll.setWidget(body)
        outer.addWidget(self._scroll, 1)
        root = QVBoxLayout(body)
        # (8 px, and 8 more inside every row: the hover reaches past the text on both sides)
        root.setContentsMargins(D.SPACE['s'], D.SPACE['l'], D.SPACE['s'], D.SPACE['s'])
        root.setSpacing(D.SPACE['s'])

        # header
        head = QHBoxLayout()
        head.setContentsMargins(D.SPACE['s'], 0, 0, 0)
        # the brand mark: the cloud in the accent colour on its tint, glowing under the pointer
        logo = LogoTile(36)  # the app's own icon, as on the taskbar
        self._brand = logo
        titles = QVBoxLayout()
        titles.setSpacing(0)
        app_title = QLabel(APP_NAME)
        app_title.setObjectName("PanelTitle")
        self.account = QLabel(t("Not signed in"))  # shown as the title's tooltip and in Settings
        self.account.setObjectName("Muted")
        self.account.hide()
        self._app_title = app_title
        status = QHBoxLayout()
        status.setSpacing(D.METRIC['compact_pad'])
        self.status_icon = QLabel()
        self.status_icon.setFixedSize(D.METRIC['small_glyph'], D.METRIC['small_glyph'])
        self._spin = QTimer(self)  # turns the sync arrows next to "Syncing…" while a pass runs
        self._spin.setInterval(16)  # (about 60 frames a second: a smooth turn)
        self._spin.setTimerType(Qt.PreciseTimer)
        self._spin.timeout.connect(self._spin_tick)
        self._spin_angle = 0.0
        from PySide6.QtCore import QElapsedTimer

        self._spin_clock = QElapsedTimer()  # the angles follow the clock, not the number of frames
        self._spin_base: QPixmap | None = None
        self.status_line = ElidedLabel("", Qt.ElideRight)  # (its whole text in a tooltip when cut)
        self.status_line.setObjectName("StatusLine")
        self.status_line.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        self.status_when = ElidedLabel("", Qt.ElideRight)  # "· checked just now", quiet, after it
        self.status_when.setObjectName("StatusLine")
        self.status_when.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        self.status_icon.hide()  # (idle until told otherwise)
        status.addWidget(self.status_icon, 0, Qt.AlignVCenter)
        status.addWidget(self.status_line)
        status.addWidget(self.status_when)
        status.addStretch(1)
        titles.addWidget(app_title)
        titles.addLayout(status)
        self.gear = HoverButton()
        self.gear.set_glyph("gear", palette, palette["muted"])
        self.gear.setIconSize(QSize(D.METRIC['lead'], D.METRIC['lead']))
        self.gear.setFixedSize(D.METRIC['field'], D.METRIC['field'])
        self.gear.setToolTip(t("Settings"))
        self.gear.setCursor(Qt.PointingHandCursor)
        self.gear.clicked.connect(self.openSettings)
        self.gear.setAccessibleName(t("Settings"))
        self.dot = StatusDot(palette)
        self.storage_ring = StorageRing(palette)
        self.storage_ring.hide()
        head.setSpacing(D.SPACE['m'])
        head.addWidget(logo)
        head.addLayout(titles, 1)
        self.dot.hide()  # the status line under the title says it now (kept for its state logic)
        head.addWidget(self.storage_ring, 0, Qt.AlignVCenter)
        from .notices import BellButton

        self.bell = BellButton(palette)  # this session's notifications (shown once the app attaches them)
        self.bell.clicked.connect(self.show_notices)
        self.bell.hide()
        self.notices_page = None
        self.thumbs = Thumbs(self)  # small pictures of the photos named in the activity list
        self.thumbs.ready.connect(self._thumb_ready)
        head.addWidget(self.bell, 0, Qt.AlignVCenter)
        head.addWidget(self.gear, 0, Qt.AlignVCenter)
        root.addLayout(head)
        self.head_bar = QProgressBar()  # how far a pass is, right under the header; its place stays kept
        self.head_bar.setTextVisible(False)
        self.head_bar.setRange(0, 1000)
        keep = self.head_bar.sizePolicy()
        keep.setRetainSizeWhenHidden(True)
        self.head_bar.setSizePolicy(keep)
        self.head_bar.hide()
        root.addWidget(self.head_bar)

        # status card (when it says "Sign-in required", clicking it signs in)
        flyout = self

        class _Card(SoftCard):
            def mouseReleaseEvent(self, e) -> None:  # noqa: N802 - Qt naming
                if flyout.state == "auth" and e.button() == Qt.LeftButton:
                    flyout.login.emit()
                super().mouseReleaseEvent(e)

            def enterEvent(self, e) -> None:  # noqa: N802 - Qt naming
                if flyout.state == "auth":  # it can be clicked: it shows it, like the other rows
                    self.setProperty("hot", True)
                    self.style().unpolish(self)
                    self.style().polish(self)
                super().enterEvent(e)

            def leaveEvent(self, e) -> None:  # noqa: N802 - Qt naming
                if self.property("hot"):
                    self.setProperty("hot", False)
                    self.style().unpolish(self)
                    self.style().polish(self)
                super().leaveEvent(e)

        card = _Card()
        card.setObjectName("Card")
        self.status_card = card
        cl = QVBoxLayout(card)
        cl.setContentsMargins(D.SPACE['m'], D.SPACE['s'], D.SPACE['m'], D.SPACE['s'])
        cl.setSpacing(D.SPACE['s'])
        # one height whenever it is there: the list below makes the room, the panel never moves
        card.setFixedHeight(D.METRIC['service_row'])
        row = QHBoxLayout()
        row.setSpacing(D.SPACE['m'])
        self.badge = StateBadge(palette, 38)
        row.addWidget(self.badge, 0, Qt.AlignVCenter)
        txt = QVBoxLayout()
        txt.setSpacing(D.METRIC['hairline'])
        txt.addStretch(1)
        self.status_title = QLabel(STATE_TITLES["idle"])
        self.status_title.setObjectName("HeroTitle")
        self.status_text = TwoLineLabel("", lines=1)  # one line, ending in "…"; the whole text in its tooltip
        self.status_text.setObjectName("HeroText")
        txt.addWidget(self.status_title)
        txt.addWidget(self.status_text)
        txt.addStretch(1)
        row.addLayout(txt, 1)
        self.review_btn = QPushButton(t("Review"))  # a large deletion waits: decided here, never by a card
        self.review_btn.setCursor(Qt.PointingHandCursor)
        self.review_btn.clicked.connect(self.reviewPending)
        self.review_btn.hide()
        row.addWidget(self.review_btn, 0, Qt.AlignVCenter)
        # a problem: its whole text, what it means and Try again, by mouse or by Tab (the card's line is
        # cut short; a tooltip alone can't be reached with the keyboard; design review, finding 14)
        self.details_btn = QPushButton(t("Details"))
        self.details_btn.setCursor(Qt.PointingHandCursor)
        self.details_btn.clicked.connect(self._problem_details)
        self.details_btn.hide()
        row.addWidget(self.details_btn, 0, Qt.AlignVCenter)
        cl.addLayout(row)
        self._progress: float | None = None
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1000)
        self.bar_label = QLabel()
        self.bar_label.setTextFormat(Qt.PlainText)
        self.bar_label.setObjectName("Hint")
        cl.addWidget(self.bar)
        cl.addWidget(self.bar_label)
        self.bar.hide()
        self.bar_label.hide()
        root.addWidget(card)

        self.pending_banner = Banner("warn", t("Review"))
        self.pending_banner.clicked.connect(self.reviewPending)
        self.pending_banner.hide()
        root.addWidget(self.pending_banner)
        self.auth_banner = Banner("err", t("Sign in"))
        self.auth_banner.clicked.connect(self.login)
        self.auth_banner.hide()
        root.addWidget(self.auth_banner)
        self.update_banner = Banner("info", t("Update"))
        self.update_banner.clicked.connect(self.openUpdate)
        self.update_banner.hide()
        root.addWidget(self.update_banner)

        # services
        services = QWidget()
        self.services_box = services
        sl = QVBoxLayout(services)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        self.row_photos = ServiceRow("photo", t("Photos"), palette)
        self.row_drive = ServiceRow("folder", t("iCloud Drive"), palette)
        self.row_notes = ServiceRow("note", t("Notes"), palette)
        self.row_bookmarks = ServiceRow("bookmark", t("Bookmarks"), palette)
        self._services = {"photos": self.row_photos, "drive": self.row_drive,
                          "notes": self.row_notes, "bookmarks": self.row_bookmarks}
        self._service_lines = {}
        for name, row in self._services.items():
            row.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)  # never squeezed below their text
            row.clicked.connect(lambda _checked=False, key=name: self.serviceClicked.emit(key))
            if name != "photos":
                sep = QFrame()
                sep.setObjectName("Sep")
                self._service_lines[name] = sep
                line = QHBoxLayout()  # as wide as the text, not as the hover
                line.setContentsMargins(D.SPACE['s'], 0, D.SPACE['s'], 0)
                line.addWidget(sep)
                sl.addLayout(line)
                sep.hide()
                row.hide()
            sl.addWidget(row)
        names = max(row.name.sizeHint().width() for row in self._services.values())
        for row in self._services.values():
            row.name.setMinimumWidth(names)  # the counts start in one column
        root.addWidget(services)

        self.storage_bar = StorageBar(palette)
        self.storage_bar.hide()
        root.addWidget(self.storage_bar)

        # activity
        sec = QHBoxLayout()
        sec.setContentsMargins(D.SPACE['s'], D.METRIC['inset'], D.SPACE['s'], 0)
        lbl = QLabel(t("Recent activity"))
        lbl.setObjectName("RowTitle")
        self.last_sync = QLabel("")
        self.last_sync.setObjectName("Hint")
        self.all_btn = QPushButton(t("All activity"))
        self.all_btn.setObjectName("ListLink")
        self.all_btn.setCursor(Qt.PointingHandCursor)
        self.all_btn.setToolTip(t("View activity and totals for up to 90 days"))
        self.all_btn.clicked.connect(self.allActivity)
        sec.addWidget(lbl)
        sec.addStretch(1)
        sec.addWidget(self.all_btn)
        self.last_sync.hide()  # each service row now shows its own "checked …" time
        root.addLayout(sec)
        self.list = RowScroll()  # one wheel notch, one row
        self.list.setWidgetResizable(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setFocusPolicy(Qt.NoFocus)  # its rows take the focus themselves
        self.list.setStyleSheet(f"QScrollBar:vertical {{ width: {D.METRIC['inset']}px; margin: 0; }}")  # a slim bar, only when it scrolls
        self._rows_box = QWidget()
        self._rows_box.setObjectName("Root")
        self._rows = QVBoxLayout(self._rows_box)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(0)
        self._rows.addStretch(1)
        self.list.setWidget(self._rows_box)
        self.empty = QLabel(t("No activity yet."))
        self.empty.setObjectName("Muted")
        self.empty.setAlignment(Qt.AlignCenter)
        root.addWidget(self.list)
        root.addWidget(self.empty)
        self._list_pad = QWidget()  # what is left under the last whole row: the panel keeps one height
        self._list_pad.setFixedHeight(0)
        root.addWidget(self._list_pad)
        self.list.hide()

        # footer: one primary button, then icon-only buttons (each with a tooltip and an accessible name)
        bar = QFrame()
        bar.setObjectName("BottomBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(D.SPACE['l'], D.METRIC['gutter'], D.SPACE['m'], D.METRIC['gutter'])
        bl.setSpacing(D.SPACE['xs'])

        def bar_button(text: str, slot, tip: str = "", kind=HoverButton) -> QToolButton:
            b = kind()
            b.setObjectName("Bar")
            b.setToolButtonStyle(Qt.ToolButtonIconOnly)
            b.setIconSize(QSize(D.METRIC['lead'], D.METRIC['lead']))
            b.setText(text)
            b.setAccessibleName(tip or text)  # (no tooltip: the footer stays quiet under the mouse)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(slot)
            bl.addWidget(b)
            return b

        self.sync_btn = bar_button(t("Sync now"), self._on_sync_clicked, kind=CenteredButton)
        self.sync_btn.setProperty("primary", True)
        self.sync_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.sync_btn.setIconSize(QSize(D.SPACE['l'], D.SPACE['l']))
        # as wide as the buttons beside it leave; Stop takes Sync now's place: the same size, the same spot
        self.sync_btn.setFixedHeight(D.METRIC['field'])
        self.sync_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        bl.setStretchFactor(self.sync_btn, 1)
        bl.addSpacing(D.SPACE['xs'])
        self.open_btn = bar_button(t("Open folder"), self._open_folder_menu)  # (iCloud Drive's, when it syncs)
        self.folder_btn = bar_button(t("Find My"), self.findMy, t("Find My devices…"))  # (name kept: other code refers to it)
        self.more_btn = bar_button(t("More"), self._more_menu)
        # Kept as objects (other code and the tests use them); their actions live in the "More" menu now.
        self.web_btn = bar_button(t("iCloud.com"), lambda: _open_url("https://www.icloud.com"))
        self.pause_btn = bar_button(t("Pause"), self.togglePause)
        self.web_btn.hide()
        self.pause_btn.hide()
        self._bottom = bar
        outer.addWidget(bar)
        self._bar_icons()
        self.set_paused(False)
        self._glass_style()

    def _glass_style(self) -> None:
        """Over the drawn glass (glass.py): everything see-through, so the glass shows under the cards."""
        if not self.glass:
            self.setStyleSheet("")
            return
        from .backdrop import glass_colours
        from .theme import focus_rules, tray_action_style

        g = glass_colours(self.c, QColor(self.c["bg"]).lightness() < 128)
        self.setStyleSheet(
            f"QWidget#Root {{ background: transparent; }}"
            f"QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; }}"
            f"SoftCard {{ qproperty-fill: {g['card']}; qproperty-stroke: {g['stroke']}; qproperty-shade: {g['shade']}; }}"
            f"SoftCard[hot=\"true\"] {{ qproperty-fill: {g['hover']}; }}"
            f"QFrame#BottomBar {{ background: {g['foot']}; border-top: {D.METRIC['hairline']}px solid {g['stroke']}; }}"
            f"ServiceRow#Row {{ qproperty-hoverFill: {g['hover']}; }}"
            f"QFrame#ActRow[link=\"true\"]:hover {{ background: {g['hover']}; }}"
            "QToolButton#Bar { background: transparent; border-color: transparent; }"
            + tray_action_style(self.c)
            + f"QFrame#Sep {{ background: {g['stroke']}; }}"
            # last: the keyboard focus in its solid colours (the see-through edges above tinted it)
            + focus_rules(self.c))

    def paintEvent(self, e) -> None:  # noqa: N802
        if self.glass:
            # The drawn glass fills the whole panel (Windows rounds its corners and draws its shadow);
            # without a snapshot, the window's solid colour.
            p = QPainter(self)
            if not self._glass.paint(p, self, self.c):
                p.fillRect(self.rect(), QColor(self.c["bg"]))
            return
        super().paintEvent(e)

    def _more_menu(self) -> None:
        from .menus import Menu

        menu = Menu(self.c, self)  # (rounded, 32 px items with 16 px icons, as in the 1.1 design)
        menu.add("globe", t("Open iCloud.com"), self.web_btn.click)
        pause = menu.add("play" if self.paused else "pause",
                         t("Resume syncing") if self.paused else t("Pause all syncing"), self.togglePause.emit)
        pause.setEnabled(self.state not in ("auth", "setup"))
        menu.set_glyph(pause, "play" if self.paused else "pause")  # (quieter while it can't be used)
        if self._activity_rows():
            # the list is emptied here only: the history in All activity and the files stay
            menu.add("clock", t("Hide recent activity"), self._clear_activity)
        menu.exec(self.more_btn.mapToGlobal(self.more_btn.rect().topRight())
                  - QPoint(menu.sizeHint().width(), menu.sizeHint().height() + 4))

    def _bar_icons(self) -> None:
        for button, name in ((self.open_btn, "folder"), (self.web_btn, "globe"), (self.folder_btn, "pin"),
                             (self.more_btn, "more")):
            button.set_glyph(name, self.c, self.c["muted"])

    def _open_folder_menu(self) -> None:
        """Opens the iCloud Drive folder straight away (the photos folder while Drive isn't synced):
        Photos and Notes have their own windows from their rows."""
        s = getattr(self, "_stats", {}) or {}
        self.folderClicked.emit("drive" if s.get("drive_enabled") else "photos")

    def apply_palette(self, palette: dict[str, str]) -> None:
        """Called when Windows switches light/dark: re-tint the hand-drawn icons."""
        self.c = palette
        self._glass_style()
        self.gear.set_glyph("gear", palette, palette["muted"])
        self.bell.apply_palette(palette)
        if self.notices_page is not None:
            self.notices_page.apply_palette(palette)
        self._brand.set_palette(palette, palette["accent_fg"])
        self.dot.c = palette
        self.badge.set_palette(palette)
        self.storage_ring.c = palette
        self.storage_ring.update()
        self.storage_bar.apply_palette(palette)
        self._bar_icons()
        self.set_paused(self.paused)
        self.set_state(self.state, self.state_text)  # (redrawn as it was, progress description included)
        for w in self._activity_rows():
            w.apply_palette(palette)
        for row in self._services.values():
            row.apply_palette(palette)

    # state updates -------------------------------------------------------------
    def _on_sync_clicked(self) -> None:
        log.info("Panel: main button clicked (state %s)", self.state)
        if self.state == "syncing":
            self.cancelSync.emit()
        elif self.state == "auth":
            self.login.emit()
        elif self.state == "setup":
            self.setup.emit()
        elif self.state == "paused":
            self.togglePause.emit()
        else:
            self.syncNow.emit()

    def set_account(self, apple_id: str) -> None:
        from PySide6.QtGui import QFontMetrics

        current = (apple_id or "").strip().lower()
        if current and getattr(self, "_shown_account", "") not in ("", current):
            # Do not wait for the worker to finish an old slow request before
            # switching the panel's data along with its account label.
            self.forget_activity()
            self.set_pending(None)
            self.set_stats({})
        self._shown_account = current
        text = apple_id or t("Not signed in")
        self.account.setText(QFontMetrics(self.account.font()).elidedText(text, Qt.ElideMiddle, 170))
        from .safe_text import plain_tip

        self._app_title.setToolTip(plain_tip(apple_id or text))

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        self.pause_btn.setIcon(glyph("play" if paused else "pause", self.c["muted"]))
        self.pause_btn.setText(t("Resume") if paused else t("Pause"))
        self.pause_btn.setAccessibleName(t("Resume syncing") if paused else t("Pause syncing"))

    def _dot_state(self) -> str:
        if self.state == "idle" and getattr(self, "_pending_text", ""):
            return "attention"
        if self.state == "idle" and self._idle_note():
            return "note"  # ended for a reason (stopped, uploads waiting): a neutral sign, never the green tick
        return self.state

    def set_state(self, state: str, text: str) -> None:
        if state == "syncing" and self.state != "syncing":
            from datetime import datetime as _dt

            self._started = _dt.now().strftime("%H:%M")  # "Started at 09:42" in the footer
        # The same state and words again (a new theme, a deletion question, Drive reporting while Photos
        # syncs): drawn anew as they were, with the progress it showed ("Downloading photos" stayed
        # "Syncing…" until the next progress report).
        again = state == self.state and text == self.state_text
        if not again or state != "syncing":
            self._progress_args = None
        self.state = state
        self.state_text = text
        self.dot.set_state(self._dot_state())
        self.status_title.setText(STATE_TITLES.get(state, state))
        line = ("" if text.rstrip(".…") == STATE_TITLES.get(state, "").rstrip(".…")
                else short_text(text, 260 if state in ("error", "auth") else 110))
        # Only shorten known prompts. A specific sign-in error must still explain its cause.
        if state == "setup" and text == t("Choose where your photos should be kept before the first sync."):
            line = t("Choose a folder before the first sync.")
        elif state == "auth":
            line = {
                t("Sign in with your Apple ID to start syncing."): t("Sign in with your Apple ID to sync."),
                t("You are signed out. Sign in to continue."): t("Signed out. Sign in to continue."),
                t("Your session has expired. Please sign in again."): t("Session expired. Sign in again."),
            }.get(text, line)
        self.status_text.setText(line, text if state in ("setup", "auth") and line and line != text else "")
        self.status_text.setVisible(bool(self.status_text.text()))
        self._dot_tip()
        self.status_card.setCursor(Qt.PointingHandCursor if state == "auth" else Qt.ArrowCursor)
        syncing = state == "syncing"
        self.bar.hide()  # the header's thin bar shows the progress
        self.bar_label.hide()
        if not syncing:
            self._progress = None
        if self._progress_args is None:
            self.head_bar.hide()
        self._render_hero()
        self._render_services()
        self.auth_banner.hide()  # the status card and the main button already say "Sign in"
        if state == "auth":
            self.auth_banner.text.setText(t("Signing in to iCloud is required to sync."))
        name, label = {"syncing": ("close", t("Stop")), "setup": ("folder", t("Set up")),
                       "auth": ("cloud", t("Sign in")), "paused": ("play", t("Resume"))}.get(
            state, ("sync", t("Sync now")))
        self.sync_btn.setText(label)
        self.sync_btn.setAccessibleName(t("Resume syncing") if state == "paused" else label)
        quiet = state == "syncing"  # Stop is the red button in the same place; the rest is the accent
        if bool(self.sync_btn.property("wide")) != quiet:
            self.sync_btn.setProperty("primary", not quiet)
            self.sync_btn.setProperty("wide", quiet)
            self.sync_btn.style().unpolish(self.sync_btn)
            self.sync_btn.style().polish(self.sync_btn)
        self.sync_btn.setIcon(glyph("stop" if quiet else name, self.c["err" if quiet else "accent_fg"]))
        self.sync_btn.set_glyph("stop" if quiet else name)  # drawn centred with the text, in its colour
        self.sync_btn.setEnabled(True)  # paused: this button is the way to continue
        self._status_line()
        self._size_list()
        if self._progress_args is not None:
            self.set_progress(*self._progress_args)

    def _card_needed(self) -> bool:
        """The status card is there only when it has something the header can't say in one line: a problem,
        a question, or why a pass ended. All is well, syncing and paused are in the header."""
        state = self._dot_state()
        return state in ("error", "auth", "setup", "attention", "offline") or (
            state == "note" and bool(self._idle_note_lines()[1]))

    def _render_hero(self) -> None:
        """The status card: its badge, and a quiet second line when all is well."""
        self.status_card.setVisible(self._card_needed())
        if self.state != "syncing" and self.status_text.objectName() != "HeroText":
            self.status_text.setObjectName("HeroText")
            self.status_text.style().unpolish(self.status_text)
            self.status_text.style().polish(self.status_text)
        state = self._dot_state()
        self.badge.set_state(state, self._progress if self.state == "syncing" else None)
        pending = state == "attention"
        self.review_btn.setVisible(pending)
        self.details_btn.setVisible(not pending and self.state == "error" and bool(self.state_text))
        self.details_btn.setAccessibleName(f"{t('Details')}: {self.state_text}" if self.state == "error" else t("Details"))
        if pending:
            self.status_title.setText(t("Deletion needs your OK"))
            self.status_text.setText(getattr(self, "_pending_short", "") or self._pending_text, self._pending_text)
            self.status_text.show()
        elif self.state == "idle" and self._idle_note():
            # The pass ended for a reason worth saying ("Sync stopped.", uploads waiting, more notes to
            # come): said as it is, never the green "Up to date" (that read as done when it wasn't)
            head, rest = self._idle_note_lines()
            self.status_title.setText(head)
            self.status_text.setText(rest)
            self.status_text.setVisible(bool(rest))
        elif self.state == "idle":
            self.status_title.setText(t("Up to date"))
            self.status_text.setText(t("Open a service below to see more."))
            self.status_text.show()

    def _idle_note(self) -> str:
        """Idle with the worker's reason why the pass ended, when that isn't simply "all in sync"."""
        text = (self.state_text or "").strip()
        if self.state != "idle" or not text:
            return ""
        plain = {t("Everything is in sync.").rstrip(".…"), STATE_TITLES["idle"].rstrip(".…")}
        return "" if text.rstrip(".…") in plain else text

    def _idle_note_lines(self) -> tuple[str, str]:
        """"Sync stopped." -> ("Sync stopped", ""); "Downloads are up to date. Uploads … are waiting." ->
        the first sentence as the card's title, the rest below it."""
        head, _, rest = self._idle_note().partition(". ")
        return head.rstrip(".…"), short_text(rest.strip(), 110)

    def _status_line(self) -> None:
        state = self._dot_state()
        title = STATE_TITLES.get(self.state, self.state)
        if state == "attention":
            title = t("Waiting for your OK")
        elif self._idle_note():
            title = self._idle_note_lines()[0]  # (not "Everything is in sync" above a stopped pass)
        icon = {"idle": "check", "syncing": "sync", "paused": "pause", "error": "error", "auth": "error",
                "offline": "cloud", "setup": "folder", "attention": "error"}.get(state, "check")
        color = state_color(self.c, state)
        if icon == "sync":  # syncing: the turning arrows (the user liked them; other states show a dot)
            pix = glyph("sync", color, D.METRIC['small_glyph']).pixmap(QSize(D.METRIC['small_glyph'], D.METRIC['small_glyph']), max(1.0, self.devicePixelRatioF()))
        else:
            pix = _status_dot(color, max(1.0, self.devicePixelRatioF()))
        self.status_icon.setPixmap(pix)
        self.status_icon.setVisible(state != "idle" or bool(self._idle_note()))  # all is well: the words say it
        self._status_time()
        if icon == "sync" and animations_on():
            self._spin_base = pix
            if not self._spin_clock.isValid():
                self._spin_clock.start()
            if self.isVisible() and not self._spin.isActive():
                self._spin.start()
        else:
            self._spin.stop()
            self._spin_base = None
            self._spin_angle = 0.0
            self._spin_clock.invalidate()
        if self._progress_args is None or self.state != "syncing":  # (else the header keeps its progress)
            self.status_line.setText(title)
        self.status_line.setStyleSheet(f"color: {color};")

    def _spin_tick(self) -> None:
        if self._spin_base is None or not self.isVisible():
            return  # hidden panel: nothing to draw
        ms = self._spin_clock.elapsed() if self._spin_clock.isValid() else 0
        # each turns at its own steady speed and wraps on its own: the ring's arc used to follow the
        # arrows' angle x 1.6, which jumped back from 216° to 0° each time the arrows came round
        self._spin_angle = (ms * ARROWS_DEG_PER_MS) % 360
        dpr = self._spin_base.devicePixelRatio()
        canvas = QPixmap(round(13 * dpr), round(13 * dpr))
        canvas.setDevicePixelRatio(dpr)
        canvas.fill(Qt.transparent)
        p = QPainter(canvas)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(6.5, 6.5)
        p.rotate(self._spin_angle)
        p.translate(-6.5, -6.5)
        p.drawPixmap(0, 0, self._spin_base)
        p.end()
        self.status_icon.setPixmap(canvas)
        self.badge.spin((ms * RING_DEG_PER_MS) % 360)

    def set_progress(self, done: int, total: int, text: str) -> None:
        if self.state != "syncing" or total <= 0:
            return
        self._progress_args = (done, total, text)
        self.bar.setValue(int(1000 * min(done, total) / total))
        self._progress = min(done, total) / total
        self.badge.set_state("syncing", self._progress)
        self.head_bar.setValue(self.bar.value())
        self.head_bar.show()
        if text:
            self.status_line.setText(text)
        if self.status_text.objectName() != "HeroMono":
            self.status_text.setObjectName("HeroMono")  # the numbers: "812 of 1,284 · 4.2 MB/s · ~3 min"
            self.status_text.style().unpolish(self.status_text)
            self.status_text.style().polish(self.status_text)
        if text and " · " in text:  # "Downloading photos · 812 of 1,284": the action above, the numbers below
            head, _, rest = text.partition(" · ")
            self.status_title.setText(head)
            text = rest
        text = break_at_dots(text) if text else text
        if text and text != self.status_text.text():
            lines_before = self.status_text.heightForWidth(max(1, self.status_text.width()))
            self.status_text.setText(text)  # one line of text: the status line itself
            self.status_text.show()
            if self.isVisible() and self.status_text.heightForWidth(max(1, self.status_text.width())) != lines_before:
                QTimer.singleShot(0, self, self._size_list)  # wraps to more or fewer lines: fit again
            self.dot.setToolTip(STATE_TITLES.get(self.state, self.state) + "\n" + text.replace(chr(0xA0), " "))


    def set_update(self, version: str | None) -> None:
        """A newer Skyfold is out (None: not, or already installed)."""
        if version:
            self.update_banner.text.setText(t("Skyfold {version} is available.", version=version))
        self.update_banner.setVisible(bool(version))
        if self.isVisible():
            self._size_list()

    def set_stats(self, stats: dict) -> None:
        self._stats = stats
        layout_changed = False
        for name, line in self._service_lines.items():
            enabled = bool(stats.get(name + "_enabled"))
            row = self._services[name]
            if row.isHidden() == enabled:
                line.setVisible(enabled)
                row.setVisible(enabled)
                layout_changed = True
        st = stats.get("storage")
        if st and st.get("total"):
            used, total = st["used"], st["total"]
            self.storage_ring.set_fraction(used / total)
            lines = [t("iCloud storage"),
                     t("{used} of {total}", used=storage_text(used), total=storage_text(total)),
                     ""]
            lines += [f"{p[0]}: {storage_text(p[1])}" for p in st.get("parts", [])]
            self.storage_ring.setToolTip("\n".join(lines).strip())
            self.storage_ring.setAccessibleName(t("iCloud storage") + f" {round(100 * used / total)}%")
            self.storage_bar.set(used, total, list(st.get("parts", [])))
            self.storage_bar.show()
        else:
            self.storage_bar.hide()
        # the newest check of any service that is on (each card shows its own; the footer the latest)
        times = [stats.get("last_sync")]
        if stats.get("drive_enabled"):
            times.append(stats.get("drive_last_sync"))
        if stats.get("notes_enabled"):
            times.append(stats.get("notes_last_sync"))
        if stats.get("bookmarks_enabled"):
            times.append(stats.get("bookmarks_last_sync"))
        self._last_sync_ts = max((x for x in times if x), default=None, key=_iso_key)
        self.refresh_times()
        if layout_changed:
            # A closed panel can be opened immediately after a Settings change. Recompute both
            # layout hints now, before show_at reserves activity space for the old number of rows.
            self.services_box.layout().activate()
            self._body.layout().invalidate()
            if self.isVisible():
                self._size_list()

    def set_error_areas(self, areas: list) -> None:
        """The services the error shown belongs to; [] = the whole app (every row is marked)."""
        self._error_areas = list(areas or [])
        self._render_services()

    def _row_state(self, area: str) -> str:
        """A service row's dot: an error only on the rows it belongs to (design review, finding 13)."""
        if self.state == "idle":
            return "idle"
        areas = getattr(self, "_error_areas", [])
        if self.state == "error" and areas and area not in areas:
            return "idle"
        return self.state

    def _render_services(self) -> None:
        s = getattr(self, "_stats", {}) or {}
        from ..ui_text import count_text as n
        detail = t("{photos} photos · {videos} videos · {size}", photos=n(s.get("photos", 0)),
                   videos=n(s.get("videos", 0)), size=fmt_bytes(s.get("bytes", 0)))
        shorter = (t("{photos} photos · {videos} videos", photos=n(s.get("photos", 0)), videos=n(s.get("videos", 0))),
                   t("{n} photos", n=n(s.get("photos", 0))))
        first = t("first sync in progress")
        first = first[:1].upper() + first[1:]
        when = s.get("last_sync")

        def checked(ts) -> str:
            return t("checked {when}", when=fmt_time(ts)) if ts else ""

        def short(ts) -> str:
            return _short_time(ts) if ts else ""

        if not when:
            detail += " · " + t("first sync in progress")
            shorter = first
        waiting = {"auth": t("Waiting for sign-in"), "setup": t("Not set up yet")}.get(self.state)
        if waiting and not when:
            detail, shorter = waiting, ""
        self.row_photos.set(detail, self._row_state("photos"), checked(when), short(when), shorter)
        self.folder_btn.setEnabled(self.state not in ("auth", "setup"))
        self.pause_btn.setEnabled(self.state not in ("auth", "setup"))
        if s.get("drive_enabled"):
            when = s.get("drive_last_sync")
            detail = t("{files} files · {size}", files=n(s.get("drive_files", 0)), size=fmt_bytes(s.get("drive_bytes", 0)))
            shorter = t("{n} files", n=n(s.get("drive_files", 0)))
            if not when:
                detail += " · " + t("first sync in progress")
                shorter = first
            if waiting and not when:
                detail, shorter = waiting, ""
            self.row_drive.set(detail, self._row_state("drive"), checked(when), short(when), shorter)
        else:
            self.row_drive.set("", None)
        if s.get("notes_enabled"):
            when = s.get("notes_last_sync")
            detail = t("{n} notes", n=n(s.get("notes_count", 0)))
            if not when:
                detail += " · " + t("first read pending")
            if waiting and not when:
                detail = waiting
            self.row_notes.set(detail, self._row_state("notes"), checked(when), short(when))
        else:
            self.row_notes.set("", None)
        if s.get("bookmarks_enabled"):
            when = s.get("bookmarks_last_sync")
            detail = (t("Safari · {n}", n=n(s.get("bookmarks_count", 0))) if when
                      else waiting or t("first read pending"))
            self.row_bookmarks.set(detail, self._row_state("bookmarks"), checked(when), short(when))
        else:
            self.row_bookmarks.set("", None)

    def _status_time(self) -> None:
        """After the state in the header: when Skyfold last checked. While syncing the progress stands
        there; when this pass began is in the tooltip."""
        ts = getattr(self, "_last_sync_ts", None)
        syncing = self.state == "syncing"
        shown = bool(ts) and self._dot_state() in ("idle", "paused")
        self.status_when.setText("· " + t("checked {when}", when=_footer_when(ts)) if shown else "")
        self.status_when.setVisible(shown)
        started = getattr(self, "_started", None)
        self.status_icon.setToolTip(t("Started") + " " + started if syncing and started else "")

    def refresh_times(self) -> None:
        ts = getattr(self, "_last_sync_ts", None)
        self.last_sync.setText(t("Last check: {when}", when=fmt_time(ts)) if ts else "")
        self._status_time()
        if self.state == "idle":
            self._render_hero()
        self._render_services()

    def _dot_tip(self) -> None:
        if self._dot_state() == "attention":
            tip = self._pending_text
        elif self._idle_note():
            tip = self._idle_note()
        else:
            tip = STATE_TITLES.get(self.state, self.state)
            if self.status_text.text():
                tip += "\n" + self.status_text.text().replace(chr(0xA0), " ")
        self.dot.setToolTip(tip)
        self.dot.setAccessibleName(tip)

    def set_pending(self, pending) -> None:
        self._pending_text = ""
        self._pending_short = ""
        if not pending:
            self.pending_banner.hide()
        else:
            from ..ui_text import count_text

            cloud = (getattr(pending, "files_to_pc", 0) or len(pending.to_pc)) if pending.to_pc else 0
            pc = (getattr(pending, "files_to_cloud", 0) or len(pending.to_cloud)) if pending.to_cloud else 0
            parts = []
            if cloud:
                parts.append(t("{n} deleted in iCloud", n=cloud))
            if pc:
                parts.append(t("{n} deleted on this PC", n=pc))
            self._pending_text = t("A large deletion is waiting for your OK: {what}.", what=t(" and ").join(parts))
            self._pending_short = (f"iCloud {count_text(cloud)} · PC {count_text(pc)}"
                                   if cloud and pc else "".join(parts))
            self.pending_banner.text.setText(self._pending_text)  # (said by the status card now)
        self.review_btn.setAccessibleDescription(self._pending_text)
        self.dot.set_state(self._dot_state())
        self._dot_tip()
        self._status_line()
        if not pending and self.state in STATE_TITLES:
            self.status_title.setText(STATE_TITLES[self.state])
        self._render_hero()
        self._size_list()

    MAX_ROWS_VISIBLE = 6
    TARGET_HEIGHT = D.COMPONENT["target_height"]  # the panel's height (less on a small screen): the same in every state
    MIN_LIST_HEIGHT = D.COMPONENT["min_list_height"]  # the panel keeps a calm, steady height instead of jumping with each entry
    MIN_ROWS = 1  # a small screen, or a banner while open: the list gives up whole rows, down to this many

    def _activity_rows(self) -> list["ActivityRow"]:
        return [self._rows.itemAt(i).widget() for i in range(self._rows.count() - 1)]

    def add_activity(self, ts: str, kind: str, text: str, target: str = "", area: str = "",
                     pass_id: str = "") -> None:
        rows = self._activity_rows()
        # its sync pass's newest entry so far: the new one goes on top of that pass (a pass stays together
        # even when another one wrote in between)
        at = next((i for i, r in enumerate(rows) if pass_id and r.pass_id == pass_id), 0)
        if rows and at < len(rows) and rows[at].same_as(kind, text, target) and rows[at].pass_id == pass_id \
                and rows[at].area == area and (pass_id or at == 0):
            rows[at].bump(ts, target)
            QTimer.singleShot(0, self, self._size_list)
            return
        row = ActivityRow(ts, kind, text, self.c, target, area, pass_id)
        row.errorClicked.connect(self._error_details)
        self._rows.insertWidget(at, row)
        if Thumbs.wanted(target):
            self.thumbs.request(target)
        if self._rows.count() - 1 > 60:  # keep the newest 60 (the last item is the stretch)
            old = self._rows.takeAt(self._rows.count() - 2).widget()
            old.deleteLater()
            self.thumbs.keep_only({r.target for r in self._activity_rows()})
        self._regroup()
        self.list.show()
        self.empty.hide()
        # after styles are applied, so heights are exact. (Every deferred call here names the panel as its
        # context: one still waiting when the panel was destroyed is dropped instead of raising
        # "Internal C++ object (Flyout) already deleted" in whatever runs the event loop next.)
        QTimer.singleShot(0, self, self._size_list)

    def _regroup(self) -> None:
        """Mark where each sync pass starts (newest first). An entry from outside a pass stands alone."""
        from .activity_window import pass_key

        prev = None
        for i, row in enumerate(self._activity_rows()):
            start = prev is None or pass_key(row.pass_id, row.area, row.ts) != pass_key(prev.pass_id, prev.area, prev.ts)
            if prev is not None:
                prev.set_group(prev.group_start, prev.divider, start)  # (the previous row ends its card here)
            row.set_group(start, start and i > 0)
            prev = row

    def _thumb_ready(self, target: str, img) -> None:
        for row in self._activity_rows():
            if row.target == target:
                row.set_thumb(img)

    def _problem_details(self) -> None:
        """The status card's problem in full: what Skyfold was doing, why, and what to do."""
        from PySide6.QtWidgets import QApplication

        from .dialogs import choose

        from ..error_help import explain

        message = self.state_text
        self.hide()
        got = choose(None, t("Sync problem"), explain(message),
                     [("copy", t("Copy text"), ""), ("close", t("Close"), "cancel"),
                      ("again", t("Try again now"), "primary")],
                     heading=t("Sync problem"), detail=message, kind="warning", palette=self.c)
        if got == "again":
            self.syncNow.emit()
        elif got == "copy":
            QApplication.clipboard().setText(message)

    def _error_details(self, row: "ActivityRow") -> None:
        from PySide6.QtWidgets import QApplication

        from .dialogs import choose

        from ..error_help import explain

        when = fmt_time(row.ts) + (f"  (×{row.count})" if row.count > 1 else "")
        # what it was doing, why it most likely happened, and whether you need to do anything
        text = t("Last seen: {when}", when=when) + "\n\n" + explain(row.message)
        self.hide()  # the panel closes on focus loss anyway; the dialog stands on its own
        # (the message names files from iCloud: the dialog shows plain text only, never HTML)
        got = choose(None, t("Sync problem"), text,
                     [("copy", t("Copy text"), ""), ("close", t("Close"), "cancel"),
                      ("again", t("Try again now"), "primary")],
                     heading=t("Sync problem"), detail=row.message, kind="warning", palette=self.c)
        if got == "again":
            self.syncNow.emit()
        elif got == "copy":
            QApplication.clipboard().setText(f"{row.message}\n{row.ts}")

    def _clear_activity(self) -> None:
        """Empty the list (Clear); the saved history stays for the Activity window."""
        self.forget_activity()
        self.clearActivity.emit()

    def forget_activity(self) -> None:
        """Empty the list now (Clear, sign-out, another Apple ID); nothing else changes."""
        self.thumbs.forget()  # (pictures still being read for these rows are dropped too)
        for row in self._activity_rows():
            self._rows.removeWidget(row)
            row.deleteLater()
        self.list.hide()
        self.empty.show()
        self._size_list()  # the empty-list line takes the list's place, at its height

    def _size_list(self) -> None:
        """Show up to four entries without empty space; scroll for older ones."""
        width = self.WIDTH - 2 * 16 - 12  # panel margins and room for the scroll bar
        rows = self._activity_rows()[: self.MAX_ROWS_VISIBLE]
        height = 0
        for row in rows:
            row.ensurePolished()
            row.text.ensurePolished()
            lay = row.layout()
            lay.activate()
            height += (lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else row.sizeHint().height()) + 1
        self._fit_width()
        self.services_box.show()
        self.list.setFixedHeight(max(height, self.MIN_LIST_HEIGHT if rows else 1) + 2)
        # One height in every state: the list (or the empty-list line) fills what the rest leaves.
        # (Whether the list is the one shown is asked of the list itself, not isVisible(): that is also
        # False while the panel is closed or shows the notifications page, and the panel was then sized
        # by the wrong one of the two, to shrink or grow at the next change.)
        listed = not self.list.isHidden()
        filler = self.list if listed else self.empty
        self._list_pad.setFixedHeight(0)
        if not listed:
            self.empty.setFixedHeight(self.MIN_LIST_HEIGHT)  # a set height: what the layout counts for it
        other = self._needed_height() - filler.height()
        card = 0 if self.status_card.isHidden() else self.status_card.height() + self._body.layout().spacing()
        # whole rows only, never one cut in half: the list is a whole number of rows tall (measured,
        # since the row height follows the font and the display scale). A row's own set height, not its
        # size hint: that is smaller for an entry without a second line, and the panel then came out
        # another height. With no entry yet a row is measured all the same: empty, the same panel.
        probe = rows[0] if rows else ActivityRow("", "download", "", self.c)
        step = max(30, probe.minimumHeight())
        if not rows:
            probe.deleteLater()
        # the panel's height is the one without the status card (the nearest whole number of rows: 3, not 2.9
        # cut to 2); when the card is there, the list gives up whole rows and the rest lies under it
        usual = max(2, round((self.TARGET_HEIGHT - other + card) / step)) * step
        fill = usual - card if card else usual
        shown = max(self.MIN_ROWS, fill // step) * step
        filler.setFixedHeight(shown)  # the same height with or without entries
        self._list_pad.setFixedHeight(max(0, fill - shown))
        room = self._limit() - (self._needed_height() - filler.height() - self._list_pad.height())
        if filler.height() + self._list_pad.height() > room:  # the list gives way first; below that the panel content scrolls
            # (whole rows here too: the room left on a small screen is any number of pixels, e.g. 80 for
            # 45 px rows on a 640 px screen at 125 %, and the list took exactly that, the last row cut)
            filler.setFixedHeight(max(self.MIN_ROWS, room // step) * step)
            # what is left under the last whole row: the panel fills the screen's room, and so has
            # nowhere to grow to (one height) when a banner then takes a row
            self._list_pad.setFixedHeight(max(0, room - filler.height()))
        held = getattr(self, "_held", None)
        if held and self.isVisible():
            # Open: the panel keeps the height it opened with, whatever comes or goes (a banner, the
            # storage details, the first entry and its "Clear"). The list gives up whole rows for what
            # needs more room; what is left over lies under it.
            self._list_pad.setFixedHeight(0)
            over = self._needed_height() - held
            if over > 0:
                filler.setFixedHeight(max(self.MIN_ROWS * step, filler.height() - -(-over // step) * step))
                over = self._needed_height() - held
            if over < 0:
                self._list_pad.setFixedHeight(-over)
        self._fit()
        if held and self.isVisible():
            self._held = max(held, self.height())  # grew because it had to: never smaller again while open

    def refresh_activity_times(self) -> None:
        for w in self._activity_rows():
            w.refresh()

    # placement -----------------------------------------------------------------
    def _screen(self):
        """The screen the panel opens on: the one the tray icon was clicked on, not wherever the
        window was last."""
        click = getattr(self, "_click", None)
        if click is not None:
            return placement.screen_at(click)
        return self.screen() or QGuiApplication.primaryScreen()

    def _limit(self) -> int:
        return self._screen().availableGeometry().height() - 2 * placement.GAP

    def _fit_width(self) -> None:
        """At most 376 px, never wider than the screen (e.g. a small display at 225 %)."""
        w = max(200, min(Flyout.WIDTH, self._screen().availableGeometry().width() - 2 * placement.GAP))
        if w != self.WIDTH or self.width() != w:
            self.WIDTH = w
            self.setFixedWidth(w)
            # A very narrow screen keeps the icon and the accessible name.
            self.sync_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if w >= 300 else Qt.ToolButtonIconOnly)
        self.sync_btn.ensurePolished()
        # It takes all the room the icon buttons leave, whatever its label says: Sync now and Stop share
        # it, so the button never jumps, and "Synchronisieren" has room.
        self.sync_btn.setMinimumWidth(D.METRIC['input'])
        self.sync_btn.setMaximumWidth(w if w >= 300 else D.METRIC['input'])

    def _needed_height(self) -> int:
        lay = self._body.layout()
        lay.activate()
        body = lay.totalHeightForWidth(self.WIDTH) if lay.hasHeightForWidth() else lay.totalSizeHint().height()
        bar = self._bottom.layout()
        bar.activate()
        return body + bar.totalSizeHint().height()

    def _fit(self) -> None:
        self._fit_width()
        limit = self._limit()
        # The body is as tall as the panel's sizing says (Ignored), but never below what its own rows need:
        # on a short screen (1366x768 at 150 or 200 %) the services kept their height and drew over one
        # another. Now the body scrolls under the fixed footer instead (design review, finding 1).
        lay = self._body.layout()
        lay.activate()
        self._body.setMinimumHeight(lay.totalMinimumSize().height())
        self.setMinimumHeight(0)
        self.setMaximumHeight(limit)
        self.resize(self.WIDTH, min(self._needed_height(), limit))
        if self.isVisible():
            self._place()
            QTimer.singleShot(0, self, self._place)  # again once Qt has applied the new size

    def _place(self, anchor: QPoint | QRect | None = None) -> None:
        """The one rule for what opens from the tray icon (placement.place): centred on the click,
        above it, inside the work area of the click's screen with a 10 px gap. anchor: a new click
        (a QPoint) or the tray icon's rectangle; None keeps the point the panel opened at."""
        if anchor is not None:
            self._click = self._click_from(anchor)
        screen = self._screen()
        avail = screen.availableGeometry()
        limit = avail.height() - 2 * placement.GAP
        if self.height() > limit:  # (adjustSize() would undo the exact size _fit() set)
            self.resize(self.width(), limit)
        click = getattr(self, "_click", None)
        if click is None:  # opened with nothing to point at: the work area's bottom right corner
            click = placement.click_point(None, screen)
        self.move(placement.place(self.size(), click, avail))

    @staticmethod
    def _click_from(anchor: QPoint | QRect | None) -> QPoint | None:
        """The click itself, or the centre of the tray icon's rectangle; None for neither (also a
        rectangle Windows did not give: empty or invalid)."""
        if isinstance(anchor, QPoint):
            return QPoint(anchor)
        if isinstance(anchor, QRect) and anchor.isValid() and not anchor.isEmpty():
            return anchor.center()
        return None

    def toggle(self, anchor: QPoint | QRect | None) -> None:
        """Tray click: open, or close if open. Clicking the tray icon first takes focus away from
        the panel (which hides it), so a click right after that means "close", not "open again"."""
        if self.isVisible():
            self.hide()
        elif time.monotonic() - getattr(self, "_hidden_at", 0.0) > 0.4:
            self.show_at(anchor)

    def show_at(self, anchor: QPoint | QRect | None) -> None:
        """anchor: where the tray icon was clicked (a QPoint), or, opened without a click (the menu's
        "Show", a notification, start-up), the tray icon's rectangle."""
        self._click = self._click_from(anchor)  # first: the panel is sized for the screen it opens on
        self.refresh_times()
        self.refresh_activity_times()
        self._size_list()
        self._place()
        if self.glass and (not self.isVisible() or not self._glass.covers(QRect(self.pos(), self.size()))):
            # the family's drawn glass: the screen under the panel, blurred and tinted (taken before it
            # shows, never with the panel itself in it; again only when it opens on another screen)
            self._glass.take(QRect(self.pos(), self.size()))
        self.show()
        round_corners(self)
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.OtherFocusReason)  # the panel itself, not its first button
        self._held = None
        QTimer.singleShot(0, self, self._settle)  # final size known: keep it on screen

    def _settle(self) -> None:
        self._fit()
        self._place()
        self._held = self.height() if self.isVisible() else None  # kept while the panel is open

    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        if self.state == "syncing":
            self._status_line()
            self._spin_tick()  # draw the current phase immediately, even after a long time hidden

    def hideEvent(self, e) -> None:  # noqa: N802
        self._spin.stop()
        self._glass.forget()  # (nothing of the screen is kept while the panel is hidden)
        self._held = None  # opened again: its natural height
        self.show_home()  # opened again: the panel itself, not the notifications
        super().hideEvent(e)

    # notifications ----------------------------------------------------------------
    def attach_notices(self, log, resolve) -> None:
        """Show the bell for this session's notifications (a NoticeLog) and their page; resolve(key)
        gives a notification button's (label, action, applies now)."""
        from .notices import NoticesPage

        page = NoticesPage(log, self.c, resolve)
        page.hide()
        page.back.connect(self.show_home)
        self.layout().insertWidget(0, page, 1)
        self.notices_page = page
        self._notices = log
        log.on_change(lambda: self.bell.set_count(log.unseen))
        self.bell.set_count(log.unseen)
        self.bell.show()

    def show_notices(self) -> None:
        """The notifications page in place of the panel's content; the panel keeps its size."""
        if self.notices_page is None:
            return
        self._scroll.hide()
        self._bottom.hide()
        self.notices_page.show()
        self._notices.mark_seen()
        self.notices_page.setFocus(Qt.OtherFocusReason)

    def show_home(self) -> None:
        if self.notices_page is None or not self.notices_page.isVisible():
            return
        self.notices_page.hide()
        self._scroll.show()
        self._bottom.show()
        self.setFocus(Qt.OtherFocusReason)

    def event(self, e) -> bool:  # noqa: N802
        if e.type() == QEvent.WindowDeactivate:
            self._hidden_at = time.monotonic()
            self.hide()
        return super().event(e)

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() == Qt.Key_Escape and self.notices_page is not None and self.notices_page.isVisible():
            self.show_home()  # Escape on the notifications goes back first
        elif e.key() == Qt.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(e)
