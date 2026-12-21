"""The Activity window: what Skyfold did in the last 90 days, by day, with the totals for a period.

A library window like Photos and Notes (its own title row on the window's material, one content
pane). The history is read from the state database on a read-only connection in the background:
the totals are counted by the database, and the list comes in pages, so opening it or changing a
filter never holds up the tray, however long the history is."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PySide6.QtCore import QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QStackedWidget, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget)

from . import tokens as D
from ..i18n import t
from ..ui_text import count_text
from .dialogs import Combo, ask, run_async
from .library_frame import LibraryDialog, count_font
from .menus import Menu
from .panel_parts import SoftCard
from .theme import contrast_colors, paint_selection_marker, selection_tint, service_color
from . import tokens

AREAS = ("photos", "drive", "notes", "bookmarks")
PAGE = 500  # entries read at a time; older ones follow when the list is scrolled near its end
# what each kind of entry counts as ("local": kept or changed on this PC only; "move": renamed/moved)
CATEGORY = {"download": "down", "upload": "up", "trash": "deleted", "cloud": "deleted", "error": "problems"}
_KINDS_OF = {cat: tuple(k for k, c in CATEGORY.items() if c == cat) for cat in set(CATEGORY.values())}


@dataclass(slots=True)
class Entry:
    id: int
    ts: str
    kind: str
    text: str
    target: str
    area: str
    pass_id: str
    count: int

    @property
    def category(self) -> str:
        return CATEGORY.get(self.kind, "other")

    def local_time(self) -> datetime | None:
        try:
            return datetime.fromisoformat(self.ts).astimezone()
        except ValueError:
            return None  # (a damaged time is shown without one, never as "today")


def _connect(db: Path) -> sqlite3.Connection:
    """A read-only connection (the worker keeps writing on its own)."""
    return sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True, timeout=2)


def _utc(when: datetime) -> str:
    return when.astimezone(timezone.utc).isoformat(timespec="seconds")


def _where(since: datetime, area: str = "", category: str = "") -> tuple[str, list]:
    sql, args = "ts >= ?", [_utc(since)]
    if area:
        sql += " AND area = ?"
        args.append(area)
    if category in _KINDS_OF:
        sql += f" AND kind IN ({','.join('?' * len(_KINDS_OF[category]))})"
        args += list(_KINDS_OF[category])
    elif category == "other":
        sql += f" AND kind NOT IN ({','.join('?' * len(CATEGORY))})"
        args += list(CATEGORY)
    return sql, args


def _columns(con: sqlite3.Connection) -> dict[str, str]:
    cols = {r[1] for r in con.execute("PRAGMA table_info(activity)")}
    if "ts" not in cols:
        raise sqlite3.OperationalError("no activity table")
    return {name: (name if name in cols else default)
            for name, default in (("target", "''"), ("area", "''"), ("pass", "''"), ("n", "1"), ("said", "''"))}


def load(db: Path, since: datetime | None = None, area: str = "", category: str = "",
         before_id: int | None = None, limit: int = PAGE) -> list[Entry]:
    """A page of the history, newest first. Raises sqlite3.Error / OSError when it can't be read."""
    if not Path(db).exists():
        return []
    con = _connect(db)
    try:
        c = _columns(con)
        where, args = _where(since or datetime.fromtimestamp(0, timezone.utc), area, category)
        if before_id is not None:
            where += " AND id < ?"
            args.append(int(before_id))
        rows = con.execute(f"SELECT id, ts, kind, text, {c['target']}, {c['area']}, {c['pass']}, {c['n']}, {c['said']} "
                           f"FROM activity WHERE {where} ORDER BY id DESC LIMIT ?", (*args, int(limit))).fetchall()
    finally:
        con.close()
    out = []
    for r in rows:
        try:
            n = max(1, int(r[7] or 1))
        except (TypeError, ValueError):
            n = 1
        from ..i18n import from_record

        out.append(Entry(int(r[0]), str(r[1]), str(r[2]), from_record(str(r[8] or ""), str(r[3])), str(r[4] or ""),
                         str(r[5] or ""), str(r[6] or ""), n))
    return out


