"""Local Bookmarks library and review window. No browser profiles or network access here.

The browser bridge supplies scoped snapshots. Save queues one edit. Deletes and batches require review.
Missing bookmarks never imply deletion. Compare uses literal addresses, including fragments.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from itertools import chain
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRect, QSize, QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog, QHBoxLayout, QHeaderView,
                               QLineEdit, QListWidget, QListWidgetItem, QPushButton, QSizePolicy, QSpacerItem,
                               QScrollArea, QSplitter, QStackedWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
                               QTableView, QVBoxLayout, QWidget)
from shiboken6 import isValid

from .. import store
from ..bookmark_store import MAX_PENDING, Stale, text, url_key, web
from ..i18n import shortcut, t
from . import theme, tokens as D
from .bookmark_art import browser_icon
from .dialogs import Combo, _label, _palette_of, run_async
from .icons import glyph
from .library_frame import LibraryDialog, SearchField
from .menus import Menu
from .panel_parts import SoftCard
from .safe_text import plain_tip
from .settings_parts import ElidedLabel


def _domain(url):
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def _date(seconds):
    if seconds:
        try:
            return datetime.fromtimestamp(seconds).strftime("%Y-%m-%d  %H:%M")
        except (ValueError, OverflowError, OSError):
            pass
    return "—"


def _name(profile):
    return " · ".join(dict.fromkeys(filter(None, [profile["browser"], profile["label"],
                                                   profile.get("_number")])))


def _profiles(data):
    # Two profiles of the same browser may have the same user label. Distinguish
    # them in the review as well as in both selectors without exposing their IDs.
    labels = Counter(_name(p) for p in data["profiles"])
    sequence = Counter()
    profiles = {}
    for profile in data["profiles"]:
        label = _name(profile)
        if labels[label] > 1:
            sequence[label] += 1
            profile = dict(profile, _number=str(sequence[label]))
        profiles[profile["id"]] = profile
    return profiles


def _folder(profile, item):
    return profile["folders"].get(item["folder"]) or profile["scope"]


def _contents(data):
    # A browser checks in about once a minute. Its timestamp alone must
    # not reset the table, selection or keyboard focus.
    return dict(data, profiles=[dict(p, updated=None) for p in data["profiles"]])


def _relative(profile, item):
    if item["folder"] == profile["root"]:
        return ""
    root = profile["folders"][profile["root"]]
    return _folder(profile, item).removeprefix(root + " / ")


def _place(profile):
    return f"{_name(profile)}  /  {profile['scope']}"


def _extension_hint():
    # The Microsoft Store edition can't register the extension's link (app.Controller._browser_link).
    if store.packaged():
        return t("Comparing browser folders needs the portable Skyfold from GitHub. "
                 "The Microsoft Store edition can't connect to the browser extension.")
    return t("Choose a folder in the Skyfold browser extension to connect another profile.")


def _kind(key):
    return {"add": t("Add"), "update": t("Edit"), "delete": t("Delete")}.get(key, key)


def _status(key):
    return {"queued": t("Waiting for browser"), "sent": t("Sent"), "done": t("Confirmed"),
            "unknown": t("Check in browser"), "stale": t("Changed since review"),
            "cancelled": t("Cancelled"), "undone": t("Undone")}.get(key, key)


@dataclass
class _Row:
    cells: tuple[str, str, str]
    profile: str
    item: dict
    change: dict | None = None
    duplicate: bool = False
    waiting: str = ""
    problem: str = ""


def _row_key(row):
    """What a row is about, stable across a refresh: a history entry, or a bookmark in one profile."""
    if row is None:
        return None
    item = row.item if isinstance(row.item, dict) else {}
    if item.get("id") and row.profile != "safari":
        return row.profile, item["id"], item.get("stamp")
    return (row.profile, item.get("token"), item.get("id"), item.get("url"), row.cells[0])


def _compare(left, right, matches_out=None):
    """One row per bookmark that needs attention. Duplicates are never auto-paired.

    Never combine two unrelated folders by guessing based on a path or label.
    An incoming copy is proposed at the selected profile's root.
    """
    indices = []
    for profile in (left, right):
        group = defaultdict(list)
        for item in profile["items"]:
            group[url_key(item["url"])].append(item)
        indices.append(group)
    for source, target, own, other in ((left, right, *indices), (right, left, *reversed(indices))):
        for item in source["items"]:
            url = item["url"]
            canonical = url_key(url)
            matches = other.get(canonical, [])
            many = len(own[canonical]) > 1 or len(matches) > 1
            if many:
                reason = t("Multiple copies") + "\n" + _name(source)
            elif not matches:
                reason = t("Only in {name}", name=_name(source))
            else:
                if (item["title"] == matches[0]["title"]
                        and _relative(source, item) == _relative(target, matches[0])):
                    if matches_out is not None and source is left:
                        matches_out.append(_Row((item["title"] + "\n" + item["url"],
                                                 _folder(left, item), _folder(right, matches[0])),
                                                source["id"], item))
                    continue
                reason = t("Different titles") if item["title"] != matches[0]["title"] else t("Different folders")
            if matches and not many and source is right:
                continue
            proposal = None
            if not many and not matches and target["id"] != "safari":
                proposal = {"profile": target["id"], "kind": "add", "before": None, "after": {
                    "title": item["title"], "url": url, "folder": target["root"]}}
            action = (t("Add to {name}", name=_name(target)) if proposal else
                      t("Safari is read-only") if not matches and not many else t("Inspect"))
            yield _Row((item["title"] + "\n" + url, reason, action), source["id"], item, proposal, many)


class _Rows(QAbstractTableModel):
    """Virtual table with keyboard and accessibility support via native item roles."""

    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []
        self.headers = ()
        self.mode = ""
        self.picks = set()

    def populate(self, rows, headers, mode):
        self.beginResetModel()
        self.rows, self.headers, self.mode = rows, headers, mode
        self.picks.clear()
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802
        if role == Qt.DisplayRole and orientation == Qt.Horizontal and 0 <= section < len(self.headers):
            return self.headers[section]
        return None

    def selectable(self, i):
        return (0 <= i < len(self.rows) and not self.rows[i].waiting and
                (self.mode == "library" or (self.mode == "compare" and self.rows[i].change is not None)))

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid() and not index.column() and self.selectable(index.row()):
            flags |= Qt.ItemIsUserCheckable
        return flags

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        i, j = index.row(), index.column()
        cell = self.rows[i].cells[j]
        if not j and role in (Qt.ToolTipRole, Qt.AccessibleTextRole):
            notice = self.rows[i].waiting or self.rows[i].problem
            if notice:
                cell += "\n" + notice
        if role in (Qt.DisplayRole, Qt.AccessibleTextRole):
            return cell
        if role == Qt.ToolTipRole:
            return plain_tip(cell)
        if role == Qt.CheckStateRole and not j and self.selectable(i):
            return Qt.Checked if i in self.picks else Qt.Unchecked
        return None

    def setData(self, index, value, role=Qt.EditRole):  # noqa: N802
        if not index.isValid() or index.column() or role != Qt.CheckStateRole or not self.selectable(index.row()):
            return False
        if value in (Qt.Checked, Qt.Checked.value):
            self.picks.add(index.row())
        else:
            self.picks.discard(index.row())
        self.dataChanged.emit(index, index, [Qt.CheckStateRole])
        return True

    def toggle_all(self):
        eligible = {i for i in range(len(self.rows)) if self.selectable(i)}
        self.picks = set() if self.picks else eligible
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 0), [Qt.CheckStateRole])


def _breakable(title):
    """A title without spaces (often an address) gets cut, instead of pushing a wrapped page wider."""
    return " ".join(w if len(w) <= 40 else w[:39] + "…" for w in title.split())


def _button(label, slot, role=""):
    button = QPushButton(label)
    button.setAutoDefault(False)
    button.setCursor(Qt.PointingHandCursor)
    if role:
        button.setObjectName(role)
    button.clicked.connect(lambda: slot())
    return button


def _combo(name):
    box = Combo()
    box.setAccessibleName(name)
    box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    box.setMinimumWidth(D.METRIC["action"])
    return box


def _fill(combo, pairs, selected=None):
    with QSignalBlocker(combo):
        combo.clear()
        for title, key in pairs:
            combo.addItem(title, key)
        combo.setCurrentIndex(max(0, combo.findData(selected)))
    combo.setToolTip(plain_tip(combo.currentText()))


def _line(*widgets):
    lay = QHBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(D.SPACE["s"])
    for widget in widgets:
        if widget is None:
            lay.addStretch()
        else:
            lay.addWidget(widget, 1 if isinstance(widget, (Combo, ElidedLabel, SearchField)) else 0)
    return lay


def _draw_line(painter, rect, text, color, point_size, bold=False, align=Qt.AlignLeft):
    font = QFont(painter.font())
    font.setFamilies(D.FONT["text"])
    font.setPointSizeF(point_size)
    font.setWeight(QFont.DemiBold if bold else QFont.Normal)
    painter.setFont(font)
    painter.setPen(QColor(color))
    painter.drawText(rect, align | Qt.AlignVCenter | Qt.TextSingleLine,
                     painter.fontMetrics().elidedText(text, Qt.ElideRight, max(0, rect.width())))


class _Status(ElidedLabel):
    def setText(self, text):  # noqa: N802
        super().setText(text)
        self.setVisible(bool(text))


class _Source(Combo):
    """A two-line card on the closed combo. The popup and keyboard stay native."""

    def __init__(self, window, label):
        super().__init__()
        self.setObjectName("BrowserSource")
        self.library = window
        self.setPlaceholderText(t("Choose a profile"))
        self.setAccessibleName(label)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMinimumWidth(D.METRIC["action"])

    def paintEvent(self, event):
        profile = self.library.profiles.get(self.currentData())
        if not profile or self.height() < D.METRIC["header"]:
            return super().paintEvent(event)
        c = self.library.c
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        edge = D.METRIC["hairline"]
        r = self.rect().adjusted(edge, edge, -edge, -edge)
        p.setBrush(QColor(c["hover"] if self.underMouse() else c["surface"]))
        p.setPen(QPen(QColor(c["focus_ring"] if self.focus_shown() else c["border"]),
                      D.METRIC["outline"] if self.focus_shown() else D.METRIC["hairline"]))
        p.drawRoundedRect(r, D.RADIUS["card"], D.RADIUS["card"])
        gap, size = D.SPACE["m"], D.METRIC["xxl"]
        arrow = D.METRIC["glyph"]
        self.library._profile_icon(profile["id"]).paint(p, gap, (self.height()-size)//2, size, size)
        self.library.down_icon.paint(p, self.width()-gap-arrow, (self.height()-arrow)//2, arrow, arrow)
        box = r.adjusted(gap*2+size, 0, -gap*2-arrow, 0)
        box.setTop(self.height()//2 - D.METRIC["icon"])
        box.setHeight(D.METRIC["icon"])
        _draw_line(p, box, _name(profile), c["text"], D.PT["heading"], True)
        box.translate(0, box.height())
        _draw_line(p, box, self.library._scope(profile), c["muted"], D.PT["caption"])
        p.end()


def _row_background(painter, opt):
    """The row without Qt's own grey focus box: the window's style sheet draws Skyfold's focus line."""
    opt.state &= ~QStyle.State_HasFocus
    opt.widget.style().drawControl(QStyle.CE_ItemViewItem, opt, painter, opt.widget)


