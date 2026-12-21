"""Exercise the actual selection painters on dummy data, including a simulated contrast theme."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QStandardItemModel
from PySide6.QtWidgets import QListWidget, QStyle, QStyleOptionViewItem, QWidget

from skyfold.ui import activity_window as activity, notes_window as notes, photos_window as photos, theme
from tests.test_photos_window import qapp  # noqa: F401


def _paint(delegate, index, state, size=(350, 46)):
    img = QImage(*size, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    opt = QStyleOptionViewItem()
    opt.rect = img.rect()
    opt.state = state
    painter = QPainter(img)
    try:
        delegate.paint(painter, opt, index)
    finally:
        painter.end()
    return img


@pytest.mark.parametrize("mode", ["light", "dark", "oled", "stealth", "oled_stealth", "contrast"])
def test_library_selection_has_a_quiet_fill_and_solid_marker(qapp, mode, monkeypatch):
    win = QWidget()
    c = win.c = theme.palette("dark" if mode == "contrast" else mode)
    win._ui = photos._tokens(c, False)
    win.folders = QListWidget(win)
    win.folders.resize(350, 46)
    win.folders.viewport().resize(350, 46)
    hc = win._contrast = (dict(window=QColor("black"), text=QColor("white"),
                               high=QColor("yellow"), high_text=QColor("black")) if mode == "contrast" else None)
    monkeypatch.setattr(notes, "contrast_colors", lambda: hc)
    model = QStandardItemModel(1, 1)
    idx = model.index(0, 0)
    model.setData(idx, "Work", Qt.DisplayRole)
    model.setData(idx, "work", Qt.UserRole)
    win.row_by_id = {"work": SimpleNamespace(title="Work", modified="", locked=False)}
    win.notes = win.folders
    win._terms = lambda: ()
    for delegate, x in ((photos.SideDelegate(win), 1), (notes._FolderDelegate(win), 1),
                        (notes._NoteDelegate(win), 1), (activity._Rows(win), 15)):
        if isinstance(delegate, activity._Rows):
            entry = activity.Entry(1, "", "download", "Work", "", "notes", "", 1)
            model.setData(idx, ("entry", (entry, True, True, True)), activity.ROLE)
        selected = _paint(delegate, idx, QStyle.State_Selected)
        hover = _paint(delegate, idx, QStyle.State_MouseOver)
        both = _paint(delegate, idx, QStyle.State_Selected | QStyle.State_MouseOver)
        ink = hc["high_text"] if hc else QColor(c["accent_fg"])
        assert selected.pixelColor(x, 22) == both.pixelColor(x, 22) == ink
        assert hover.pixelColor(x, 22) != ink
        bg = selected.pixelColor(180, 12)
        if hc:
            assert bg == hc["high"]
        else:
            # Activity additionally paints its translucent group card beneath the row.
            tint = theme.selection_tint(c)
            assert tint.alpha() <= bg.alpha() < 100
            assert bg != hover.pixelColor(180, 12) and bg != both.pixelColor(180, 12)


@pytest.mark.parametrize("mode", ["light", "dark", "oled", "stealth", "oled_stealth"])
def test_quiet_check_marks_stay_opaque_on_photos_and_readable_at_double_scale(qapp, mode, monkeypatch):
    monkeypatch.setattr(notes, "contrast_colors", lambda: None)
    c = theme.palette(mode)
    fill, ink = map(QColor, theme.action_pair(c, "primary"))
    done = notes._check_box(c, True, 2)
    assert done.pixelColor(18, 8) == fill
    assert notes._check_box(c, False, 2).pixelColor(18, 8).alpha() == 0
    assert done.pixelColor(15, 23) == ink
    win = QWidget()
    win.c, win.tile, win.selecting = c, 96, True
    win._check_fill, win._check_ink = fill, ink
    win.grid = QListWidget(win)
    win.grid.viewport().resize(96, 96)
    model = QStandardItemModel(1, 1)
    idx = model.index(0, 0)
    model.setData(idx, SimpleNamespace(is_video=False, favorite=False, live=False), photos.ITEM)
    for backdrop in (Qt.white, Qt.black):
        pm = QPixmap(96, 96)
        pm.fill(backdrop)
        win.thumbs = SimpleNamespace(get=lambda *_: pm)
        selected = _paint(photos.TileDelegate(win), idx, QStyle.State_Selected, (96, 96))
        assert selected.pixelColor(80, 75) == fill
        assert selected.pixelColor(78, 83) == ink
