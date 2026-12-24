"""Offline checks for shared Windows chrome, choice lists and profile identity."""
import pytest
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from skyfold.ui import dialogs, menus, theme, window_chrome as wc
from tests.test_bookmarks_window import Demo, _wait, bw

MODES = ("light", "dark", "oled", "stealth", "oled_stealth")
SCALES = (1, 1.25, 1.5, 1.75, 2)


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("scale", SCALES)
@pytest.mark.parametrize("kind", ["min", "max", "restore", "close"])
def test_ink_has_clearance_on_all_edges(app, kind, scale):
    owner = QWidget()
    button = wc.CaptionButton(kind, owner)
    try:
        for width in (wc.BUTTON_WIDTH, wc.TITLE_HEIGHT):
            button.setFixedSize(width, wc.TITLE_HEIGHT)
            canvas = QImage(round(width * scale), round(button.height() * scale), QImage.Format_ARGB32_Premultiplied)
            canvas.setDevicePixelRatio(scale)
            canvas.fill(Qt.transparent)
            painter = QPainter(canvas)
            button._draw_sign(painter, QColor(Qt.white))
            painter.end()
            points = [(x, y) for y in range(canvas.height()) for x in range(canvas.width())
                      if canvas.pixelColor(x, y).alpha()]
            assert points
            for axis, span in enumerate((canvas.width(), canvas.height())):
                occupied = [pt[axis] for pt in points]
                gap = (span - wc.TILE * scale) / 2 + scale
                assert min(occupied) >= gap and max(occupied) < span - gap
                assert abs(min(occupied) + max(occupied) + 1 - span) <= 2
    finally:
        owner.deleteLater()


@pytest.mark.parametrize("scale", SCALES)
def test_popup_uses_anchor_monitor_and_flips_at_taskbar(scale):
    work = QRect(-round(1366/scale), -40, round(1366/scale), round(730/scale))
    for pos in (work.topLeft(), work.topRight(), work.bottomLeft(), work.bottomRight(), work.center()):
        anchor = QRect(pos, QSize(172, 32))
        anchor.moveCenter(pos)
        for wanted in (QSize(310, 135), QSize(3000, 2200)):
            popup = menus.popup_bounds(anchor, wanted, work)
            assert work.contains(popup)
            assert not popup.intersects(anchor)
            assert popup.width() >= anchor.width()


@pytest.mark.parametrize("mode", MODES)
def test_popup_has_own_surface_current_item_and_whole_visible_rows(app, mode):
    host = QWidget()
    host.c = theme.palette(mode)
    host.setStyleSheet("QAbstractScrollArea, QAbstractScrollArea > QWidget { background:transparent; border:none }")
    box = dialogs.Combo(host)
    box.addItems([f"Folder {i} " + "long word " * 18 for i in range(48)])
    box.model().item(2).setEnabled(False)
    box.setCurrentIndex(35)
    host.show()
    try:
        box.showPopup()
        app.processEvents()
        view = box.view()
        popup = view.window()
        assert popup.isVisible()
        assert popup.screen().availableGeometry().contains(popup.geometry())
        assert view.viewport().height() % menus.ROW == 0
        rect = view.visualRect(box.model().index(35, 0))
        assert rect.height() == menus.ROW and view.viewport().rect().contains(rect)
        assert view.horizontalScrollBar().maximum() == 0
        img = popup.grab().toImage()
        assert img.pixelColor(img.width()//2, img.height()//2).alpha() == 255
        QTest.keyClick(view, Qt.Key_Escape)
        assert box.currentIndex() == 35
    finally:
        box.hidePopup()
        host.close()
        host.deleteLater()


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("same_label", [False, True])
def test_compare_select_swap_and_disconnection(app, mode, same_label):
    api = Demo()
    if same_label:
        api.profiles[2]["browser"] = "Edge"
    win = bw.BookmarksWindow(organizer=api, palette=theme.palette(mode))
    win.show()
    try:
        _wait(win)
        left, right = win.left, win.right
        assert left.itemText(1) != left.itemText(2)
        assert (left.currentData(), right.currentData()) == ("safari", "edge")
        left.showPopup()
        app.processEvents()
        view = left.view()
        rect = view.visualRect(left.model().index(2, 0))
        QTest.qWait(5)
        QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=rect.center())
        app.processEvents()
        assert (left.currentData(), right.currentData()) == ("other", "edge")
        left.showPopup()
        app.processEvents()
        QTest.keyClick(left.view(), Qt.Key_Up)
        QTest.keyClick(left.view(), Qt.Key_Return)
        app.processEvents()
        assert (left.currentData(), right.currentData()) == ("edge", "other")
        win.swap.click()
        assert (left.currentData(), right.currentData()) == ("other", "edge")
        right.setCurrentIndex(2)
        assert (left.currentData(), right.currentData()) == ("edge", "other")
        api.profiles.reverse()
        win.refresh()
        _wait(win)
        assert (left.currentData(), right.currentData()) == ("edge", "other")
        right.showPopup()
        api.profiles.pop(0)
        win.refresh()
        _wait(win)
        assert not right.view().isVisible()
        assert left.currentData() == "edge" and right.currentIndex() == -1
        assert not win.smart.isEnabled() and not win.swap.isEnabled() and not win.review.isEnabled()
        right.setCurrentIndex(right.findData("safari"))
        assert win.swap.isEnabled() and not win.smart.isEnabled()
        assert not api.actions
    finally:
        win.clear()
        app.processEvents()


@pytest.mark.parametrize("mode", MODES)
def test_a_dropdown_has_one_rounded_edge_and_no_line_under_the_field(app, mode):
    host = QWidget()
    host.c = theme.palette(mode)
    host.setStyleSheet(theme.stylesheet(host.c) + theme.focus_rules(host.c))
    box = dialogs.Combo(host)
    box.addItems(["Skyfold cards", "Windows notifications", "Important only"])
    box.resize(200, box.height())
    host.show()
    try:
        QTest.mouseClick(box, Qt.LeftButton)
        app.processEvents()
        popup = box.view().window()
        margins = popup.contentsMargins()
        assert popup.frameWidth() == 0 and margins.left() == margins.top() == 0
        shot = QImage(popup.size(), QImage.Format_ARGB32)
        shot.fill(Qt.transparent)
        popup.render(shot)
        assert shot.pixelColor(0, 0).alpha() < 40  # (the corner outside the rounded edge stays clear)
        box.hidePopup()
        app.processEvents()
        assert not box.focus_shown()
        middle, foot = box.width() // 2, box.height() - 2
        field = box.grab().toImage()
        assert field.pixelColor(middle, foot) == field.pixelColor(middle, 3)  # (its own fill, no line)
        QTest.keyClick(box, Qt.Key_Down)  # the keyboard still gets a clear ring
        app.processEvents()
        if box.hasFocus():
            assert box.focus_shown()
    finally:
        host.close()
        host.deleteLater()