class _Navigation(QStyledItemDelegate):
    def paint(self, painter, option, index):
        win = self.parent().window()
        pair = index.data(Qt.UserRole)
        if not pair:
            return super().paint(painter, option, index)
        view, key = pair
        count = len(win.profiles[key]["items"]) if key in win.profiles else win.totals.get(view)
        if count is None or option.rect.width() < D.METRIC["long_field"]:
            super().paint(painter, option, index)
            if option.state & QStyle.State_Selected:
                theme.paint_selection_marker(painter, option.rect, QColor(win.c["accent_fg"]))
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text, opt.text = opt.text, ""
        _row_background(painter, opt)
        if opt.state & QStyle.State_Selected:
            theme.paint_selection_marker(painter, opt.rect, QColor(win.c["accent_fg"]))
        painter.save()
        rect = opt.rect.adjusted(D.METRIC["tab"] + D.SPACE["xs"], 0, -D.SPACE["m"], 0)
        _draw_line(painter, rect, str(count), win.c["text" if opt.state & QStyle.State_Selected else "muted"], D.PT["caption"], align=Qt.AlignRight)
        rect.setRight(rect.right() - painter.fontMetrics().horizontalAdvance(str(count)) - D.SPACE["s"])
        _draw_line(painter, rect, text, win.c["text"], D.PT["label"], bool(opt.state & QStyle.State_Selected))
        painter.restore()