def totals(db: Path, since: datetime, area: str = "") -> dict[str, int]:
    """Files downloaded, uploaded and deleted, and problems, from a moment on (counted by the database)."""
    out = {"down": 0, "up": 0, "deleted": 0, "problems": 0}
    if not Path(db).exists():
        return out
    con = _connect(db)
    try:
        c = _columns(con)
        where, args = _where(since, area)
        for kind, n in con.execute(f"SELECT kind, SUM({c['n']}) FROM activity WHERE {where} GROUP BY kind", args):
            cat = CATEGORY.get(kind)
            if cat:
                out[cat] += int(n or 0)
    finally:
        con.close()
    return out


def period_start(key: str, now: datetime | None = None) -> datetime:
    """Today and the last 7 days start at a local midnight (each resolved on its own, so a change of
    the clocks in between is right); the last 90 days is a rolling 90 × 24 hours."""
    now = (now or datetime.now()).astimezone()
    if key in ("today", "week"):
        day = now.date() - timedelta(days=0 if key == "today" else 6)
        return datetime(day.year, day.month, day.day).astimezone()
    return now - timedelta(days=90)


def service_name(area: str) -> str:
    return {"photos": t("Photos"), "drive": t("iCloud Drive"), "notes": t("Notes"),
            "bookmarks": t("Bookmarks")}.get(area, "")


def day_title(d: datetime, now: datetime) -> str:
    from PySide6.QtCore import QDate, QLocale

    from ..i18n import language

    if d.date() == now.date():
        return t("Today")
    if d.date() == (now - timedelta(days=1)).date():
        return t("Yesterday")
    german = language() == "de"
    loc = QLocale(QLocale.German, QLocale.Germany) if german else QLocale(QLocale.English, QLocale.UnitedKingdom)
    fmt = ("dddd, d. MMMM" if german else "dddd d MMMM") + ("" if d.year == now.year else " yyyy")
    return loc.toString(QDate(d.year, d.month, d.day), fmt)


def pass_key(pass_id: str, area: str, ts: str) -> str:
    """Which entries go together: one sync pass; an entry from before 1.5 (no pass recorded) goes with
    the others of its service written in the same minute (what one pass did then)."""
    return pass_id or f"~{area}|{ts[:16]}"


def arrange(entries: list[Entry], now: datetime | None = None) -> list[tuple[str, object]]:
    """The list's lines: ("day", title) headings, then ("entry", (entry, starts_pass, first_of_day,
    ends_pass)).
    Each day holds its sync passes together, newest pass first, even when another pass ran in between."""
    now = (now or datetime.now()).astimezone()
    lines: list[tuple[str, object]] = []
    by_day: dict = {}
    order: list = []
    for e in entries:
        when = e.local_time()
        key = when.date() if when else None
        if key not in by_day:
            by_day[key] = {}
            order.append((key, when))
        by_day[key].setdefault(pass_key(e.pass_id, e.area, e.ts), []).append(e)
    for key, when in order:
        lines.append(("day", day_title(when, now) if when else t("Unknown date")))
        for i, group in enumerate(by_day[key].values()):
            for j, e in enumerate(group):
                lines.append(("entry", (e, j == 0, i == 0, j == len(group) - 1)))
    return lines


ROLE = Qt.UserRole + 1


def group_card(rect: QRectF, starts: bool, ends: bool, radius: float):
    """One row's part of its sync pass's card: rounded corners only at the pass's first and last
    entry, straight where the card goes on into the next row."""
    from PySide6.QtGui import QPainterPath

    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    half = rect.height() / 2
    if not starts:
        square = QPainterPath()
        square.addRect(QRectF(rect.left(), rect.top(), rect.width(), half))
        path = path.united(square)
    if not ends:
        square = QPainterPath()
        square.addRect(QRectF(rect.left(), rect.top() + half, rect.width(), rect.height() - half))
        path = path.united(square)
    return path
_LIVE: list = []  # reads under way (kept here, not by the window: a window is never freed by a pool thread)


