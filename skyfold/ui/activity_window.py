"""The Activity window: everything Skyfold did in the last 90 days, by day, with a filter and the
numbers for a period (downloaded, uploaded, deleted, problems).

It reads the activity history from the state database on its own read-only connection (the worker
keeps writing to it), so opening it never waits for a sync."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from ..i18n import t
from ..ui_text import count_text
from .dialogs import _Dialog, _footer_band, _label, _quiet_button

# What each kind of entry counts as in the numbers ("local": kept or changed on this PC only).
CATEGORY = {"download": "down", "upload": "up", "trash": "deleted", "cloud": "deleted", "error": "problems"}
AREAS = ("photos", "drive", "notes", "bookmarks")


@dataclass(slots=True)
class Entry:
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

    def local_time(self) -> datetime:
        try:
            return datetime.fromisoformat(self.ts).astimezone()
        except ValueError:
            return datetime.now().astimezone()


def load(db: Path, since: datetime | None = None) -> list[Entry]:
    """The history, newest first (since a moment, or all that is kept). Nothing if there is none yet."""
    if not Path(db).exists():
        return []
    since_iso = since.astimezone(timezone.utc).isoformat(timespec="seconds") if since else ""
    con = sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True, timeout=2)
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(activity)")}
        area = "area" if "area" in cols else "''"
        pass_ = "pass" if "pass" in cols else "''"
        n = "n" if "n" in cols else "1"
        rows = con.execute(f"SELECT ts, kind, text, target, {area}, {pass_}, {n} FROM activity "
                           "WHERE ts >= ? ORDER BY id DESC", (since_iso,)).fetchall()
    except sqlite3.Error:
        return []
    finally:
        con.close()
    return [Entry(*r[:6], max(1, int(r[6] or 1))) for r in rows]


def totals(entries: list[Entry], since: datetime) -> dict[str, int]:
    """Files downloaded, uploaded and deleted, and problems, from a moment on."""
    out = {"down": 0, "up": 0, "deleted": 0, "problems": 0}
    for e in entries:
        if e.category in out and e.local_time() >= since:
            out[e.category] += e.count
    return out


def period_start(key: str, now: datetime | None = None) -> datetime:
    now = (now or datetime.now()).astimezone()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return {"today": midnight, "week": midnight - timedelta(days=6)}.get(key, now - timedelta(days=90))


def _day_title(d: datetime, now: datetime) -> str:
    from ..i18n import language

    if d.date() == now.date():
        return t("Today")
    if d.date() == (now - timedelta(days=1)).date():
        return t("Yesterday")
    from PySide6.QtCore import QDate, QLocale

    loc = QLocale(QLocale.German, QLocale.Germany) if language() == "de" else QLocale(QLocale.English,
                                                                                    QLocale.UnitedKingdom)
    return loc.toString(QDate(d.year, d.month, d.day), "dddd, d. MMMM" if language() == "de" else "dddd d MMMM")


def _service_name(area: str) -> str:
    return {"photos": t("Photos"), "drive": t("iCloud Drive"), "notes": t("Notes"),
            "bookmarks": t("Bookmarks")}.get(area, "")


class _Number(QFrame):
    """One of the numbers at the top: a big figure and what it counts."""

    def __init__(self, label: str) -> None:
        super().__init__()
        self.setObjectName("Card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(0)
        self.value = QLabel("0")
        self.value.setObjectName("Title")
        self.label = QLabel(label)
        self.label.setObjectName("Muted")
        lay.addWidget(self.value)
        lay.addWidget(self.label)

    def set(self, n: int) -> None:
        self.value.setText(count_text(n))
        self.setAccessibleName(f"{self.label.text()}: {count_text(n)}")


class ActivityDialog(_Dialog):
    """All activity of the last 90 days, grouped by day, the entries of one sync together."""

    GLASS = True

    def __init__(self, palette: dict[str, str], db: Path) -> None:
        super().__init__(t("Activity – {app}", app="Skyfold"))
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.c, self.db = palette, Path(db)
        self.setMinimumSize(620, 560)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(24, 22, 24, 16)
        lay.setSpacing(10)
        outer.addWidget(body, 1)
        head = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(_label(t("Activity"), "Title"))
        col.addWidget(_label(t("What Skyfold did in the last 90 days."), "Muted"))
        head.addLayout(col, 1)
        self.period = QComboBox()
        for key, text in (("today", t("Today")), ("week", t("Last 7 days")), ("all", t("Last 90 days"))):
            self.period.addItem(text, key)
        self.period.setCurrentIndex(1)
        self.period.setAccessibleName(t("Period"))
        head.addWidget(self.period, 0, Qt.AlignTop)
        lay.addLayout(head)
        numbers = QHBoxLayout()
        numbers.setSpacing(8)
        self.numbers = {"down": _Number(t("Downloaded")), "up": _Number(t("Uploaded")),
                        "deleted": _Number(t("Deleted")), "problems": _Number(t("Problems"))}
        for w in self.numbers.values():
            numbers.addWidget(w, 1)
        lay.addLayout(numbers)
        filters = QHBoxLayout()
        filters.setSpacing(8)
        self.area = QComboBox()
        self.area.addItem(t("Everything"), "")
        for key in AREAS:
            self.area.addItem(_service_name(key), key)
        self.area.setAccessibleName(t("Service"))
        self.kind = QComboBox()
        for key, text in (("", t("All changes")), ("down", t("Downloaded")), ("up", t("Uploaded")),
                          ("deleted", t("Deleted")), ("problems", t("Problems"))):
            self.kind.addItem(text, key)
        self.kind.setAccessibleName(t("Kind of change"))
        filters.addWidget(self.area)
        filters.addWidget(self.kind)
        filters.addStretch(1)
        lay.addLayout(filters)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(3)
        self.tree.setRootIsDecorated(False)
        self.tree.setIconSize(QSize(18, 18))
        self.tree.setUniformRowHeights(True)
        self.tree.itemActivated.connect(self._open)
        lay.addWidget(self.tree, 1)
        self.empty = _label(t("Nothing here for this period."), "Muted")
        self.empty.hide()
        lay.addWidget(self.empty)
        fl = _footer_band(outer)
        fl.addStretch(1)
        close = _quiet_button(t("Close"))
        close.clicked.connect(self.close)
        fl.addWidget(close)
        for box in (self.period, self.area, self.kind):
            box.currentIndexChanged.connect(self.reload)
        self.reload()

    def reload(self) -> None:
        since = period_start(self.period.currentData())
        entries = load(self.db, period_start("all"))
        for key, n in totals(entries, since).items():
            self.numbers[key].set(n)
        area, kind = self.area.currentData(), self.kind.currentData()
        shown = [e for e in entries if e.local_time() >= since and (not area or e.area == area)
                 and (not kind or e.category == kind)]
        self._fill(shown)

    def _fill(self, entries: list[Entry]) -> None:
        from .flyout import ACTIVITY_GLYPH, file_glyph, split_activity
        from .icons import glyph
        from .theme import service_color

        self.tree.clear()
        now = datetime.now().astimezone()
        day_item: QTreeWidgetItem | None = None
        day = None
        prev_pass = None
        for e in entries:
            when = e.local_time()
            if when.date() != day:
                day = when.date()
                day_item = QTreeWidgetItem([_day_title(when, now), "", ""])
                f = day_item.font(0)
                f.setBold(True)
                day_item.setFont(0, f)
                day_item.setFlags(Qt.ItemIsEnabled)
                self.tree.addTopLevelItem(day_item)
                day_item.setFirstColumnSpanned(True)  # (the day's name over the row: the time column stays narrow)
                prev_pass = None
            title, detail = split_activity(e.text, e.kind)
            start = not e.pass_id or e.pass_id != prev_pass
            prev_pass = e.pass_id
            item = QTreeWidgetItem([when.strftime("%H:%M") if start else "",
                                    title,
                                    detail or _service_name(e.area)])
            key = {"drive": "folder", "notes": "note", "bookmarks": "bookmark", "photos": "photo"}.get(e.area)
            colour = (self.c.get("err_text") if e.kind == "error" else None) or (
                service_color(self.c, key) if key else None) or self.c.get("muted", "#888888")
            name = "error" if e.kind == "error" else (ACTIVITY_GLYPH.get(e.kind) or file_glyph(title, e.kind))
            item.setIcon(1, glyph(name, colour, 18))
            item.setData(0, Qt.UserRole, e.target)
            item.setToolTip(1, e.text)
            day_item.addChild(item)
        self.tree.expandAll()
        for col in (0, 1):
            self.tree.resizeColumnToContents(col)
        self.tree.setVisible(bool(entries))
        self.empty.setVisible(not entries)

    def _open(self, item: QTreeWidgetItem, _col: int) -> None:
        target = item.data(0, Qt.UserRole)
        if target:
            from .flyout import reveal

            reveal(target)