class _Title(QStyledItemDelegate):
    """Two-line bookmark label with a real Qt check state and a legible tick in every theme."""

    def __init__(self, table, window):
        super().__init__(table)
        self.window = window

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        title, _, url = index.data(Qt.DisplayRole).rpartition("\n")
        style, c = opt.widget.style(), self.window.c
        rect = opt.rect.adjusted(D.SPACE["s"], 0, -D.SPACE["s"], 0)
        check = opt.features & QStyleOptionViewItem.HasCheckIndicator
        if check:
            hit = style.subElementRect(QStyle.SE_ItemViewItemCheckIndicator, opt, opt.widget)
            opt.features &= ~QStyleOptionViewItem.HasCheckIndicator
        opt.text = ""
        _row_background(painter, opt)
        painter.save()
        painter.setClipRect(opt.rect)
        painter.setRenderHint(QPainter.Antialiasing)
        if opt.state & QStyle.State_Selected:
            theme.paint_selection_marker(painter, opt.rect, QColor(c["accent_fg"]))
        if check:
            on = opt.checkState == Qt.Checked
            fill, ink = self.window.check_colors
            painter.setPen(QPen(QColor(ink if on else c["muted"]), D.METRIC["fine"]))
            painter.setBrush(QColor(fill) if on else Qt.NoBrush)
            r = D.RADIUS["checkbox"]
            painter.drawRoundedRect(hit, r, r)
            if on:
                glyph("check", ink, D.METRIC["glyph"]).paint(painter, hit)
            rect.setLeft(hit.right() + D.SPACE["s"])
        elif index.model().mode == "compare" or index.model().rows[index.row()].waiting:
            rect.setLeft(rect.left() + D.METRIC["glyph"] + D.SPACE["s"])
        if rect.width() >= D.METRIC["pane"]:
            size = D.SIZE["icon_grid"]
            site = _domain(url) if index.model().mode != "history" else ""
            if site:
                # A local initial, never a remote favicon request.
                site = site.removeprefix("www.")
                inks = (c["accent_fg"], c["ok"], c["warn"], c["c_photos"],
                        theme.service_color(c, "bookmark") or c["text"])
                color = c["muted"] if theme.monochrome(c) else inks[sum(map(ord, site)) % len(inks)]
                mark = QRect(rect.x(), rect.center().y() - size // 2, size, size)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(color))
                painter.drawEllipse(mark)
                _draw_line(painter, mark, site[:1].upper(), c["bg"], D.PT["caption"], True, Qt.AlignHCenter)
            else:
                self.window.bookmark_icon.paint(painter, rect.x(), rect.center().y() - size // 2, size, size)
            rect.setLeft(rect.x() + size + D.SPACE["s"])
        heading = QFont(opt.font)
        heading.setFamilies(D.FONT["text"])
        heading.setPointSizeF(D.PT["label"])
        heading.setWeight(QFont.DemiBold)
        sub = QFont(opt.font)
        sub.setFamilies(D.FONT["text"])
        sub.setPointSizeF(D.PT["caption"])
        top, bottom = D.METRIC["icon"], D.METRIC["lead"]
        rect.setTop(rect.y() + (rect.height() - top - bottom) // 2)
        row = index.model().rows[index.row()]
        state = row.waiting or row.problem
        hint = "err" if row.problem else "accent_fg" if state else "muted"
        if opt.state & QStyle.State_Selected and not row.problem:
            hint = "text"  # the coloured and grey inks are too faint on the selected row's fill
        for value, font, height, color in ((title, heading, top, c["text"]),
                                           (state or url, sub, bottom, c[hint])):
            rect.setHeight(height)
            painter.setFont(font)
            painter.setPen(QColor(color))
            painter.drawText(rect, Qt.AlignVCenter | Qt.AlignLeft | Qt.TextSingleLine,
                             painter.fontMetrics().elidedText(value, Qt.ElideRight, rect.width()))
            rect.translate(0, height)
        painter.restore()


class _Difference(QStyledItemDelegate):
    """Use the source mark instead of repeating a long profile label under every duplicate."""

    def paint(self, painter, option, index):
        model = index.model()
        if model.mode != "compare":
            plain = QStyleOptionViewItem(option)
            plain.state &= ~QStyle.State_HasFocus  # the row shows the focus, not a dotted box in one cell
            return super().paint(painter, plain, index)
        win = model.parent()
        row = model.rows[index.row()]
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text, opt.text = opt.text, ""
        _row_background(painter, opt)
        painter.save()
        painter.setClipRect(opt.rect)
        r = opt.rect.adjusted(D.SPACE["s"], 0, -D.SPACE["s"], 0)
        size = D.METRIC["l"]
        if index.column() == 1:
            icon = win._profile_icon(row.profile)
            if row.duplicate:
                text = " · ".join(text.splitlines())
        else:
            icon = win.arrow_icon if row.change else win.inspect_icon
        icon.paint(painter, r.left(), r.center().y()-size//2, size, size)
        r.setLeft(r.left() + size + D.SPACE["s"])
        _draw_line(painter, r, text, win.c["accent_fg" if row.change and index.column() == 2
                                               and not opt.state & QStyle.State_Selected else "text"],
                   D.PT["label"])
        painter.restore()


class _BookmarkTable(QTableView):
    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Leave more space for the title and URL than either metadata column.
        if self.model() and self.model().columnCount():
            self.setColumnWidth(0, round(self.viewport().width() * 0.43))


def _table(model):
    table = _BookmarkTable()
    table.setModel(model)
    table.setItemDelegateForColumn(0, _Title(table, model.parent()))
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    table.setShowGrid(False)
    # Tab leaves the table for the buttons below; arrow keys move between rows.
    table.setTabKeyNavigation(False)
    table.setWordWrap(False)
    table.setTextElideMode(Qt.ElideRight)
    table.setMouseTracking(True)
    table.setAccessibleName(t("Bookmarks"))
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(D.METRIC["media"])
    table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    def widths():
        if model.columnCount():
            table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
            table.setColumnWidth(0, round(table.viewport().width() * 0.43))
    model.modelReset.connect(widths)
    table.horizontalHeader().setSectionsClickable(False)
    return table


class BookmarksWindow(LibraryDialog):
    def __init__(self, parent=None, *, organizer=None, palette=None):
        super().__init__(t("Bookmarks") + " – Skyfold")
        if organizer is None:
            from ..organizer import Organizer
            organizer = Organizer()
        self.api = organizer
        self.c = palette or _palette_of(parent)
        self.closed = False
        self._reading = self._writing = False
        self._read_task = self._write_task = None
        self._generation = 0
        self._data = None
        self.profiles = {}
        self.totals = {}
        self._icons = {}
        self._show_matches = False
        self.view = "all"
        self._view_chosen = False
        self.profile = None
        self._pending = None
        self._context = None
        self._reveal = None
        self._failed_rows = {}
        self._previews = {}
        self._reserved = {}
        self._adds = {}
        self._target = self._original = None
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint)
        self.setAttribute(Qt.WA_DeleteOnClose)
        frame = QVBoxLayout(self)
        frame.setContentsMargins(0, 0, 0, 0)
        frame.setSpacing(0)
        self.split = QSplitter(Qt.Horizontal)
        self.split.setHandleWidth(D.SPACE["xs"])
        self.nav = QListWidget()
        self.nav.setObjectName("OrganizerNav")
        self.nav.setIconSize(QSize(D.SIZE["icon_grid"], D.SIZE["icon_grid"]))  # (the browsers' marks as large as the signs)
        self.nav.setItemDelegate(_Navigation(self.nav))
        self.nav.setAccessibleName(t("Bookmark views"))
        self.nav.setMinimumWidth(D.METRIC["input"])
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav.setTextElideMode(Qt.ElideRight)
        self.nav.setMouseTracking(True)
        self.nav.currentItemChanged.connect(self._navigate)
        self.split.addWidget(self.nav)
        self.pages = QStackedWidget()
        pane = SoftCard(D.RADIUS["window"])
        pane.setObjectName("LibraryPane")
        inner = QVBoxLayout(pane)
        inner.setContentsMargins(D.SPACE["xl"], D.SPACE["l"], D.SPACE["xl"], D.SPACE["m"])
        inner.setSpacing(D.SPACE["s"])
        inner.addWidget(self.pages, 1)
        self.status = _Status("", Qt.ElideRight)
        self.status.setObjectName("StatusLine")
        self.status.setAccessibleName(t("Status"))
        inner.addWidget(self.status)
        self.status.setText(t("Loading bookmarks…"))
        self.split.addWidget(pane)
        self.split.setCollapsible(1, False)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes(D.WINDOW["notes_split"])
        area = QHBoxLayout()
        area.setContentsMargins(D.SPACE["s"], 0, D.SPACE["s"], D.SPACE["s"])
        area.addWidget(self.split)
        frame.addLayout(area, 1)
        self._build_browser()
        self._build_editor()
        self._build_review()
        self._build_favorites()
        self._build_mobile()
        bar = self.make_title_bar(t("Bookmarks"))
        frame.insertWidget(0, bar)
        bar.setFixedHeight(D.METRIC["caption_hit"])
        self.search_field.setParent(bar)
        self.menu.setParent(bar)
        self.menu.setObjectName("ToggleNavigation")
        self.menu.setFixedSize(D.METRIC["tab"], D.METRIC["field"])
        self.menu.move(D.METRIC["input"], D.METRIC["inset"])
        self.search_field.setToolTip(t("Search bookmarks") + "  ·  " + shortcut("Ctrl+K"))
        # Keep the input inside TitleBar so native hit testing excludes it from drag.
        self.search_field.setEnabled(False)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(180)
        self._debounce.timeout.connect(self._populate)
        self.search.textChanged.connect(self._search_changed)
        self.search.returnPressed.connect(self.table.setFocus)
        for key in ("Ctrl+F", "Ctrl+K"):
            QShortcut(QKeySequence(key), self, activated=self._search)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        self.poll = QTimer(self)
        self.poll.setInterval(12000)
        self.poll.timeout.connect(self._poll)
        self.resize(*D.WINDOW["notes"])
        self.set_floor(D.METRIC["medium_dialog"], D.METRIC["preview_pane"])
        self.apply_palette(self.c)
        self.home.setEnabled(False)
        self.poll.start()
        self.refresh()

    def _page(self):
        page = QWidget()
        self.pages.addWidget(page)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(D.SPACE["s"])
        return page, lay

    def _build_browser(self):
        self.home, lay = self._page()
        self.heading = ElidedLabel("", Qt.ElideRight)
        self.heading.setObjectName("HeroBig")
        self.search = QLineEdit()
        self.search.setPlaceholderText(t("Search bookmarks"))
        self.search.setAccessibleName(t("Search bookmarks"))
        self.search.setClearButtonEnabled(True)
        self.search_field = SearchField(self.search, self.c)
        self.reload = _button(t("Refresh"), self.refresh)
        self.add = _button(t("New bookmark"), self._new)
        self.menu = _button("", self._toggle_nav)
        self.menu.setAccessibleName(t("Toggle sidebar"))
        self.menu.setToolTip(t("Toggle sidebar"))
        self.left = _Source(self, t("First profile"))
        self.right = _Source(self, t("Second profile"))
        self.swap = _button("", self._swap)
        self.swap.setAccessibleName(t("Swap profiles"))
        self.swap.setToolTip(t("Swap profiles"))
        self.smart = _button(t("Smart Sync"), self._smart)
        lay.addLayout(_line(self.heading, self.add, self.smart, self.reload))
        self.folder = _combo(t("Folder"))
        self.domain = _combo(t("Website"))
        self._selected_pair = (None, None)
        self.left.currentIndexChanged.connect(lambda *_: self._pair_changed(self.left))
        self.right.currentIndexChanged.connect(lambda *_: self._pair_changed(self.right))
        for box in (self.domain, self.folder):
            box.activated.connect(self._populate)
        self.pair = (self.left, self.swap, self.right, self.smart)
        lay.addLayout(_line(self.left, self.swap, self.right, self.folder, self.domain))
        self.differences = _button("", lambda: self._tab(False), "BookmarkTab")
        self.matches = _button("", lambda: self._tab(True), "BookmarkTab")
        for tab in (self.differences, self.matches):
            tab.setCheckable(True)
        self.hint = ElidedLabel("", Qt.ElideRight)
        self.hint.setObjectName("Lead")
        lay.addLayout(_line(self.differences, self.matches, self.hint))
        self.model = _Rows(self)
        self.table = _table(self.model)
        self.table.setItemDelegateForColumn(1, _Difference(self.table))
        self.table.setItemDelegateForColumn(2, _Difference(self.table))
        self.table.clicked.connect(self._proposal)
        self.table.activated.connect(lambda *_: self._activate())
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_context)
        for key in ("Shift+F10", "Menu"):
            shortcut = QShortcut(QKeySequence(key), self.table, activated=self._show_context)
            shortcut.setContext(Qt.WidgetShortcut)
        for key, delete in (("F2", False), ("Del", True)):
            named = QShortcut(QKeySequence(key), self.table, activated=lambda d=delete: self._row_key(d))
            named.setContext(Qt.WidgetShortcut)
        self.model.dataChanged.connect(self._update_buttons)
        self.table.selectionModel().currentChanged.connect(self._update_buttons)
        lay.addWidget(self.table, 1)
        self.empty = _label("", "Lead", True)
        self.empty.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.empty, 1)
        self.select = _button(t("Select all"), self.model.toggle_all, "Link")
        self.count = ElidedLabel("", Qt.ElideRight)
        self.count.setObjectName("Amount")
        self.inspect = _button(t("Inspect"), self._inspect)
        self.export = _button(t("Export…"), self._export)
        self.backups = _button(t("Backups"), self._backups)
        self.review = _button(t("Review changes"), self._review)
        self.undo = _button(t("Undo"), self._undo)
        lay.addLayout(_line(self.select, self.count, self.backups, self.inspect, self.export, self.review, self.undo))

    def _tab(self, matches):
        if matches == self._show_matches:
            (self.matches if matches else self.differences).setChecked(True)
            return
        self._show_matches = matches
        self._populate()

    def _proposal(self, index):
        # Click the last column to inspect the proposal. This never queues it.
        if self.model.mode == "compare" and index.column() == 2 and self.pages.currentWidget() == self.home:
            self._activate()

    def _build_editor(self):
        self.editor, lay = self._page()
        self.edit_heading = ElidedLabel("", Qt.ElideRight)
        self.edit_heading.setObjectName("HeroBig")
        lay.addWidget(self.edit_heading)
        self.origin = ElidedLabel("", Qt.ElideRight)
        self.origin.setObjectName("Lead")
        lay.addWidget(self.origin)
        self.destination = _combo(t("Profile"))
        self.edit_folder = _combo(t("Folder"))
        lay.addLayout(_line(self.destination, self.edit_folder))
        self.name = QLineEdit()
        self.address = QLineEdit()
        for field, title in ((self.name, t("Title")), (self.address, t("Web address"))):
            field.setAccessibleName(title)
            field.setPlaceholderText(title)
            lay.addWidget(field)
        self.explanation = _label("", "Lead", True)
        lay.addWidget(self.explanation)
        lay.addStretch()
        self.remove = _button(t("Delete"), self._delete, "Danger")
        self.save = _button(t("Save"), self._save, "Primary")
        self.cancel_edit = _button(t("Cancel"), self._back)
        lay.addLayout(_line(self.remove, None, self.cancel_edit, self.save))
        for field in (self.name, self.address):
            field.textChanged.connect(self._validate)
            field.returnPressed.connect(self._save)  # (Save checks the fields again itself)
        self.edit_folder.currentIndexChanged.connect(self._validate)
        # Tab goes down the page, then to Save before the ways out.
        order = (self.destination, self.edit_folder, self.name, self.address, self.save, self.cancel_edit, self.remove)
        for first, second in zip(order, order[1:]):
            QWidget.setTabOrder(first, second)

    def _build_review(self):
        self.confirm, lay = self._page()
        self.prompt = _label("", "HeroBig", True)
        self.detail = _label("", "Lead", True)
        self.version = _combo(t("Backups"))
        self.smart_scope = _combo(t("Smart Sync"))
        self.summary = _Rows(self)
        self.changes = _table(self.summary)
        self.changes.setAccessibleName(t("Review changes"))
        self.accept_change = _button(t("Save changes"), self._apply, "Primary")
        self.back = _button(t("Back"), self._back)
        lay.addWidget(self.prompt)
        lay.addWidget(self.detail)
        lay.addWidget(self.version)
        lay.addWidget(self.smart_scope)
        lay.addWidget(self.changes, 1)
        # Without rows (Smart Sync, Backups) the text stays at the top: the spare height is not
        # shared out between the title and the explanation.
        self._review_rest = QSpacerItem(0, 0, QSizePolicy.Minimum, QSizePolicy.Minimum)
        lay.addItem(self._review_rest)
        self.pick_restore = _button(t("Select all"), self.summary.toggle_all, "Link")
        self.summary.dataChanged.connect(self._restore_selection)
        lay.addLayout(_line(self.pick_restore, None, self.back, self.accept_change))

    @staticmethod
    def _transfer_body(outer):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.NoFocus)  # its fields and buttons are the stops; Tab scrolls to them
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, D.SPACE["s"], 0)
        lay.setSpacing(D.SPACE["s"])
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        # setWidget enables a solid fill over the library material. The page shares its pane.
        body.setAutoFillBackground(False)
        scroll.viewport().setAutoFillBackground(False)
        return scroll, lay

    def _build_mobile(self):
        self.mobile_page, outer = self._page()
        self.mobile_scroll, lay = self._transfer_body(outer)
        lay.addWidget(_label(t("Safari on iPhone & iPad"), "HeroBig", True))
        lay.addWidget(_label(t("Preview · Transfer one new link via iCloud Drive. No Mac required."), "Lead", True))
        self.mobile_form = QWidget()
        form = QVBoxLayout(self.mobile_form)
        form.setContentsMargins(0, 0, 0, D.SPACE["xxs"])  # (room for the fields' bottom line)
        form.setSpacing(D.SPACE["s"])
        form.addWidget(_label(t("Choose a bookmarks bar. Enable full iCloud Drive sync and Bookmarks, "
                                "then use Sync now in the tray panel."), wrap=True))
        self.mobile_browser = _combo(t("Browser on this PC"))
        self.mobile_browser.addItems(["Edge", "Chrome"])
        self.mobile_profile = QLineEdit("Default")
        self.mobile_profile.setAccessibleName(t("Profile folder"))
        form.addWidget(_label(t("Browser and profile folder (Default, Profile 1, …)"), wrap=True))
        form.addLayout(_line(self.mobile_browser, self.mobile_profile))
        lay.addWidget(self.mobile_form)
        self.mobile_message = _label("", "Lead", True)
        lay.addWidget(self.mobile_message)
        self.mobile_search = QLineEdit()
        self.mobile_search.setPlaceholderText(t("Filter new links by name or address"))
        self.mobile_search.setAccessibleName(self.mobile_search.placeholderText())
        lay.addWidget(self.mobile_search)
        self.mobile_list = QListWidget()
        self.mobile_list.setObjectName("MobileLinks")
        self.mobile_list.setAccessibleName(t("New links"))
        self.mobile_list.setMinimumHeight(D.METRIC["field"] * 3)
        self.mobile_list.setTextElideMode(Qt.ElideRight)
        self.mobile_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.mobile_list.currentItemChanged.connect(self._mobile_choice)
        self.mobile_search.textChanged.connect(self._mobile_filter)
        lay.addWidget(self.mobile_list)
        self.mobile_detail = _label("", "RowLabel", True)
        self.mobile_detail.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        lay.addWidget(self.mobile_detail)
        # On a line of its own: a long address has no place to break, and would push the page aside.
        self.mobile_address = ElidedLabel("")
        self.mobile_address.setObjectName("RowLabel")
        lay.addWidget(self.mobile_address)
        self.mobile_note = _label("", "Lead", True)
        lay.addWidget(self.mobile_note)
        self.mobile_devices = []
        for name in ("iPhone", "iPad"):
            button = _button(t("Checked on {device}", device=name), self._mobile_confirm)
            button.setCheckable(True)
            button.setObjectName("DeviceCheck")
            self.mobile_devices.append(button)
        lay.addLayout(_line(*self.mobile_devices, None))
        lay.addStretch()
        # Keep disclosure outside the scroll area, next to the only action that writes a file.
        self.mobile_warning = _label(t("This saves one unencrypted HTML file to your synced Drive folder. "
                                       "Anyone with access can read the link. Import only once, then delete the file."),
                                     "Lead", True)
        outer.addWidget(self.mobile_warning)
        self.mobile_again = _button(t("Start over"), self._mobile_reset)
        self.mobile_go = _button(t("Compare"), self._mobile_go, "Primary")
        self.mobile_back = _button(t("Back"), self._back)
        outer.addLayout(_line(self.mobile_back, None, self.mobile_again, self.mobile_go))
        self._mobile_clear()

    def _mobile_clear(self):
        self._transfer = {}
        self.mobile_list.clear()
        self.mobile_search.clear()
        self.mobile_message.clear()
        self.mobile_detail.clear()
        self.mobile_detail.hide()
        self.mobile_address.setText("")
        self.mobile_address.hide()
        self.mobile_message.hide()
        self.mobile_note.clear()
        self.mobile_note.hide()
        self.mobile_warning.hide()
        self.mobile_profile.setText("Default")
        self.mobile_browser.setCurrentIndex(0)
        for control in self.mobile_devices:
            control.setChecked(False)
            control.hide()
        for widget in (self.mobile_list, self.mobile_search, self.mobile_form, self.mobile_again, self.mobile_go):
            widget.hide()

    def _mobile_open(self):
        if getattr(self, "_narrow", False):
            self.split.setSizes([0, self.width()])
        self._page_show(self.mobile_page)
        self._mobile_clear()
        self._request("mobile_import", ("status",), self._mobile_result)

    def _mobile_filter(self):
        self.mobile_list.clear()
        query = self.mobile_search.text().casefold().strip()
        count = 0
        for i, item in enumerate(self._transfer.get("items", ())):
            if query and query not in item["title"].casefold() and query not in item["url"].casefold():
                continue
            count += 1
            if count <= 100:
                line = QListWidgetItem(item["title"] + "   ·   " + item["url"])
                line.setToolTip(plain_tip(item["url"]))
                line.setData(Qt.UserRole, i)
                self.mobile_list.addItem(line)
        self.mobile_message.setText(t("New links: {count}. Select one. Filter to see results beyond the first 100.",
                                      count=count) if count > 100 else t("New links: {count}", count=count))
        self.mobile_list.setCurrentRow(-1)
        self._mobile_choice()

    def _mobile_choice(self, *_):
        if self._transfer.get("state") != "review":
            return
        current = self.mobile_list.currentItem()
        self.mobile_go.setEnabled(current is not None)
        self.mobile_detail.clear()
        self.mobile_address.setText("")
        if current is not None:
            data = self._transfer["items"][current.data(Qt.UserRole)]
            self.mobile_detail.setText(_breakable(data["title"]))
            self.mobile_address.setText(data["url"])
        self.mobile_detail.setVisible(current is not None)
        self.mobile_address.setVisible(current is not None)

    def _device_icons(self):
        for button in self.mobile_devices:
            button.setIcon(glyph("check" if button.isChecked() else "device",
                                 self.c["accent_fg"] if button.isChecked() else self.c["muted"]))

    def _mobile_confirm(self):
        self._device_icons()
        ready = all(b.isChecked() for b in self.mobile_devices)
        self.mobile_go.setText(t("Finish") if ready else t("Check iCloud copy"))

    def _mobile_reset(self):
        if self._transfer.get("state") == "pending":
            if self._transfer["present"] and self._transfer["observed"] != "foreign":
                return
            if not self._transfer.get("warned"):
                self._transfer["warned"] = True
                self.mobile_again.setText(t("Stop tracking"))
                self.mobile_message.setText(t("Stop tracking this file? No bookmarks will be removed. "
                                              "Check both devices before sending the same link again."))
                return
            self._request("mobile_import", ("forget", "", "", self._transfer["file"]), self._mobile_result)
        else:
            self._mobile_result(dict(state="off"))

    def _mobile_go(self):
        stage = self._transfer.get("state")
        if stage == "pending":
            if all(b.isChecked() for b in self.mobile_devices):
                args = ("finish", "", "", self._transfer["file"])
            else:
                args = ("status",)
        elif stage == "review":
            current = self.mobile_list.currentItem()
            if current is None:
                return
            choice = {k: self._transfer[k] for k in ("drive", "profile")}
            choice["item"] = self._transfer["items"][current.data(Qt.UserRole)]
            args = ("send", self.mobile_browser.currentText(), self.mobile_profile.text().strip(), choice)
        elif stage == "error":
            args = ("status",)
        else:
            args = ("preview", self.mobile_browser.currentText(), self.mobile_profile.text().strip())
        self._request("mobile_import", args, self._mobile_result)

    def _mobile_result(self, result):
        self.status.clear()
        browser, profile = self.mobile_browser.currentIndex(), self.mobile_profile.text()
        self._mobile_clear()
        self._transfer = data = result or dict(state="error")
        stage = data["state"]
        self.mobile_browser.setCurrentIndex(browser)
        self.mobile_profile.setText(profile)
        self.mobile_go.show()
        self.mobile_go.setEnabled(True)
        self.mobile_go.setText(t("Compare"))
        self.mobile_again.setText(t("Start over"))
        if stage == "pending":
            self.mobile_detail.setText(data["file"] + "\n" + _breakable(data["title"]))
            self.mobile_address.setText(data["url"])
            self.mobile_message.setText({
                "match": t("One matching link in the iCloud copy. Verify the title and address on both devices."),
                "waiting": t("Waiting for a matching Safari copy. Do not import twice."),
                "different": t("The address has a different title in Safari. Check both devices."),
                "foreign": t("Cannot verify the file. Do not import it or delete it."),
                "duplicate": t("This address appears more than once in Safari. Do not import again."),
            }[data["observed"]])
            if data["observed"] == "foreign":
                self.mobile_again.show()
                self.mobile_again.setText(t("Stop tracking…"))
            elif data["present"] and data["observed"] != "waiting":
                self.mobile_note.setText(t("Already in Safari. Do not import. Delete this HTML file in Files, "
                                            "then use Sync now in Skyfold."))
            elif data["present"]:
                self.mobile_note.setText(t("If not yet imported, wait for the file in iCloud Drive. On ONE device, "
                                            "go to Settings → Apps → Safari → Import → Choose File. Import once. "
                                            "Delete the unencrypted HTML file in Files afterwards."))
            else:
                self.mobile_note.setText(t("The file is no longer on this PC. Use Sync now in the tray panel, "
                                            "then check the iCloud copy. Check each device for exactly one link."))
                self.mobile_again.show()
                self.mobile_again.setText(t("Stop tracking…"))
                if data["observed"] == "match":
                    for b in self.mobile_devices:
                        b.show()
            self._mobile_confirm()
        elif stage == "review" and data["items"]:
            self.mobile_search.show()
            self.mobile_list.show()
            self.mobile_again.show()
            self.mobile_warning.show()
            self.mobile_go.setText(t("Save to iCloud Drive"))
            self._mobile_filter()
            self.mobile_search.setFocus()
        else:
            self.mobile_form.show()
            self.mobile_message.setText({
                "review": t("No new unique addresses. Existing and repeated links were skipped."),
                "stale": t("Use Sync now, wait for Safari bookmarks to finish, then compare again within 15 minutes."),
                "finished": t("You confirmed this link on iPhone and iPad."),
                "error": t("Check the profile and full Drive sync. Stop Mac pairing first. "
                           "If a file was created, check its status before trying again."),
            }.get(stage, ""))
            if stage == "error":
                self.mobile_go.setText(t("Check status"))
        for label in (self.mobile_detail, self.mobile_address, self.mobile_note, self.mobile_message):
            label.setVisible(bool(label.text()))
        self.mobile_scroll.verticalScrollBar().setValue(0)

    def _build_favorites(self):
        self.favorites_page, outer = self._page()
        self.pair_scroll, lay = self._transfer_body(outer)
        self.pair_help = _button(t("How to pair"), self._toggle_pair_help, "Link")
        self.pair_help.setCheckable(True)
        lay.addLayout(_line(_label(t("Safari Favorites"), "HeroBig", True), None, self.pair_help))
        lay.addWidget(_label(t("Preview · Encrypted via iCloud Drive. Approve additions on your Mac."), "Lead", True))
        self.pair_steps = _label(t("Enable full iCloud Drive sync. On your Mac, run the Skyfold Favorites "
                                   "companion with --pair to get a private code."), wrap=True)
        self.pair_steps.hide()
        lay.addWidget(self.pair_steps)
        self.favorites_info = _label("", "Lead", True)
        lay.addWidget(self.favorites_info)
        self.pair_form = QWidget()
        form = QVBoxLayout(self.pair_form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(D.SPACE["s"])
        self.pc_browser = _combo(t("Browser on this PC"))
        self.pc_browser.addItems(["Edge", "Chrome"])
        self.pc_profile = QLineEdit("Default")
        self.pc_profile.setAccessibleName(t("Profile folder"))
        form.addWidget(_label(t("Browser and profile folder (Default, Profile 1, …)"), wrap=True))
        form.addLayout(_line(self.pc_browser, self.pc_profile))
        self.pair_code = QLineEdit()
        self.pair_code.setEchoMode(QLineEdit.Password)
        self.pair_code.setAccessibleName(t("Private pairing code"))
        self.pair_code.setPlaceholderText(t("Private pairing code"))
        form.addWidget(self.pair_code)
        self.pair_error = _label("", "ErrorText", True)
        lay.addWidget(self.pair_form)
        lay.addStretch()
        self.pair_start = _button(t("Pair Mac"), lambda: self._favorites("connect"), "Primary")
        self.pair_stop = _button(t("Stop sending"), lambda: self._favorites("disconnect"), "Destructive")
        self.pair_back = _button(t("Back"), self._back)
        self.pair_error.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.pair_error.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        footer = _line(self.pair_back, self.pair_error, self.pair_stop, self.pair_start)
        footer.insertStretch(1)
        outer.addLayout(footer)
        self.pair_code.textChanged.connect(self._pair_ready)
        self.pc_profile.textChanged.connect(self._pair_ready)
        self._pair_ready()

    def _toggle_pair_help(self):
        show = self.pair_help.isChecked()
        self.pair_steps.setVisible(show)
        self.pair_help.setText(t("Hide instructions") if show else t("How to pair"))
        self.pair_scroll.verticalScrollBar().setValue(0)

    def _reveal_pair_field(self):
        if self.closed or not self.pair_form.isVisible():
            return
        field = self.focusWidget()
        if field in (self.pc_profile, self.pc_browser, self.pair_code):
            target = self.pair_form if self.pair_form.height() <= self.pair_scroll.viewport().height() else field
            self.pair_scroll.ensureWidgetVisible(target, 0, 0)

    def _pair_ready(self):
        import re

        from ..favorites_wire import pairing_key

        profile = self.pc_profile.text().strip()
        code = self.pair_code.text().strip()
        profile_error = code_error = ""
        if not re.fullmatch(r"Default|Profile [1-9][0-9]*", profile):
            profile_error = t("Use Default or a folder name such as Profile 1.")
        if code:
            try:
                pairing_key(code)
            except ValueError:
                code_error = (t("One character is missing from the pairing code.") if len(code) == 42
                              else t("Paste the complete 43-character code from your Mac."))
        message = profile_error or code_error
        self.pc_profile.setAccessibleDescription(profile_error)
        self.pair_code.setAccessibleDescription(code_error)
        if self.pair_error.text() != message:
            self.pair_error.setText(message)
            QTimer.singleShot(0, self, self._reveal_pair_field)
        self.pair_error.setVisible(bool(message) and not self.pair_form.isHidden())
        self.pair_start.setEnabled(bool(code and not message))

    def _favorites(self, operation):
        if operation == "status":
            if getattr(self, "_narrow", False):
                self.split.setSizes([0, self.width()])
            self._page_show(self.favorites_page)
            self.pair_help.setChecked(False)
            self._toggle_pair_help()
            self.pair_help.hide()
            self.pair_form.hide()
            self.pair_error.hide()
            self.pair_start.hide()
            self.pair_stop.hide()
            self.favorites_info.clear()
        args = (operation,)
        if operation == "connect":
            args += (self.pc_browser.currentText(), self.pc_profile.text().strip(), self.pair_code.text().strip())
            self.pair_code.clear()

        def finished(state):
            self.status.clear()
            if state is None:
                self.favorites_info.setText(t("Check the profile, pairing code and iCloud Drive. "
                                              "Return to Safari Favorites to check the connection."))
                self.pair_back.setFocus()
                self.pair_scroll.verticalScrollBar().setValue(0)
                return
            paired = state["enabled"]
            self.pair_help.setVisible(not paired)
            if paired:
                self.pair_help.setChecked(False)
                self._toggle_pair_help()
            self.pair_form.setVisible(not paired)
            self._pair_ready()
            self.pair_start.setVisible(not paired)
            self.pair_stop.setVisible(paired)
            if paired:
                self.favorites_info.setText(t("{profile} · Last PC copy contains {count} links. "
                                              "After approval, check Favorites on your iPhone or iPad. "
                                              "Stopping leaves the encrypted copy in Drive.",
                                              profile=state["profile"], count=state["count"]))
                self.pair_back.setFocus()
            else:
                self.favorites_info.setText(t("Off. Skyfold will send only this profile’s bookmarks bar when it changes."))
                self.pc_browser.setFocus()
                QTimer.singleShot(0, self, self._reveal_pair_field)
        self._request("favorites", args, finished)

    def _search_changed(self):
        if self.model.picks:
            self.model.toggle_all()
        self._debounce.start()

    def _search(self):
        if self.pages.currentWidget() == self.home:
            self.search.setFocus()
            self.search.selectAll()

    def _toggle_nav(self):
        show = not self.split.sizes()[0]
        self.split.setSizes(D.WINDOW["notes_split"] if show else [0, self.width()])
        if show:
            self.nav.setFocus()

    def _nav_entries(self):
        yield "compare", None, "compare", t("Compare")
        yield "all", None, "bookmark", t("All bookmarks")
        yield "recent", None, "clock", t("Recently changed")
        yield "duplicates", None, "copies", t("Duplicates")
        yield "history", None, "history", t("History & undo")
        for key, profile in self.profiles.items():
            yield "profile", key, "cloud" if key == "safari" else "globe", _name(profile)
        if hasattr(self.api, "mobile_import"):
            yield "mobile", None, "device", t("iPhone & iPad")
        if hasattr(self.api, "favorites"):
            yield "favorites", None, "star", t("Safari Favorites")

    def _profile_icon(self, key):
        browser = self.profiles[key]["browser"]
        if browser not in self._icons:
            self._icons[browser] = browser_icon(browser, self.c)
        return self._icons[browser]

    @staticmethod
    def _scope(profile):
        count = len(profile["items"])
        return (t("{folder} · 1 bookmark", folder=profile["scope"]) if count == 1 else
                t("{folder} · {count} bookmarks", folder=profile["scope"], count=count))

    def _profile_icons(self):
        for box in (self.left, self.right):
            for i in range(box.count()):
                key = box.itemData(i)
                if key in self.profiles:
                    profile = self.profiles[key]
                    box.setItemIcon(i, self._profile_icon(key))
                    box.setItemData(i, plain_tip(_place(profile)), Qt.ToolTipRole)
            if box.currentData() not in self.profiles:
                box.setToolTip(t("Choose a profile"))
                box.setAccessibleDescription(t("Choose a profile"))
            else:
                p = self.profiles[box.currentData()]
                box.setAccessibleDescription(self._scope(p))
                box.update()
                box.setToolTip(plain_tip(t("{folder} · Last snapshot {date}",
                                           folder=_place(p), date=_date(p["updated"]))))

    def _navigation(self):
        self.totals["all"] = sum(len(p["items"]) for p in self.profiles.values())
        selected = (("favorites", None) if self.pages.currentWidget() == self.favorites_page
                    else ("mobile", None) if self.pages.currentWidget() == self.mobile_page
                    else (self.view, self.profile))
        with QSignalBlocker(self.nav):
            self.nav.clear()
            violet = theme.service_color(self.c, "bookmark") or self.c["accent_fg"]
            for view, key, icon, title in self._nav_entries():
                if key and self.nav.count() == 5:
                    group = QListWidgetItem(t("Profiles"))
                    group.setFlags(Qt.NoItemFlags)
                    font = self.nav.font()
                    font.setPointSizeF(D.PT["caption"])
                    font.setWeight(QFont.DemiBold)
                    group.setFont(font)
                    group.setForeground(QColor(self.c["muted"]))
                    self.nav.addItem(group)
                image = self._profile_icon(key) if key else glyph(icon, violet)
                item = QListWidgetItem(image, title)
                item.setData(Qt.UserRole, (view, key))
                item.setToolTip(plain_tip(_place(self.profiles[key]) if key else title))
                self.nav.addItem(item)
                if (view, key) == selected:
                    self.nav.setCurrentItem(item)

    def _navigate(self, item, *_):
        if not self.nav.isEnabled() or not item or not item.data(Qt.UserRole):
            return
        view, profile = item.data(Qt.UserRole)
        # Both transfer pages are destinations, not modal decisions. Leaving
        # one must discard its private fields, never forget a pending receipt.
        returning = self.pages.currentWidget() != self.home
        if returning:
            self._drop_detail()
        if view == "mobile":
            self._mobile_open()
            return
        if view == "favorites":
            self._favorites("status")
            return
        self._view_chosen = True
        if returning:
            self._page_show(self.home)
        if (view, profile) != (self.view, self.profile):
            self.view, self.profile = view, profile
            self.search.clear()
            self.status.setText("")
            self._filters(reset=True)
            self._populate()
        if returning and self._data is None:
            self.refresh()
        if getattr(self, "_narrow", False):
            self.split.setSizes([0, self.width()])
            # Never leave keyboard focus in the hidden sidebar.
            target = self.table if self.table.isVisible() else self.search
            target.setFocus(Qt.OtherFocusReason)

    def _set_pair(self, left, right):
        # Never publish an intermediate (A,A) pair while swapping or repopulating.
        for box, key in ((self.left, left), (self.right, right)):
            with QSignalBlocker(box):
                box.setCurrentIndex(box.findData(key) if key else -1)
        self._selected_pair = (self.left.currentData(), self.right.currentData())
        if all(self._selected_pair):
            self._choose_replacement = False

    def _pair_changed(self, which):
        if self.closed or self._data is None:
            return
        left, right = self.left.currentData(), self.right.currentData()
        if left is not None and left == right:
            # The other side gets the previously selected profile, never a third one.
            if which is self.left:
                right = self._selected_pair[0]
            else:
                left = self._selected_pair[1]
        self._set_pair(left, right)
        self._show_matches = False
        self._populate()

    def _swap(self):
        self._set_pair(*reversed(self._selected_pair))
        self._populate()

    def _filters(self, reset=False):
        profiles = self.profiles
        first, second = self._selected_pair
        missing = any(key and key not in profiles for key in (first, second))
        if missing:
            self._choose_replacement = True
            self._show_matches = False
        first = first if first in profiles else None
        second = second if second in profiles else None
        if not getattr(self, "_choose_replacement", False):
            first = first or next((k for k in profiles if k != second), None)
            second = second or next((k for k in profiles if k != first), None)
        pairs = [(_place(p), k) for k, p in profiles.items()]
        for box in (self.left, self.right):
            if box.view().isVisible():
                box.hidePopup()
            _fill(box, pairs)
        self._set_pair(first, second)
        if self.view in ("history", "compare"):
            return
        folders, domains = set(), set()
        for profile in self._sources():
            for item in profile["items"]:
                folders.add(_folder(profile, item))
                domains.add(_domain(item["url"]))
        _fill(self.folder, [(t("All folders"), None), *((x, x) for x in sorted(folders) if x)],
              None if reset else self.folder.currentData())
        _fill(self.domain, [(t("All websites"), None), *((x, x) for x in sorted(domains) if x)],
              None if reset else self.domain.currentData())

    def _sources(self):
        return [self.profiles[self.profile]] if self.profile else self.profiles.values()

    def _check_receipts(self, data, message):
        # History is read in the same SQLite snapshot as the profiles.
        # Never use the preview as the input to a write or a sync comparison.
        previous = {e["token"]: e.get("preview") for e in self._data["history"]} if self._data else {}
        self._previews.clear()
        self._reserved.clear()
        self._adds = {}
        failed = confirmed = cancelled = False
        for event in data["history"]:
            key, status = event["profile"], event["status"]
            preview = event.get("preview")
            if not preview:
                last = previous.get(event["token"])
                if last or (self._data is not None and event["token"] not in previous):
                    if status in ("unknown", "stale"):
                        failed = True
                        if last and last["before"]:
                            old = last["before"]
                            self._failed_rows[key, old["id"]] = (old.get("stamp"), _status(status))
                    confirmed |= status == "done"
                    cancelled |= status == "cancelled"
                continue
            before, after = preview["before"], preview["after"]
            if after:
                self._reserved.setdefault(key, set()).add(url_key(after["url"]))
            state = (t("Confirmed") if status == "done" else
                     t("Deletion pending") if not after else t("Waiting for the browser"))
            if before:
                self._failed_rows.pop((key, before["id"]), None)
                self._previews[key, before["id"]] = (after, state)
            else:
                self._adds[key, url_key(after["url"])] = (after, state)
        if self._failed_rows:
            visible = {(p["id"], i["id"]): i.get("stamp") for p in data["profiles"] for i in p["items"]}
            self._failed_rows = {k: v for k, v in self._failed_rows.items() if k in visible and visible[k] == v[0]}
        waiting = bool(self._previews or self._adds)
        self.poll.setInterval(2000 if waiting else 12000)
        if failed:
            return t("Change not confirmed. Check the browser and History & undo.")
        if not waiting:
            if cancelled:
                return t("Change cancelled.")
            if confirmed or message == t("Waiting for the browser"):
                return t("Confirmed") if confirmed else t("Check History & undo for the result.")
        return message

    def _compare_preview(self, row, peers):
        preview = self._previews.get((row.profile, row.item["id"]))
        if row.profile == "safari" and not row.duplicate and not row.change:
            preview = peers.get(url_key(row.item["url"]))
        if not preview and row.change:
            preview = self._adds.get((row.change["profile"], url_key(row.item["url"])))
        if preview:
            after, row.waiting = preview
            item = after or row.item
            # The underlying row can belong to Safari. Do not present a
            # counterpart edit as if it were a change to Safari itself.
            if row.profile == "safari":
                item = row.item
            if after and row.profile != "safari":
                row.item = dict(row.item, **after)
            row.cells = (item["title"] + "\n" + item["url"], row.cells[1], row.waiting)
            row.change = None
        return row

    def _library(self):
        folder, domain = self.folder.currentData(), self.domain.currentData()
        for p in self._sources():
            counts = Counter(url_key(v["url"]) for v in p["items"]) if self.view == "duplicates" else None
            pending = [(item, state) for (profile, _), (item, state) in self._adds.items() if profile == p["id"]]
            for original, state in chain(((i, "") for i in p["items"]), pending):
                item = original
                if not state:
                    after, state = self._previews.get((p["id"], original["id"]), (None, ""))
                    if after:
                        item = dict(original, **after)
                if counts is not None and counts[url_key(original["url"])] < 2:
                    continue
                if folder and _folder(p, item) != folder or domain and _domain(item["url"]) != domain:
                    continue
                scope = _name(p)
                if self.view == "recent":
                    scope += "\n" + _date(item.get("changed"))
                problem = self._failed_rows.get((p["id"], item.get("id")), (None, ""))[1]
                yield _Row((item["title"] + "\n" + item["url"], _folder(p, item), scope),
                           p["id"], item, waiting=state, problem=problem)

    def _history(self):
        for event in self._data["history"]:
            key = event["profile"]
            owner = _name(self.profiles[key]) if key in self.profiles else t("Disconnected profile")
            # (low rows hold one line there: the browser's name goes beside the operation)
            gap = " · " if getattr(self, "_compact", False) else "\n"
            yield _Row((event["title"] + "\n" + _date(event["time"]), _kind(event["kind"]) + gap + owner,
                        _status(event["status"])), key, event)


    def _populate(self, *_):
        if self.closed or self._data is None or self.pages.currentWidget() != self.home:
            return
        self._debounce.stop()
        compare, history = self.view == "compare", self.view == "history"
        library = not compare and not history
        self.heading.setText(t("Compare bookmarks") if compare and not getattr(self, "_compact", False)
                             else self.nav.currentItem().text())
        self.hint.setVisible(not compare or not getattr(self, "_compact", False)
                             or self._smart_enabled() and bool(self._left_over()))
        for w in (*self.pair, self.matches, self.differences):
            w.setVisible(compare)
        for w in (self.folder, self.domain, self.export):
            w.setVisible(library)
        writable = library and bool(self.profile and self.profile != "safari")
        self.add.setVisible(writable)
        self.backups.setVisible(writable)
        self.review.setVisible(compare and not self._show_matches)
        self.undo.setVisible(history)
        self.select.setVisible(not history and not (compare and self._show_matches))
        self.inspect.setText(t("Backup") if history else t("Inspect"))
        empty = t("No matching bookmarks.")
        if history:
            mode, rows = "history", list(self._history())
            headers = (t("Bookmark"), t("Operation"), t("Status"))
            self.hint.setText(t("Queued changes wait for the browser. Check uncertain results before retrying."))
            empty = t("No changes yet.")
        elif compare:
            mode, rows = "compare", []
            headers = (t("Bookmark"), t("Difference"), t("Proposed action"))
            a, b = self.left.currentData(), self.right.currentData()
            same = []
            if a and b:
                peers = {}
                if a == "safari" and self._previews:
                    for item in self.profiles[b]["items"]:
                        preview = self._previews.get((b, item["id"]))
                        if preview:
                            peers[url_key(item["url"])] = preview
                rows = [self._compare_preview(r, peers) for r in _compare(self.profiles[a], self.profiles[b], same)]
                for row in same:
                    self._compare_preview(row, peers)
                empty = t("No differences found.")
            else:
                empty = (t("A profile disconnected. Choose a replacement to compare again.")
                         if len(self.profiles) > 1 else _extension_hint())
            self.differences.setText(t("Differences") + f"   {len(rows)}")
            self.matches.setText(t("Matches") + f"   {len(same)}")
            self.differences.setChecked(not self._show_matches)
            self.matches.setChecked(self._show_matches)
            self.totals["compare"] = len(rows)
            self.nav.viewport().update()
            if self._show_matches and a and b:
                mode, rows = "matches", same
                headers = (t("Bookmark"), _name(self.profiles[a]), _name(self.profiles[b]))
                empty = t("No matching bookmarks.")
            self._profile_icons()
            enabled = self._smart_enabled()
            self.smart.setText(t("Smart Sync on") if enabled else t("Smart Sync"))
            self.smart.setEnabled(bool(a and b and b != "safari"))
            self.swap.setEnabled(bool(a and b))
            self.matches.setEnabled(bool(a and b))
            self.hint.setText(t("Same address, title and relative folder.") if self._show_matches
                              else t("Safari is read-only. Swap profiles to use Safari as the source.") if b == "safari"
                              else t("Smart Sync left {n} new bookmarks for you to choose here.", n=self._left_over())
                              if enabled and self._left_over()
                              else t("{n} bookmarks are gone from Safari but stay here. Delete them here if you like.",
                                     n=self._followed(b)) if enabled and a == "safari" and self._followed(b)
                              else t("Edits and deletions in Safari reach only the links Smart Sync added.")
                              if enabled and a == "safari" and self._followed(b) is not None
                              else t("Missing bookmarks are never deleted automatically."))
        else:
            mode, rows = "library", list(self._library())
            headers = (t("Bookmark"), t("Folder"), t("Profile"))
            if self.view == "recent":
                rows.sort(key=lambda row: row.item.get("changed", 0), reverse=True)
            if self.view == "duplicates":
                rows.sort(key=lambda row: (row.profile, url_key(row.item["url"])))
                self.hint.setText(t("Same address in one profile. Check the folders before removing a copy."))
                empty = t("No duplicates found.")
            elif self.profile:
                p = self.profiles[self.profile]
                self.hint.setText(t("{folder} · Last snapshot {date}", folder=p["scope"], date=_date(p["updated"])))
            else:
                self.hint.setText(t("Select bookmarks to export, or open a profile to add a bookmark."))
        if not self.profiles and not history:
            empty = (t("Sync Safari bookmarks in Settings. Browser folders need the portable Skyfold from GitHub.")
                     if store.packaged() else
                     t("Open the Skyfold browser extension and choose a folder, or sync Safari bookmarks in Settings."))
        terms = self.search.text().casefold().split()
        if terms:
            def matches(row):
                text = " ".join((*row.cells, _name(self.profiles[row.profile])
                                 if row.profile in self.profiles else "")).casefold()
                return all(term in text for term in terms)
            rows = [r for r in rows if matches(r)]
            empty = t("No matching bookmarks.")
        current = self._current() if self.model.mode == mode else None
        kept = _row_key(current)
        reveal, self._reveal = self._reveal, None
        if current and not reveal and mode == "library" and current.waiting and not current.item.get("id"):
            # The first ACK assigns a real browser ID to a pending add.
            reveal = (current.profile, url_key(current.item["url"]))
        self.model.populate(rows, headers, mode)
        self.empty.setText(empty)
        self.empty.setVisible(not rows)
        self.table.setVisible(bool(rows))
        if rows:
            # A refresh with new content keeps the row the user picked, if it is still there.
            at = next((i for i, r in enumerate(rows) if _row_key(r) == kept), 0) if kept else 0
            if reveal and mode == "library":
                found = [i for i, row in enumerate(rows) if row.profile == reveal[0]
                         and url_key(row.item["url"]) == reveal[1]]
                if len(found) == 1:
                    at = found[0]
            self.table.selectRow(at)
            if at or reveal:
                self.table.scrollTo(self.model.index(at, 0))
        self._update_buttons()

    def _current(self):
        i = self.table.currentIndex().row()
        return self.model.rows[i] if 0 <= i < len(self.model.rows) else None

    def _update_buttons(self, *_):
        m = self.model
        row = self._current()
        n = len(m.picks)
        self.count.setText(t("{count} selected", count=n) if n else t("Shown: {count}", count=len(m.rows)))
        self.select.setEnabled(any(m.selectable(i) for i in range(len(m.rows))))
        self.select.setText(t("Clear selection") if n else t("Select all"))
        self.export.setEnabled(bool(n))
        self.review.setEnabled(bool(n))
        self.inspect.setEnabled(bool(row and not row.waiting))
        if self.view != "history":
            self.inspect.setText(t("Edit") if row and row.profile != "safari" and self.view != "compare"
                                 else t("Inspect"))
        if self.view == "history":
            self.undo.setText(t("Cancel change") if row and row.item["status"] == "queued" else t("Undo"))
            self.undo.setEnabled(bool(row and (row.item["undoable"] or row.item["status"] == "queued")))

    def _sync_navigation(self):
        # Only an editor, a confirmation or an unfinished request needs a lock.
        browse = self.pages.currentWidget() in (self.home, self.favorites_page, self.mobile_page)
        self.menu.setVisible(browse)
        self.menu.setEnabled(not self._writing)
        self.nav.setEnabled(browse and not self._writing)

    def _page_show(self, page):
        self._generation += 1
        self.search_field.setVisible(page == self.home)
        self.pages.setCurrentWidget(page)
        self._sync_navigation()
        self.status.setText("")

    def _back(self):
        if self._writing:
            return
        pairing = self.pages.currentWidget() in (self.favorites_page, self.mobile_page)
        self._page_show(self.home)
        if pairing:
            self._navigation()
        self._drop_detail()
        self.table.setFocus()
        if pairing and self._data is None:
            self.refresh()

    def _drop_detail(self):
        self._mobile_clear()
        self.pair_code.clear()
        self.pc_profile.setText("Default")
        self.pc_browser.setCurrentIndex(0)
        self.favorites_info.clear()
        self._pending = self._target = self._original = None
        self._addresses = set()
        self.destination.setToolTip("")
        self.edit_folder.setToolTip("")
        self.summary.populate([], (), "")
        self.version.clear()
        self.version.setToolTip("")
        for field in (self.name, self.address, self.origin, self.edit_heading, self.detail, self.prompt,
                      self.explanation, self.destination, self.edit_folder):
            field.clear()

    def _new(self):
        if self.profile and self.profile != "safari":
            self._edit(self.profile, None)

    def _activate(self):
        row = self._current()
        if not row or row.waiting or self.pages.currentWidget() != self.home:
            return
        if self.view != "compare" or row.change:
            self._inspect()
            return
        # Directly edit the displayed copy. If the source is read-only,
        # a unique browser counterpart is the only editable version.
        if row.profile == "safari" and not row.duplicate:
            other = next((k for k in self._selected_pair if k != "safari"), None)
            profile = self.profiles.get(other)
            if profile:
                key = url_key(row.item["url"])
                peers = [i for i in profile["items"] if url_key(i["url"]) == key]
                if len(peers) == 1:
                    self._edit(other, peers[0])
                    return
        self._edit(row.profile, row.item)

    def _row_menu(self, row):
        menu = Menu(self.c, self.table)

        def run(action):
            # An in-flight snapshot can replace the model while the menu is open.
            if (not self.closed and self.pages.currentWidget() == self.home
                    and not self._writing and self._current() is row):
                action()

        def add(icon, label, callback, tone=""):
            menu.add(icon, label, lambda: run(callback), tone=tone)

        def remove():
            self._review([dict(profile=row.profile, kind="delete", before=row.item, after=None)])

        if row.profile != "safari" and not row.waiting:
            add("bookmark", t("Edit"), lambda: self._edit(row.profile, row.item))
            add("folder", t("Move to…"), lambda: self._edit(row.profile, row.item, move=True))
            add("trash", t("Delete"), remove, "danger")
            menu.addSeparator()
        address = row.item["url"]
        add("file", t("Copy address"), lambda: self._copy_address(address))
        try:
            url = QUrl(web(address), QUrl.StrictMode)
        except ValueError:
            return menu
        if url.isValid() and url.scheme() in ("http", "https") and url.host():
            add("globe", t("Open in browser"), lambda: self._open_url(url))
        return menu

    def _row_key(self, delete):
        """F2 edits and Delete asks to delete the current browser bookmark, as in the row's menu."""
        row = self._current()
        if (row is None or row.profile == "safari" or row.waiting or self.view == "history" or self._writing
                or self.pages.currentWidget() != self.home):
            return
        if delete:
            self._review([dict(profile=row.profile, kind="delete", before=row.item, after=None)])
        else:
            self._edit(row.profile, row.item)

    def _copy_address(self, address):
        QApplication.clipboard().setText(address)
        self.status.setText(t("Address copied."))

    def _open_url(self, url):
        if not QDesktopServices.openUrl(url):
            self.status.setText(t("Could not open this address."))

    def _show_context(self, pos=None):
        if self.view == "history" or self._writing or self.pages.currentWidget() != self.home:
            return
        viewport = self.table.viewport()
        keyboard = pos is None or pos.x() < 0
        index = self.table.currentIndex() if keyboard else self.table.indexAt(pos)
        if not index.isValid():
            return
        self.table.selectRow(index.row())
        if keyboard:
            pos = self.table.visualRect(index).center()
        menu = self._row_menu(self._current())
        if self._context is not None:
            self._context.close()
        self._context = menu

        def closed():
            if self._context is menu:
                self._context = None
            menu.deleteLater()

        menu.aboutToHide.connect(closed)
        menu.popup(viewport.mapToGlobal(pos))

    def _inspect(self):
        row = self._current()
        if row is None or row.waiting:
            return
        if self.view == "history":
            self._backup(row.item)
        elif self.view == "compare" and row.change:
            self._edit(row.change["profile"], None, row)
        elif self.view == "compare" and not row.duplicate:
            other = self.right.currentData() if row.profile == self.left.currentData() else self.left.currentData()
            key = url_key(row.item["url"])
            peer = next((item for item in self.profiles[other]["items"] if url_key(item["url"]) == key), None)
            if peer is not None:
                self._versions(row, other, peer)
            else:
                self._edit(row.profile, row.item)
        else:
            self._edit(row.profile, row.item)

    def _versions(self, row, other, peer):
        # Do not pair or edit ambiguous duplicates. Only exact, unique URL pairs reach here.
        entries = [(row.profile, row.item), (other, peer)]
        rows = [_Row((item["title"] + "\n" + item["url"], _folder(self.profiles[key], item),
                      _name(self.profiles[key])), key, item) for key, item in entries]
        self._preview(t("Matches") if self._show_matches else t("Different versions"),
                      t("Select a browser copy to edit. Safari is read-only."),
                      rows, ("inspect", None), t("Edit selected copy"))
        for i, entry in enumerate(rows):
            if entry.profile != "safari":
                self.changes.selectRow(i)
                break

    def _edit(self, key, item, copy=None, *, move=False):
        if item and (key, item["id"]) in self._previews:
            self.status.setText(t("Waiting for the browser"))
            return
        p = self.profiles[key]
        self._addresses = {url_key(i["url"]) for i in p["items"]} if key != "safari" else set()
        self._addresses.update(self._reserved.get(key, ()))
        self._target, self._original = key, item
        self._pending = None
        self._page_show(self.editor)
        readonly = key == "safari"
        self.edit_heading.setText(t("Safari is read-only") if readonly else t("Edit bookmark") if item
                                  else t("New bookmark"))
        self.origin.setVisible(copy is not None)
        self.origin.setText(t("Copy from {name}", name=_name(self.profiles[copy.profile])) if copy else "")
        _fill(self.destination, [(_place(p), key)], key)
        self.destination.setEnabled(False)
        value = item or (copy.item if copy else {})
        self.name.setText(value.get("title", ""))
        self.address.setText(value.get("url", ""))
        for field in (self.name, self.address):
            field.setReadOnly(readonly)
            field.setCursorPosition(0)
        _fill(self.edit_folder, [(title or p["scope"], folder) for folder, title in p["folders"].items()],
              item["folder"] if item else p["root"])
        self.edit_folder.setEnabled(not readonly)
        self.cancel_edit.setText(t("Back") if readonly else t("Cancel"))
        self.explanation.setText(t("Edit this bookmark in Safari.") if readonly else
                                 t("Changes apply only to the selected browser and folder."))
        self.remove.setVisible(bool(item and not readonly))
        self.save.setVisible(not readonly)
        self._validate()
        if move:
            self.edit_folder.setFocus()
            self.edit_folder.showPopup()
        else:
            self.name.setFocus()

    def _validate(self, *_):
        if self._target is None or self._target == "safari":
            self.save.setEnabled(False)
            return None
        title, url = self.name.text().strip(), self.address.text().strip()
        after = dict(title=title, url=url, folder=self.edit_folder.currentData())
        problem = ""
        try:
            if len(title) > 1024:
                problem = t("The name is too long. Use up to 1,024 characters.")
            text(title[:1024], 1024)
            web(url)
            parsed = QUrl(url, QUrl.StrictMode)
            if not parsed.isValid() or not parsed.host():
                raise ValueError
        except ValueError:
            problem = t("Enter a name and an HTTP or HTTPS address.")
        else:
            key = url_key(url)
            original = self._original
            same_url = original and url_key(original["url"]) == key
            if problem:
                pass
            elif not same_url and key in self._addresses:
                problem = t("The browser already has this address. Check Duplicates.")
            elif after["folder"] not in self.profiles[self._target]["folders"]:
                problem = t("Choose a folder.")
            elif same_url and original["title"] == title and original["folder"] == after["folder"]:
                problem = t("Nothing changed.")
        self.save.setEnabled(not problem)
        self.status.setText(problem if title or url or self._original else "")
        # Keep the action row still when the last validation warning disappears.
        self.status.show()
        return None if problem else after

    def _save(self):
        if self._writing or self.pages.currentWidget() != self.editor:
            return
        after = self._validate()
        if after:
            change = dict(profile=self._target, kind="update" if self._original else "add",
                          before=self._original, after=after)
            self._pending = ("queue", [change])
            self._apply()

    def _delete(self):
        if self._original and self._target != "safari":
            self._review([{"profile": self._target, "kind": "delete", "before": self._original, "after": None}])

    def _preview(self, title, detail, rows, pending=None, action="", danger=False):
        self._page_show(self.confirm)
        self._pending = pending
        self.prompt.setText(title)
        self.detail.setText(detail)
        self.summary.populate(rows, (t("Bookmark"), t("Folder"), t("Profile")), "summary")
        self.changes.setVisible(bool(rows))
        self._review_rest.changeSize(0, 0, QSizePolicy.Minimum, QSizePolicy.Minimum if rows else QSizePolicy.Expanding)
        self.confirm.layout().invalidate()
        self.version.hide()
        self.smart_scope.hide()
        self.pick_restore.hide()
        self.accept_change.setEnabled(True)
        self.accept_change.setVisible(pending is not None)
        self.accept_change.setText(action)
        role = "Danger" if danger else "Primary"
        if danger and pending and pending[0] == "queue":
            role = "Destructive"
        self.accept_change.setObjectName(role)
        self.accept_change.style().unpolish(self.accept_change)
        self.accept_change.style().polish(self.accept_change)
        self.back.setFocus()

    def _version_row(self, key, value, action):
        p = self.profiles.get(key)
        return _Row((value["title"] + "\n" + value["url"],
                     _folder(p, value) if p else "—",
                     action + "\n" + (_name(p) if p else t("Disconnected profile"))), key, value)

    def _review(self, changes=None):
        if changes is None:
            if len(self.model.picks) > MAX_PENDING:
                self.status.setText(t("Choose up to {count} changes at a time.", count=MAX_PENDING))
                return
            changes = [self.model.rows[i].change for i in sorted(self.model.picks)]
        if not changes or any(not change or change["profile"] == "safari" for change in changes):
            return
        rows = []
        for change in changes:
            if change["before"]:
                label = t("Delete") if change["kind"] == "delete" else t("Before")
                rows.append(self._version_row(change["profile"], change["before"], label))
            if change["after"]:
                rows.append(self._version_row(change["profile"], change["after"], _kind(change["kind"])))
        danger = any(change["kind"] == "delete" for change in changes)
        self._preview(t("Delete bookmark?") if danger else t("Review changes"),
                      t("This removes the bookmark from this browser. Its own sync may affect other devices.")
                      if danger else t("Changes wait for the browser to reconnect. Track them in History & undo."),
                      rows, ("queue", changes), t("Delete") if danger else t("Save changes"), danger)

    def _smart_enabled(self):
        pair = self.left.currentData(), self.right.currentData()
        return any(tuple(entry) == pair for entry in self._data["smart"])

    def _left_over(self):
        """New bookmarks Smart Sync didn't copy by itself (too many at once, or not clear enough)."""
        pair = [self.left.currentData(), self.right.currentData()]
        return next((n for a, b, n in self._data.get("waiting", ()) if [a, b] == pair), 0)

    def _smart(self):
        a, b = self.left.currentData(), self.right.currentData()
        if not a or not b or b == "safari" or a == b:
            return
        enable = not self._smart_enabled()
        if a == "safari":
            return self._smart_safari(b, enable)
        self._preview(t("Smart Sync"), t("From {first} to {second}", first=_place(self.profiles[a]),
                                         second=_name(self.profiles[b]) + "  /  " +
                                         self.profiles[b]["folders"][self.profiles[b]["root"]]) + "\n\n" +
                      (t("Automatically copy up to 25 new, unique addresses at a time to the selected folder. No edits or deletions.")
                       if enable else t("Stop copying future bookmarks in this direction.")), [],
                      ("smart", (a, b, enable)), t("Enable") if enable else t("Turn off"))

    def _smart_safari(self, target, enable):
        """From Safari there is a choice: only new links, or also edits and deletions of the links it added."""
        p = self.profiles[target]
        self._preview(t("Smart Sync"), t("From {first} to {second}", first=_place(self.profiles["safari"]),
                                         second=_name(p) + "  /  " + p["folders"][p["root"]]) + "\n\n" +
                      t("Automatically copy up to 25 new, unique addresses at a time to the selected folder.") + "\n\n" +
                      t("Edits and deletions are optional. They only reach links that Smart Sync added and you have "
                        "not changed in the browser. A deletion waits at least 24 hours. If many links disappear at "
                        "once, they stay in the browser. You can undo each change in History & undo."), [],
                      ("smart", (target,)), t("Enable") if enable else t("Save"))
        choices = [(t("New bookmarks only"), "new"), (t("New bookmarks, edits and deletions"), "follow")]
        if not enable:
            choices.append((t("Off"), "off"))
        _fill(self.smart_scope, choices, "new" if self._followed(target) is None else "follow")
        self.smart_scope.show()
        self.smart_scope.setFocus()

    def _followed(self, target):
        """How many links gone from Safari are kept in this browser (many at once); None: not followed."""
        return next((n for key, n in self._data.get("follow", ()) if key == target), None)

    def _undo(self):
        row = self._current()
        if not row:
            return
        cancel = row.item["status"] == "queued"
        if not cancel and not row.item["undoable"]:
            return
        label = t("Cancel change") if cancel else t("Undo")
        self._preview(label, t("The browser may need to reconnect before the change can be verified."),
                      [_Row((row.cells[0], "—", row.cells[1]), row.profile, row.item)],
                      ("cancel" if cancel else "undo", row.item["token"]), label, not cancel)

    def _backup(self, event):
        def ready(backup):
            rows = [self._version_row(event["profile"], backup[k], label)
                    for k, label in (("before", t("Before")), ("after", t("After"))) if backup.get(k)]
            self._preview(t("Backup"), t("These are the stored versions of this change."), rows)
        self._request("backup", (event["token"],), ready)

    def _backups(self):
        versions = [entry for entry in self._data.get("versions", []) if entry["profile"] == self.profile]
        if not versions:
            self.status.setText(t("No backups for this profile yet."))
            return
        self._preview(t("Backups"),
                      t("Choose a saved version of {name}. Skyfold will suggest only missing addresses "
                        "and never replace existing bookmarks.", name=_name(self.profiles[self.profile])),
                      [], ("versions", None), t("Check for missing bookmarks"))
        labels = [(t("{date} · Bookmarks: {count}", date=_date(v["time"]), count=v["count"]), v["token"])
                  for v in versions]
        _fill(self.version, labels)
        self.version.show()
        self.version.setFocus()

    def _missing(self, changes):
        if not changes:
            self._preview(t("Backups"), t("No missing bookmarks available to restore."), [])
            return
        rows = []
        for change in changes:
            if change["profile"] != self.profile or change["kind"] != "add" or change.get("before"):
                self._back()
                return
            row = self._version_row(self.profile, change["after"], t("Add"))
            row.change = change
            rows.append(row)
        self._preview(t("Missing bookmarks"),
                      t("Select missing addresses to restore. Up to {count} at a time. "
                        "Check again after syncing to restore more.", count=MAX_PENDING),
                      rows, ("restore", None), t("Review changes"))
        self.summary.mode = "compare"
        self.pick_restore.show()
        self._restore_selection()

    def _restore_selection(self, *_):
        self.pick_restore.setText(t("Clear selection") if self.summary.picks else t("Select all"))
        self.accept_change.setEnabled(bool(self.summary.picks))

    def _export(self):
        items = [self.model.rows[i].item for i in sorted(self.model.picks)]
        if not items:
            return
        picker = QFileDialog(self, t("Export bookmarks"))
        picker.setAcceptMode(QFileDialog.AcceptSave)
        picker.setDefaultSuffix("html")
        picker.setNameFilter(t("HTML files (*.html)"))
        picker.setOption(QFileDialog.DontConfirmOverwrite, True)
        self._picker = picker
        def selected(path):
            if not self.closed:
                self._request("export", (Path(path), items), lambda _: self.status.setText(t("Bookmarks exported.")))
        picker.fileSelected.connect(selected)
        picker.finished.connect(picker.deleteLater)
        picker.open()


    def _reveal_saved(self, change):
        # An add can be thousands of rows away. Keep filters that still match.
        target, after = change["profile"], change["after"]
        p = self.profiles[target]
        folder = _folder(p, after)
        if self.folder.currentData() not in (None, folder):
            self.folder.setCurrentIndex(0)
        if self.domain.currentData() not in (None, _domain(after["url"])):
            self.domain.setCurrentIndex(0)
        fields = " ".join((after["title"], after["url"], folder, _name(p))).casefold()
        if any(term not in fields for term in self.search.text().casefold().split()):
            self.search.clear()
        self._reveal = (target, url_key(after["url"]))

    def _apply(self):
        if not self._pending or self._writing:
            return
        method, obj = self._pending
        if method == "smart" and len(obj) == 1:
            scope = self.smart_scope.currentData()
            obj = ("safari", obj[0], scope != "off", scope == "follow")
        if method == "versions":
            self._request("missing", (self.version.currentData(),), self._missing)
            return
        if method == "restore":
            self._review([self.summary.rows[i].change for i in sorted(self.summary.picks)])
            return
        if method == "inspect":
            index = self.changes.currentIndex().row()
            if index >= 0:
                row = self.summary.rows[index]
                self._edit(row.profile, row.item)
            return
        def finished(_):
            if method == "queue" and self.pages.currentWidget() == self.editor and self.model.mode == "library":
                self._reveal_saved(obj[0])
            self._back()
            if self.model.picks:
                self.model.toggle_all()
            self.home.setEnabled(False)
            messages = {"queue": t("Waiting for the browser"),
                        "cancel": t("Change cancelled."), "undo": t("Undo queued. Check History & undo."),
                        "smart": t("Smart Sync updated.")}
            self.refresh(messages[method])
        self._request(method, obj if method == "smart" else (obj,), finished)

    def _request(self, method, args, finished):
        if self.closed or self._writing:
            return
        keep_nav_focus = args == ("status",) and self.nav.hasFocus() and self.split.sizes()[0] > 0
        self._generation += 1
        self._writing = True
        self.pages.setEnabled(False)
        self._sync_navigation()
        self.status.setText(t("Working…"))
        api, profiles = self.api, self.profiles
        # One edited bookmark is checked against the stored version on its own (store.enqueue): something
        # else changing in a browser is no reason to refuse it, or to lose what was typed.
        editing = method == "queue" and self.pages.currentWidget() == self.editor
        only = {change["profile"] for change in args[0]} | {self.left.currentData(), self.right.currentData()} \
            if method == "queue" else None  # (a copy was reviewed against its source as well)

        def worker():
            # Do not forward exception strings to the generic worker: they may contain URLs.
            try:
                if method == "queue" and not editing or (method == "smart" and args[2]):
                    fresh = {p["id"]: p for p in api.snapshot()["profiles"]}
                    for key, old in profiles.items():
                        if only is not None and key not in only:
                            continue
                        if key not in fresh or any(old.get(k) != fresh[key].get(k)
                                                   for k in ("root", "scope", "folders", "items", "stamps")):
                            return False, None
                return True, getattr(api, method)(*args)
            except Stale:
                return False, "stale"
            except Exception:
                return False, None

        def done(result):
            if not isValid(self) or self.closed:
                return
            self._writing = False
            self._write_task = None
            self.pages.setEnabled(True)
            self._sync_navigation()
            if result[0]:
                finished(result[1])
            elif method in ("favorites", "mobile_import"):
                finished(None)
            elif editing:
                self.status.setText(t("Could not save. Your text is still here. Try again.")
                                    if result[1] != "stale" else t("Not saved: this bookmark or folder changed in the browser. Your text is "
                                      "still here. Copy it, then go back and open the bookmark again."))
                self.status.show()
                self.name.setFocus()
            else:
                self._back()
                self.refresh(t("Could not apply this change. Refresh and check the browser before retrying.")
                             if method != "export" else t("Export failed. Choose a new HTML file."))
            if keep_nav_focus and self.split.sizes()[0]:
                self.nav.setFocus(Qt.OtherFocusReason)
        self._write_task = run_async(worker, done, lambda _: done((False, None)))

    def _poll(self):
        # Never disturb a decision or a batch selection while a user is working.
        # Nobody is looking at a minimised or hidden window: skip the work until it is shown again.
        if (self.closed or self._reading or self._context is not None or not self.isVisible()
                or self.isMinimized() or self.model.picks or self.pages.currentWidget() != self.home):
            return
        if not any(
                w.view().isVisible() for w in (self.folder, self.domain, self.left, self.right)):
            self.refresh(self.status.text())

    def refresh(self, message=""):
        if self.closed or self.pages.currentWidget() != self.home or self._writing:
            return
        if self._reading:
            self._again = message
            return
        self._reading = True
        self._again = None
        self.reload.setEnabled(False)
        generation, api = self._generation, self.api

        def read():
            try:
                return api.snapshot()
            except PermissionError:
                return False
            except Exception:
                return None

        def done(data):
            if not isValid(self) or self.closed:
                return
            self._read_task = None
            self._reading = False
            if data is False:
                self.clear()
                return
            self.reload.setEnabled(True)
            if generation == self._generation:
                self.home.setEnabled(True)
                self.search_field.setEnabled(True)
                if data is None:
                    self.status.setText(t("Could not load bookmarks. Refresh to try again."))
                    if self._data is None:
                        self.empty.setText(self.status.text())
                        self.table.hide()
                else:
                    if self._data != data:
                        self.status.setText(self._check_receipts(data, message))
                        first = self._data is None
                        rebuild = first or _contents(self._data) != _contents(data)
                        self._data = data
                        self.profiles = _profiles(data)
                        if first and not self._view_chosen:
                            self.view = "compare" if len(self.profiles) > 1 else "all"
                        if self.profile not in self.profiles:
                            self.profile = None
                            if self.view == "profile":
                                self.view = "all"
                        if rebuild:
                            self.totals.clear()
                            self._navigation()
                            self._filters()
                            self._populate()
                        elif self.view == "compare":
                            self._profile_icons()
                        elif self.profile:
                            p = self.profiles[self.profile]
                            self.hint.setText(t("{folder} · Last snapshot {date}", folder=p["scope"],
                                                date=_date(p["updated"])))
                    elif message:
                        self._reveal = None
                        self.status.setText(message)
            if self._again is not None:
                self.refresh(self._again)
        self._read_task = run_async(read, done, lambda _: done(None))

    def apply_palette(self, palette):
        if self.closed:
            return
        c = self.c = palette
        self._icons.clear()
        self.down_icon = glyph("down", c["muted"], D.METRIC["glyph"])
        self.arrow_icon = glyph("chevron", c["accent_fg"])
        self.inspect_icon = glyph("info", c["muted"])
        self.title_bar.apply_palette(c)
        self.search_field.apply_palette(c)
        self.bookmark_icon = glyph("bookmark", theme.service_color(c, "bookmark") or c["accent_fg"])
        self.menu.setIcon(glyph("layout", c["text"]))
        self.reload.setIcon(glyph("sync", c["text"]))
        self.swap.setIcon(glyph("swap", c["text"]))
        self.check_colors = theme.action_pair(c, "primary")
        tint = theme.selection_tint(c)
        selection = f"rgba{tint.getRgb()}"
        self.setStyleSheet(self.frame_style() + (
            ("" if self.glass else f"SoftCard#LibraryPane {{ qproperty-fill:{c['bg']}; }}")
            + theme.action_style(c, "QPushButton#Destructive", "destructive")
            + f"QPushButton#ToggleNavigation {{ padding:0; background:transparent; border:none; }}"
            f"QPushButton#ToggleNavigation:hover {{ background:{c['hover']}; }}"
            f"QPushButton#ToggleNavigation:focus {{ border:{D.METRIC['hairline']}px solid {c['focus_ring']}; }}"
            f"QPushButton#BookmarkTab {{ background:transparent; color:{c['muted']}; border:none;"
            f" border-radius:0; padding:0 {D.SPACE['xs']}px; border-bottom:{D.METRIC['marker']}px solid transparent; }}"
            f"QPushButton#BookmarkTab:checked {{ color:{c['text']};border-bottom-color:{c['accent_fg']}; }}"
            f"QPushButton#BookmarkTab:hover {{ color:{c['accent_fg']}; }}"
            f"QPushButton#BookmarkTab:focus {{ border:{D.METRIC['hairline']}px solid {c['focus_ring']}; }}"
            f"QPushButton#DeviceCheck:checked {{ background:{selection};color:{c['text']};"
            f" border:{D.METRIC['hairline']}px solid {c['accent_fg']}; }}"
            f"QPushButton#DeviceCheck:focus {{ border:{D.STROKE['focus']}px solid {c['focus_ring']}; }}"
            f"QListWidget#MobileLinks::item {{ padding:{D.SPACE['s']}px;"
            f" border-left:{D.METRIC['marker']}px solid transparent; }}"
            f"QListWidget#MobileLinks::item:hover {{ background:{c['hover']}; }}"
            f"QListWidget#MobileLinks::item:selected {{ background:{selection};color:{c['text']};"
            f" border-left:{D.METRIC['marker']}px solid {c['accent_fg']}; }}"
            f"QListWidget#OrganizerNav::item {{ padding:{D.SPACE['s']}px;"
            f" border-radius:{D.RADIUS['control']}px; border:none; }}"
            f"QListWidget#OrganizerNav::item:hover,QTableView::item:hover {{ background:{c['hover']}; }}"
            f"QListWidget#OrganizerNav::item:selected {{"
            f" background:{selection};color:{c['text']}; }}"
            f"QListWidget#OrganizerNav::item {{ border-left:{D.METRIC['marker']}px solid transparent; }}"
            f"QPushButton#Destructive:focus {{ border:{D.STROKE['focus']}px solid {c['focus_ring']}; }}"
            f"QListWidget#OrganizerNav::item:selected:focus,QTableView::item:selected:focus {{"
            f" border:{D.METRIC['hairline']}px solid {c['focus_ring']}; }}"
            f"QTableView {{ border:none;background:transparent;selection-background-color:{selection};font-size:{D.PT['label']}pt; }}"
            f"QTableView::item:selected {{ background:transparent;color:{c['text']}; }}"
            f"QTableView::item {{ padding:{D.SPACE['s']}px;"
            f" border-bottom:{D.METRIC['hairline']}px solid {c['border']}; }}"
            f"QHeaderView,QHeaderView::section {{ background:transparent; border:none; }}"
            f"QHeaderView::section {{ color:{c['muted']};font-size:{D.PT['caption']}pt;"
            f" font-weight:600;padding:{D.SPACE['s']}px; }}"
        ))
        self._device_icons()
        self._navigation()
        self._profile_icons()
        if self.glass and self.isVisible():
            self._material()

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        if self.title_bar is None or self.closed:
            return
        width = min(D.METRIC["prompt"], self.width() - 2 * D.METRIC["long_field"])
        self.search_field.setFixedWidth(max(D.METRIC["action"], width))
        self.search_field.move((self.width() - self.search_field.width()) // 2,
                               (self.title_bar.height() - self.search_field.height()) // 2)
        # Leave the comparison enough room for both source and destination names.
        narrow = self.width() < D.WINDOW["activity"][0] + D.WINDOW["notes_split"][0]
        if narrow and not getattr(self, "_narrow", False):
            self._restore_sidebar = bool(self.split.sizes()[0])
            self.split.setSizes([0, self.width()])
        elif not narrow and getattr(self, "_narrow", False) and self._restore_sidebar:
            self.split.setSizes(D.WINDOW["notes_split"])
        self._narrow = narrow
        compact = self.height() < D.METRIC["dialog"] or narrow
        if getattr(self, "_compact", None) != compact:
            self._compact = compact
            if self.view == "compare":
                self.heading.setText(t("Compare") if compact else t("Compare bookmarks"))
                self.hint.setVisible(not compact or self._data is not None and self._smart_enabled()
                                     and bool(self._left_over()))
            elif self.view == "history":
                QTimer.singleShot(0, self, self._populate)
            margins = (D.SPACE["s"],) * 4 if compact else (
                D.SPACE["xl"], D.SPACE["l"], D.SPACE["xl"], D.SPACE["m"])
            self.pages.parentWidget().layout().setContentsMargins(*margins)
            self.home.layout().setSpacing(D.SPACE["xs" if compact else "s"])
            height = D.METRIC["xxl" if compact else "preview"]
            for box in (self.left, self.right):
                box.setStyleSheet(f"QComboBox#BrowserSource {{min-height:{height}px;max-height:{height}px;}}")
        self.table.horizontalHeader().setVisible(self.height() >= D.METRIC["short_dialog"])
        self.table.verticalHeader().setDefaultSectionSize(D.METRIC["setting_row" if compact else "menu_text"])

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if getattr(self, "_narrow", False):
            self.split.setSizes([0, self.width()])

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() in (Qt.Key_Escape, Qt.Key_Back) or (
                event.key() == Qt.Key_Left and event.modifiers() == Qt.AltModifier):
            if self.pages.currentWidget() != self.home:
                self._back()
                return
            if self.search.text():
                self.search.clear()
                return
        super().keyPressEvent(event)

    def _forget(self):
        if self.closed:
            return
        self.closed = True
        self.poll.stop()
        if self._context is not None:
            self._context.close()
        self._previews.clear()
        self._reserved.clear()
        self._adds.clear()
        self._failed_rows.clear()
        self._reveal = None
        self._debounce.stop()
        self._generation += 1
        picker = getattr(self, "_picker", None)
        if picker is not None and isValid(picker):
            picker.reject()
        self._drop_detail()
        self.model.populate([], (), "")
        self.profiles.clear()
        self.totals.clear()
        self._selected_pair = (None, None)
        self._data = self.api = self.profile = None
        for control in (self.nav, self.left, self.right, self.folder, self.domain, self.search,
                        self.hint, self.heading, self.status):
            with QSignalBlocker(control):
                control.clear()
                control.setToolTip("")

    def reject(self):
        self._forget()
        super().reject()

    def closeEvent(self, event):  # noqa: N802
        self._forget()
        super().closeEvent(event)

    def clear(self):
        self._forget()
        self.close()