def _read(fn, window: "ActivityDialog", on_done: str, gen: int, more: bool) -> None:
    """Run fn in the background; the answer reaches the window only if it is still open. The task holds
    the window by a weak reference: a closed window is freed on the UI thread, never by the pool."""
    import weakref

    ref = weakref.ref(window)
    task = None

    def done(res) -> None:
        _LIVE.remove(task) if task in _LIVE else None
        w = ref()
        if w is not None:
            getattr(w, on_done)(gen, res, more)

    def failed(err) -> None:
        _LIVE.remove(task) if task in _LIVE else None
        w = ref()
        if w is not None:
            w._failed(gen, err)

    task = run_async(fn, done, failed)
    _LIVE.append(task)


class _Rows(QStyledItemDelegate):
    """One painter for every line: a day's heading, or an entry with its bare glyph, the file name over
    what happened, and the time at the right (on a pass's newest entry; a rule above each next pass)."""

    def __init__(self, owner: "ActivityDialog") -> None:
        super().__init__(owner)
        self.owner = owner
        self._glyphs: dict = {}

    def glyph(self, name: str, colour: str):
        from .icons import glyph

        key = (name, colour)
        if key not in self._glyphs:
            self._glyphs[key] = glyph(name, colour, D.METRIC['icon'])
        return self._glyphs[key]

    def clear(self) -> None:
        self._glyphs.clear()

    GAP = tokens.SPACE["s"]  # between one sync pass's card and the next (space.s)

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        kind, data = index.data(ROLE) or ("entry", None)
        if kind == "day":
            return QSize(option.rect.width(), D.METRIC['field'])
        _e, starts, first, _ends = data
        return QSize(option.rect.width(), 46 + (self.GAP if starts and not first else 0))

    def paint(self, p: QPainter, option, index) -> None:
        from .flyout import ACTIVITY_GLYPH, file_glyph, split_activity

        c = self.owner.c
        kind, data = index.data(ROLE) or ("entry", None)
        r = option.rect
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        hc = self.owner._contrast
        if hc:
            p.fillRect(r, hc["window"])
        if kind == "day":
            f = QFont(option.font)
            f.setPixelSize(D.PX['caption'])
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            p.setPen(hc["text"] if hc else QColor(c["muted"]))
            p.drawText(r.adjusted(16, 10, -16, 0), Qt.AlignLeft | Qt.AlignVCenter, str(data))
            p.restore()
            return
        e, starts, first, ends = data
        if starts and not first:
            r = r.adjusted(0, self.GAP, 0, 0)  # (the gap above the next sync pass's card)
        # each sync pass is a card of its own: rounded at its first and last entry
        card = group_card(QRectF(r.adjusted(10, 0, -10, 0)), starts, ends, tokens.RADIUS["card"])
        layer = QColor(c["text"])
        layer.setAlphaF(0.055)
        p.setPen(Qt.NoPen)
        if not hc:
            p.fillPath(card, layer)
        selected = option.state & QStyle.State_Selected
        hot = option.state & QStyle.State_MouseOver
        pad, inset = D.METRIC["glyph"], D.METRIC["marker"]
        row = QRectF(r.adjusted(pad, inset, -pad, -inset))
        text = hc["high_text" if selected or hot else "text"] if hc else QColor(c["text"])
        secondary = text if hc or selected else QColor(c["muted"])
        if hot:
            fill = QColor(c["text"])
            fill.setAlphaF(0.04)
            p.setBrush(hc["high"] if hc else fill)
            p.drawRoundedRect(row, D.RADIUS["control"], D.RADIUS["control"])
        if selected:
            p.setBrush(hc["high"] if hc else selection_tint(c))
            p.drawRoundedRect(row, D.RADIUS["control"], D.RADIUS["control"])
            paint_selection_marker(p, row, text if hc else QColor(c["accent_fg"]))
        if option.state & QStyle.State_HasFocus and self.owner.list.hasFocus():
            p.setPen(QPen(text if hc else QColor(c["focus_ring"]), D.STROKE["focus"]))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(row, D.RADIUS["control"], D.RADIUS["control"])
        title, detail = split_activity(e.text, e.kind)
        key = {"drive": "folder", "notes": "note", "bookmarks": "bookmark", "photos": "photo"}.get(e.area)
        colour = c.get("err_text", c["text"]) if e.kind == "error" else (
            (service_color(c, key) if key else None) or c["muted"])
        name = "error" if e.kind == "error" else (ACTIVITY_GLYPH.get(e.kind) or file_glyph(title, e.kind))
        size = D.METRIC["icon"]
        icon = self.glyph(name, text.name() if hc else colour)
        icon.paint(p, QRect(r.left() + size, r.top() + (r.height() - size) // 2, size, size))
        mono = count_font(option.font)
        time_w = QFontMetrics(mono).horizontalAdvance("00:00") + 8
        when = e.local_time()
        if starts and when:  # (the time once per pass, on its newest entry)
            p.setFont(mono)
            p.setPen(secondary)
            p.drawText(QRect(r.right() - 16 - time_w, r.top(), time_w, r.height()),
                       Qt.AlignRight | Qt.AlignVCenter, when.strftime("%H:%M"))
        left = r.left() + 52
        width = r.right() - 16 - time_w - 12 - left
        f = QFont(option.font)
        f.setPixelSize(D.PX['body'])
        p.setFont(f)
        p.setPen(text)
        sub = detail or service_name(e.area)
        # two lines: the name over what happened; one line: in the middle of the row's height
        line = QRect(left, r.top() + 5, width, 20) if sub else QRect(left, r.top(), width, r.height())
        p.drawText(line, Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(f).elidedText(title.replace("\n", " "), Qt.ElideMiddle, width))
        if sub:
            f.setPixelSize(D.PX['caption'])
            p.setFont(f)
            p.setPen(secondary)
            p.drawText(QRect(left, r.top() + 24, width, 17), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(f).elidedText(sub, Qt.ElideMiddle, width))
        p.restore()


class _Number(SoftCard):
    """One of the totals: a figure over what it counts."""

    def __init__(self, label: str) -> None:
        super().__init__(8)
        self.setObjectName("LibraryPane")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(D.SPACE['m'], D.METRIC['gutter'], D.SPACE['m'], D.METRIC['gutter'])
        lay.setSpacing(0)
        self.value = QLabel("–")
        f = self.value.font()
        f.setPixelSize(D.PX['title'])
        f.setWeight(QFont.DemiBold)
        self.value.setFont(f)
        self.label = QLabel(label)
        self.label.setObjectName("Muted")
        lay.addWidget(self.value)
        lay.addWidget(self.label)

    def set(self, n: int | None) -> None:
        shown = "–" if n is None else count_text(n)
        self.value.setText(shown)
        self.setAccessibleName(f"{self.label.text()}: {shown}")


class ActivityDialog(LibraryDialog):
    """All activity of the last 90 days: the totals for a period and service, and the entries by day."""

    clearHistory = Signal(int)  # Clear history… was confirmed: everything up to this entry id

    def __init__(self, palette: dict[str, str], db: Path) -> None:
        super().__init__(t("Activity") + " – Skyfold")
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.c, self.db = palette, Path(db)
        self._gen = 0  # each read's number: only the newest one's answer is shown
        self._closed = False
        self._entries: list[Entry] = []
        self._more = False
        self.set_floor(D.METRIC['tall_dialog'], D.METRIC['short_dialog'])
        frame = QVBoxLayout(self)
        frame.setContentsMargins(0, 0, 0, 0)
        frame.setSpacing(0)
        body = QVBoxLayout()
        body.setContentsMargins(D.SPACE['xl'], D.SPACE['m'], D.SPACE['xl'], D.METRIC['icon'])
        body.setSpacing(D.SPACE['m'])

        scope = self.filters = QGridLayout()
        scope.setSpacing(D.SPACE['s'])
        self.period = Combo()
        for key, text in (("today", t("Today")), ("week", t("Last 7 days")), ("all", t("Last 90 days"))):
            self.period.addItem(text, key)
        self.period.setCurrentIndex(1)
        self.period.setAccessibleName(t("Period"))
        self.area = Combo()
        self.area.addItem(t("All services"), "")
        for key in AREAS:
            self.area.addItem(service_name(key), key)
        self.area.setAccessibleName(t("Service"))
        self.kind = Combo()
        for key, text in (("", t("All changes")), ("down", t("Downloaded")), ("up", t("Uploaded")),
                          ("deleted", t("Deleted")), ("problems", t("Problems")), ("other", t("Other changes"))):
            self.kind.addItem(text, key)
        self.kind.setAccessibleName(t("Kind of change"))
        scope.addWidget(self.period, 0, 0)
        scope.addWidget(self.area, 0, 1)
        scope.addWidget(self.kind, 1, 0, 1, 2)
        self._wrapped = True
        scope.setColumnStretch(3, 1)
        # Clearing applies to the entire history, never just the filtered list.
        self.more = QToolButton()
        self.more.setFixedSize(D.METRIC["field"], D.METRIC["field"])
        self.more.setAccessibleName(t("More"))
        self.more.setToolTip(t("More"))
        self.more.setCursor(Qt.PointingHandCursor)
        self.more.setPopupMode(QToolButton.InstantPopup)
        self.more.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        self.history_menu = Menu(palette, self.more)
        self.history_menu.add("trash", t("Clear all history…"), self._ask_clear, tone="danger")
        self.more.setMenu(self.history_menu)
        scope.addWidget(self.more, 0, 4)
        body.addLayout(scope)

        numbers = QHBoxLayout()
        numbers.setSpacing(D.SPACE['s'])
        self.numbers = {"down": _Number(t("Downloaded")), "up": _Number(t("Uploaded")),
                        "deleted": _Number(t("Deleted")), "problems": _Number(t("Problems"))}
        for w in self.numbers.values():
            numbers.addWidget(w, 1)
        body.addLayout(numbers)

        self.pane = SoftCard(D.RADIUS["card"])
        self.pane.setObjectName("LibraryPane")
        pl = QVBoxLayout(self.pane)
        pl.setContentsMargins(D.METRIC['hairline'], D.METRIC['hairline'], D.METRIC['hairline'], D.METRIC['hairline'])
        self.stack = QStackedWidget()
        self.list = QListWidget()
        self.list.setAccessibleName(t("Activity"))
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # (lines elide; they never scroll sideways)
        self.rows = _Rows(self)
        self.list.setItemDelegate(self.rows)
        self.list.itemActivated.connect(self._open)
        self.list.verticalScrollBar().valueChanged.connect(self._near_end)
        self.state = QLabel()
        self.state.setAlignment(Qt.AlignCenter)
        self.state.setObjectName("Muted")
        self.state.setWordWrap(True)
        self.retry = QPushButton(t("Try again"))
        self.retry.clicked.connect(self.reload)
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.addStretch(1)
        hl.addWidget(self.state)
        hl.addWidget(self.retry, 0, Qt.AlignHCenter)
        hl.addStretch(1)
        self.stack.addWidget(self.list)
        self.stack.addWidget(holder)
        pl.addWidget(self.stack)
        body.addWidget(self.pane, 1)
        frame.addLayout(body, 1)
        frame.insertWidget(0, self.make_title_bar(t("Activity")))  # (last: Tab reaches its buttons last)
        self.resize(*D.WINDOW["activity"])
        self.apply_palette(palette)
        for box in (self.period, self.area, self.kind):
            box.currentIndexChanged.connect(self.reload)
        self.reload()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if not hasattr(self, "more"):
            return
        # Keep all three translated filter labels readable on small displays.
        needed = sum(box.sizeHint().width() for box in (self.period, self.area, self.kind))
        wrap = self.width() < needed + self.more.width() + 3 * self.filters.spacing() + 2 * D.SPACE["xl"]
        if wrap != self._wrapped:
            self._wrapped = wrap
            self.filters.removeWidget(self.kind)
            if wrap:
                self.filters.addWidget(self.kind, 1, 0, 1, 2)
            else:
                self.filters.addWidget(self.kind, 0, 2)

    # palette -------------------------------------------------------------------------------------
    def apply_palette(self, palette: dict[str, str]) -> None:
        self.c = palette
        self._contrast = contrast_colors()
        self.rows.clear()  # (glyphs in the new colours)
        self.more.setIcon(self.rows.glyph("more", palette["muted"]))
        self.more.setIconSize(QSize(D.METRIC["icon"], D.METRIC["icon"]))
        self.history_menu.apply_palette(palette)
        c = palette
        self.setStyleSheet(
            self.frame_style() + "QListWidget { background:transparent; outline:none; }"
            "QListWidget::item, QListWidget::item:selected, QListWidget::item:hover { background:transparent; }"
        )
        bar = self.title_bar
        if bar is not None and hasattr(bar, "apply_palette"):
            bar.apply_palette(palette)
        self.list.viewport().update()

    # reading -------------------------------------------------------------------------------------
    def _show_state(self, text: str, retry: bool = False) -> None:
        """retry: a failure, in the error colour with Try again; else a quiet empty or loading line
        (both looked the same; design review, finding 36)."""
        self.state.setText(text)
        name = "ErrorText" if retry else "Muted"
        if self.state.objectName() != name:
            self.state.setObjectName(name)
            self.state.style().unpolish(self.state)
            self.state.style().polish(self.state)
        self.retry.setVisible(retry)
        self.stack.setCurrentIndex(1)

    def _scope(self) -> tuple:
        return period_start(self.period.currentData()), self.area.currentData(), self.kind.currentData()

    def reload(self) -> None:
        """Read the totals and the first page again for the chosen period, service and kind."""
        self._gen += 1
        gen, db = self._gen, self.db
        since, area, kind = self._scope()
        if not self._entries:
            self._show_state(t("Loading activity…"))
        for w in self.numbers.values():
            w.set(None)
        _read(lambda: (totals(db, since, area), load(db, since, area, kind)), self, "_loaded", gen, False)

    def _more_page(self) -> None:
        if not self._more or not self._entries:
            return
        self._more = False
        gen, db, last = self._gen, self.db, self._entries[-1].id
        since, area, kind = self._scope()
        _read(lambda: (None, load(db, since, area, kind, before_id=last)), self, "_loaded", gen, True)

    def _near_end(self, value: int) -> None:
        if value >= self.list.verticalScrollBar().maximum() - 200:
            self._more_page()

    def _loaded(self, gen: int, result, more: bool) -> None:
        if gen != self._gen or self._closed:
            return
        counts, page = result
        if counts is not None:
            for key, n in counts.items():
                self.numbers[key].set(n)
        self._entries = (self._entries + page) if more else page
        self._more = len(page) >= PAGE
        self._fill(keep=more)

    def _failed(self, gen: int, err: str) -> None:
        if gen != self._gen or self._closed:
            return
        self._entries = []
        self._show_state(t("Couldn't read the activity: {error}", error=err), retry=True)

    def _fill(self, keep: bool = False) -> None:
        at = self.list.verticalScrollBar().value() if keep else 0
        self.list.clear()
        if not self._entries:
            filtered = self.area.currentData() or self.kind.currentData()
            self._show_state(t("No changes match these filters.") if filtered else t("Nothing here for this period."))
            return
        for kind, data in arrange(self._entries):
            item = QListWidgetItem()
            item.setData(ROLE, (kind, data))
            if kind == "day":
                item.setFlags(Qt.NoItemFlags)
                item.setData(Qt.AccessibleTextRole, str(data))
            else:
                e = data[0]
                when = e.local_time()
                item.setData(Qt.AccessibleTextRole, ", ".join(x for x in (
                    e.text, service_name(e.area), when.strftime("%H:%M") if when else "") if x))
                item.setToolTip(e.text + (f"\n{e.target}" if e.target else ""))
            self.list.addItem(item)
        self.stack.setCurrentIndex(0)
        self.list.verticalScrollBar().setValue(at)

    def done(self, r: int) -> None:
        self._closed = True  # (a read still under way is dropped when it comes)
        super().done(r)

    # actions -------------------------------------------------------------------------------------
    def _open(self, item: QListWidgetItem) -> None:
        kind, data = item.data(ROLE) or ("", None)
        if kind != "entry":
            return
        e = data[0]
        if e.target:
            from .flyout import reveal

            reveal(e.target)

    def _ask_clear(self) -> None:
        if ask(self, t("Clear history"), t("Delete the whole activity history on this PC, with its totals? It "
                                            "covers all services and dates, also entries the filter hides. "
                                            "Your files are not touched."),
               heading=t("Clear history"), yes=t("Clear history"), no=t("Cancel"), danger=True) != QMessageBox.Yes:
            return
        try:
            newest = load(self.db, None, limit=1)
        except (sqlite3.Error, OSError):
            return
        if newest:
            self.clearHistory.emit(newest[0].id)  # (entries that come after this one stay)
