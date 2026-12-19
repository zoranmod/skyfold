"""Everything that opens from the tray icon opens by one rule (ui/placement.py): centred on the click,
above it, inside the work area of the click's screen with 10 px to every edge. The panel (left click)
and the menu (right click) use the same function and the same point. And the tray menu in the panel's
design: a header, tinted tiles, a quiet Quit; still a QMenu for the keyboard and screen readers.
Made-up data only."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidgetAction

from skyfold.ui import flyout, menus, placement, theme
from skyfold.ui.menus import Menu
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401
from tests.test_toasts import controller  # noqa: F401

GAP = placement.GAP
PANEL = QSize(376, 700)
MENU = QSize(248, 436)


def _rect(size: QSize, click: QPoint, avail: QRect) -> QRect:
    return QRect(placement.place(size, click, avail), size)


def _gaps(r: QRect, avail: QRect) -> tuple[int, int, int, int]:
    """left, top, right, bottom: the room between the window and the work area's edges."""
    return (r.x() - avail.x(), r.y() - avail.y(), avail.x() + avail.width() - r.x() - r.width(),
            avail.y() + avail.height() - r.y() - r.height())


# the rule ----------------------------------------------------------------------------------------
def test_the_gap_is_ten_logical_pixels():
    assert GAP == 10


@pytest.mark.parametrize("size", [PANEL, MENU])
def test_bottom_taskbar_centred_on_the_click_and_ten_above_the_taskbar(size):
    avail = QRect(0, 0, 1920, 1032)  # 1920x1080 with a 48 px taskbar at the bottom
    click = QPoint(1700, 1056)  # on the taskbar
    r = _rect(size, click, avail)
    assert r.x() == click.x() - size.width() // 2  # centred on the click
    assert _gaps(r, avail)[3] == GAP  # 10 px above the taskbar: never on or under it
    assert r.y() + r.height() <= click.y()  # above the click


@pytest.mark.parametrize("size", [PANEL, MENU])
def test_near_a_side_it_stops_ten_from_the_edge(size):
    avail = QRect(0, 0, 1920, 1032)
    right = _rect(size, QPoint(1915, 1056), avail)
    left = _rect(size, QPoint(4, 1056), avail)
    assert _gaps(right, avail)[2] == GAP and _gaps(right, avail)[3] == GAP
    assert _gaps(left, avail)[0] == GAP and _gaps(left, avail)[3] == GAP


def test_top_taskbar():
    avail = QRect(0, 48, 1920, 1032)
    r = _rect(MENU, QPoint(1700, 20), avail)
    assert r.x() == 1700 - MENU.width() // 2 and _gaps(r, avail)[1] == GAP


def test_left_and_right_taskbars():
    left = QRect(64, 0, 1856, 1080)
    r = _rect(MENU, QPoint(30, 900), left)  # the click is on the taskbar, left of the work area
    assert _gaps(r, left)[0] == GAP and r.y() + r.height() == 900  # beside the taskbar, above the click
    right = QRect(0, 0, 1856, 1080)
    r = _rect(MENU, QPoint(1890, 1075), right)
    assert _gaps(r, right)[2] == GAP and _gaps(r, right)[3] == GAP
    r = _rect(MENU, QPoint(1890, 200), right)  # too high for "above the click": 10 px from the top
    assert _gaps(r, right)[1] == GAP


def test_a_click_inside_the_work_area_opens_above_it():
    """(The overflow corner of hidden icons is inside the work area.)"""
    avail = QRect(0, 0, 1920, 1032)
    r = _rect(MENU, QPoint(1500, 980), avail)
    assert r.x() == 1500 - MENU.width() // 2 and r.y() + r.height() == 980


def test_a_second_monitor_at_negative_coordinates():
    avail = QRect(-2560, -300, 2560, 1392)  # left of and higher than the primary one, taskbar at the bottom
    click = QPoint(-200, 1116)
    r = _rect(PANEL, click, avail)
    assert r.x() == click.x() - PANEL.width() // 2 and _gaps(r, avail)[3] == GAP
    edge = _rect(PANEL, QPoint(-2558, 1116), avail)
    assert _gaps(edge, avail)[0] == GAP and avail.contains(edge)
    other = _rect(PANEL, QPoint(-3, 1116), avail)  # at the border with the primary screen: stays on its own
    assert _gaps(other, avail)[2] == GAP and avail.contains(other)


def test_a_work_area_smaller_than_the_window_and_its_gaps_drops_the_gap():
    avail = QRect(0, 0, 390, 712)  # 376 x 700 fits, but not with 10 px on both sides
    r = _rect(PANEL, QPoint(380, 730), avail)
    assert avail.contains(r)  # no edge is cut off
    assert _gaps(r, avail)[2] == 0 and _gaps(r, avail)[3] == 0  # (the gap went on both axes)
    tall = QRect(0, 0, 1920, 712)  # only one axis is short: the other keeps its gap
    r = _rect(PANEL, QPoint(1915, 730), tall)
    assert _gaps(r, tall)[2] == GAP and _gaps(r, tall)[3] == 0
    exact = _rect(QSize(300, 400), QPoint(150, 500), QRect(0, 0, 300, 400))
    assert exact == QRect(0, 0, 300, 400)


def test_the_click_point_falls_back_to_the_tray_icon_then_the_bottom_right_corner(qapp):  # noqa: F811
    assert placement.click_point(QPoint(7, 9)) == QPoint(7, 9)
    assert placement.click_point(QRect(100, 200, 24, 24)) == QRect(100, 200, 24, 24).center()
    avail = QGuiApplication.primaryScreen().availableGeometry()
    corner = QPoint(avail.x() + avail.width(), avail.y() + avail.height())
    for nothing in (None, QRect(), QRect(0, 0, 0, 0)):
        assert placement.click_point(nothing) == corner
    r = _rect(MENU, corner, avail)
    assert _gaps(r, avail)[2:] == (GAP, GAP)  # the same gap there
    assert placement.screen_at(QPoint(-99999, -99999)) is QGuiApplication.primaryScreen()
    assert placement.screen_at(None) is QGuiApplication.primaryScreen()


# the panel ---------------------------------------------------------------------------------------
class _Screen:
    def __init__(self, full: QRect, avail: QRect) -> None:
        self._full, self._avail = full, avail

    def geometry(self):
        return self._full

    def availableGeometry(self):  # noqa: N802
        return self._avail


@pytest.fixture
def panel(qapp):  # noqa: F811
    before = qapp.styleSheet()
    c = theme.palette("dark")
    qapp.setStyleSheet(theme.stylesheet(c))
    f = flyout.Flyout(c)
    f.set_stats({"photos": 1284, "videos": 12, "bytes": 10**9, "last_sync": "2026-11-28T08:00:00+00:00",
                 "drive_enabled": True, "notes_enabled": True})
    yield f
    f.close()
    f.deleteLater()
    qapp.processEvents()
    qapp.setStyleSheet(before)


def test_the_panel_is_placed_by_the_shared_function(qapp, panel, monkeypatch):  # noqa: F811
    screen = _Screen(QRect(0, 0, 1920, 1080), QRect(0, 0, 1920, 1032))
    panel._screen = lambda: screen
    calls = []
    real = placement.place

    def spy(size, click, avail):
        calls.append((QSize(size), QPoint(click), QRect(avail)))
        return real(size, click, avail)

    monkeypatch.setattr(placement, "place", spy)
    click = QPoint(1700, 1056)
    panel.show_at(click)
    qapp.processEvents()
    assert calls and all(c[1] == click and c[2] == screen.availableGeometry() for c in calls)
    g = panel.geometry()
    assert g.topLeft() == real(panel.size(), click, screen.availableGeometry())
    assert g.x() + g.width() // 2 == click.x()  # centred on the click, not on the icon's rectangle
    assert 1032 - (g.y() + g.height()) == GAP  # 10 px above the taskbar (it was 12)


def test_the_panel_without_a_click_uses_the_tray_icon_then_the_corner(qapp, panel):  # noqa: F811
    screen = _Screen(QRect(0, 0, 1920, 1080), QRect(0, 0, 1920, 1032))
    panel._screen = lambda: screen
    icon = QRect(1500, 1044, 24, 24)
    panel.show_at(icon)  # the menu's "Show", a notification, start-up
    qapp.processEvents()
    g = panel.geometry()
    assert g.x() + g.width() // 2 == icon.center().x() and 1032 - (g.y() + g.height()) == GAP
    panel.hide()
    for nothing in (None, QRect()):
        panel.show_at(nothing)
        qapp.processEvents()
        g = panel.geometry()
        assert (1920 - g.x() - g.width(), 1032 - g.y() - g.height()) == (GAP, GAP)
        panel.hide()


def test_the_panel_is_sized_for_the_screen_of_the_click(qapp, panel, monkeypatch):  # noqa: F811
    """Its width and height limits come from the screen the click is on (not the primary one, and not
    the one the window was on last)."""
    small = _Screen(QRect(-800, 0, 800, 480), QRect(-800, 0, 800, 440))
    asked = []
    monkeypatch.setattr(placement, "screen_at", lambda p: asked.append(QPoint(p)) or small)
    click = QPoint(-400, 460)
    panel.show_at(click)
    qapp.processEvents()
    assert asked and all(p == click for p in asked)
    assert panel._limit() == 440 - 2 * GAP and panel.height() <= 440 - 2 * GAP
    g = panel.geometry()
    assert g.x() + g.width() // 2 == click.x() and 440 - (g.y() + g.height()) == GAP
    assert small.availableGeometry().contains(g)


# the tray menu -----------------------------------------------------------------------------------
def _tray_menu(c=theme.DARK) -> tuple[Menu, dict]:
    m = Menu(c, tray=True)
    acts = {"status": m.header("Skyfold", "Everything is in sync")}
    m.addSeparator()
    for name, text in (("window", "Show"), ("sync", "Sync now"), ("pause", "Pause")):
        acts[text] = m.add(name, text)
    m.addSeparator()
    for name, text in (("photo", "Photos"), ("note", "Notes"), ("pin", "Find My devices…")):
        acts[text] = m.add(name, text)
    m.addSeparator()
    acts["Quit"] = m.add("power", "Quit", tone="danger")
    return m, acts


def test_the_tray_menu_is_placed_by_the_shared_function_once_its_size_is_known(qapp, monkeypatch):  # noqa: F811
    avail = QGuiApplication.primaryScreen().availableGeometry()
    click = QPoint(avail.x() + avail.width() // 2, avail.y() + avail.height() - 4)
    sizes = []
    real = placement.place_at_click
    monkeypatch.setattr(placement, "place_at_click", lambda size, at, screen=None: sizes.append(QSize(size)) or real(size, at))
    m, _acts = _tray_menu()
    m.click = lambda: QPoint(click)
    m.popup(click)  # (as Qt does for a right click: at the pointer, the menu's corner there)
    qapp.processEvents()
    try:
        assert m.placed_at == click and sizes == [m.size()]  # measured first, then placed
        g = m.geometry()
        assert g.topLeft() == placement.place(m.size(), click, avail)
        assert g.x() + g.width() // 2 == click.x()
        assert avail.y() + avail.height() - (g.y() + g.height()) == GAP
    finally:
        m.close()


def test_left_and_right_click_open_in_the_same_place(qapp, panel):  # noqa: F811
    """The same point gives the panel and the menu the same centre and the same bottom edge."""
    avail = QGuiApplication.primaryScreen().availableGeometry()
    same = _Screen(QGuiApplication.primaryScreen().geometry(), avail)  # (the menu's screen, for the panel)
    panel._screen = lambda: same
    click = QPoint(avail.x() + avail.width() // 2 + 40, avail.y() + avail.height() - 2)
    panel.show_at(click)
    qapp.processEvents()
    p = panel.geometry()
    panel.hide()
    m, _acts = _tray_menu()
    m.click = lambda: QPoint(click)
    m.popup(click)
    qapp.processEvents()
    try:
        g = m.geometry()
        assert g.x() + g.width() // 2 == p.x() + p.width() // 2 == click.x()
        assert g.y() + g.height() == p.y() + p.height() == avail.y() + avail.height() - GAP
    finally:
        m.close()


def test_only_the_tray_menu_gets_the_rule(qapp):  # noqa: F811
    """The panel's "More" menu keeps opening where it is asked to (at its button)."""
    m = Menu(theme.DARK)
    m.add("globe", "Open iCloud.com")
    m.click = lambda: QPoint(700, 590)
    m.popup(QPoint(20, 30))
    qapp.processEvents()
    try:
        assert m.pos() == QPoint(20, 30) and m.placed_at is None
    finally:
        m.close()


def test_the_controller_gives_both_the_click_point(controller, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QSystemTrayIcon

    from skyfold import app as app_mod

    ctl, _calls = controller
    assert isinstance(ctl.menu, Menu) and ctl.menu.tray and ctl.tray.contextMenu() is ctl.menu
    assert ctl.menu.click == placement.cursor  # the pointer, as for the panel
    monkeypatch.setattr(app_mod.QCursor, "pos", staticmethod(lambda: QPoint(321, 599)))
    seen = []
    monkeypatch.setattr(ctl.flyout, "toggle", lambda anchor: seen.append(anchor))
    ctl._on_tray(QSystemTrayIcon.Trigger)
    assert seen == [QPoint(321, 599)]


def test_a_keyboard_activation_opens_at_the_icon(controller, monkeypatch):  # noqa: F811
    """Win+B then Enter: the pointer may be anywhere, so the panel opens at the tray icon."""
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QSystemTrayIcon

    from skyfold import app as app_mod

    ctl, _calls = controller
    icon = QRect(1700, 1130, 24, 24)
    monkeypatch.setattr(ctl.tray, "geometry", lambda: icon)
    seen = []
    monkeypatch.setattr(ctl.flyout, "toggle", lambda anchor: seen.append(anchor))
    monkeypatch.setattr(app_mod.QCursor, "pos", staticmethod(lambda: QPoint(300, 200)))
    ctl._on_tray(QSystemTrayIcon.Trigger)
    monkeypatch.setattr(app_mod.QCursor, "pos", staticmethod(lambda: QPoint(1709, 1140)))
    ctl._on_tray(QSystemTrayIcon.Trigger)
    assert seen == [icon, QPoint(1709, 1140)]


# the tray menu's design --------------------------------------------------------------------------
def test_the_header_shows_the_status_and_cannot_be_chosen(qapp):  # noqa: F811
    m, acts = _tray_menu()
    status = acts["status"]
    assert isinstance(status, QWidgetAction) and not status.isEnabled()
    head = status.defaultWidget()
    assert head.accessibleName() == "Skyfold: Everything is in sync"
    status.setText("Paused")  # what Controller._on_state does
    m.set_state("paused")
    assert head.accessibleName() == "Skyfold: Paused" and head.state == "paused"
    m.popup(QPoint(0, 0))
    qapp.processEvents()
    try:
        QTest.keyClick(m, Qt.Key_Down)
        assert m.activeAction() is acts["Show"]  # the keys skip the header
        QTest.keyClick(m, Qt.Key_Up)
        assert m.activeAction() is acts["Quit"]  # (and wrap around it)
        assert m.actionGeometry(acts["Show"]).height() == menus.ROW
        assert m.actionGeometry(status).height() == menus.HEADER and m.width() >= menus.TRAY_WIDTH
    finally:
        m.close()


def test_enter_and_escape_work_as_in_any_menu(qapp):  # noqa: F811
    ran = []
    m = Menu(theme.DARK, tray=True)
    m.header("Skyfold", "Everything is in sync")
    m.add("window", "Show", lambda: ran.append("show"))
    m.add("power", "Quit", lambda: ran.append("quit"), tone="danger")
    m.click = lambda: QPoint(300, 590)
    m.popup(QPoint(300, 590))
    qapp.processEvents()
    QTest.keyClick(m, Qt.Key_Down)
    QTest.keyClick(m, Qt.Key_Return)
    qapp.processEvents()
    assert ran == ["show"] and not m.isVisible()
    m.popup(QPoint(300, 590))
    qapp.processEvents()
    QTest.keyClick(m, Qt.Key_Escape)
    qapp.processEvents()
    assert ran == ["show"] and not m.isVisible()
    assert [a.text() for a in m.actions() if not a.isSeparator()] == ["Everything is in sync", "Show", "Quit"]


def _render(m: Menu) -> QImage:
    img = QImage(m.size(), QImage.Format_ARGB32)
    img.fill(0)
    m.render(img)
    return img


def _has(img: QImage, r: QRect, colour: str, alpha: bool = False) -> bool:
    want = QColor(colour)
    for y in range(r.top(), r.bottom() + 1):
        for x in range(r.left(), r.right() + 1):
            got = img.pixelColor(x, y)
            if got.alpha() > 200 and all(abs(a - b) <= 45 for a, b in zip(got.getRgb()[:3], want.getRgb()[:3])):
                return True
    return False


@pytest.mark.parametrize("mode", ["light", "dark", "oled"])
def test_items_carry_the_panels_colours(qapp, mode):  # noqa: F811
    c = theme.palette(mode)
    m, acts = _tray_menu(c)
    m.set_state("idle")
    m.popup(QPoint(0, 0))
    qapp.processEvents()
    try:
        assert not m.glass  # (offscreen: the solid menu, a rounded card)
        img = _render(m)
        assert img.pixelColor(0, 0).alpha() == 0  # rounded corners
        solid = QColor("#0b0b0c" if mode == "oled" else c["surface"])
        assert img.pixelColor(m.width() // 2, 3) == solid
        for text, colour in (("Photos", theme.service_color(c, "photo")), ("Notes", theme.service_color(c, "note")),
                             ("Find My devices…", c["ok"]), ("Sync now", c["muted"]), ("Show", c["muted"])):  # (a colour is a place)
            assert m.item_look(acts[text])["icon"] == QColor(colour), text
            tile = QRect(m.actionGeometry(acts[text]).left() + menus.TILE_X, m.actionGeometry(acts[text]).top(),
                         menus.TILE, menus.ROW)
            assert _has(img, tile, colour), text  # the icon is drawn in it
        # the status line in the state's colour, as at the top of the panel
        assert _has(img, m.actionGeometry(acts["status"]), theme.state_color(c, "idle"))
        m.set_state("error")
        qapp.processEvents()
        assert _has(_render(m), m.actionGeometry(acts["status"]), theme.state_color(c, "error"))
    finally:
        m.close()


def test_quit_is_quiet_until_it_is_the_current_item(qapp):  # noqa: F811
    c = theme.DARK
    m, acts = _tray_menu(c)
    quit_ = acts["Quit"]
    rest = m.item_look(quit_)
    assert rest["text"] == QColor(c["text"]) and rest["icon"] == QColor(c["muted"]) and rest["under"] is None
    hot = m.item_look(quit_, True)
    assert hot["text"] == QColor(c["err"]) and hot["icon"] == QColor(c["err"]) and hot["under"].alpha() > 0
    m.popup(QPoint(0, 0))
    qapp.processEvents()
    try:
        r = m.actionGeometry(quit_)
        assert not _has(_render(m), r, c["err"])
        m.setActiveAction(quit_)
        qapp.processEvents()
        assert _has(_render(m), r, c["err"])
        m.setActiveAction(acts["Show"])  # another item: the usual soft layer, and Quit is quiet again
        qapp.processEvents()
        img = _render(m)
        assert not _has(img, r, c["err"])
        show = m.actionGeometry(acts["Show"])
        assert img.pixelColor(show.right() - 4, show.center().y()) != img.pixelColor(r.right() - 4, r.center().y())
    finally:
        m.close()


def test_the_pause_item_swaps_to_resume_in_the_paused_colour(controller):  # noqa: F811
    from skyfold.i18n import t

    ctl, _calls = controller
    ctl.settings.paused = True
    ctl._sync_pause_label()
    assert ctl.m_pause.text() == t("Resume syncing") and ctl.m_pause.property(menus.GLYPH) == "play"
    assert ctl.menu.item_look(ctl.m_pause)["icon"] == QColor(ctl.c["warn"])
    ctl.settings.paused = False
    ctl._sync_pause_label()
    assert ctl.m_pause.text() == t("Pause") and ctl.m_pause.property(menus.GLYPH) == "pause"
    texts = [a.text() for a in ctl.menu.actions() if not a.isSeparator() and a.isVisible()]
    assert texts == [t("Everything is in sync"), t("Show"), t("Sync now"), t("Full library check"), t("Pause"),
                     t("Photos"), t("Notes"), t("Find My devices…"), t("Settings…"), t("Open log"), t("Quit")]


def test_the_header_follows_the_sync_state(controller):  # noqa: F811
    from skyfold.i18n import t

    ctl, _calls = controller
    head = ctl.m_status.defaultWidget()
    ctl._on_state("syncing", "Checking for changes…")
    assert head.state == "syncing" and ctl.m_status.text() == flyout.STATE_TITLES["syncing"]
    ctl._on_state("idle", t("Sync stopped."))  # ended for a reason: neutral, never green
    assert head.state == "note" and ctl.m_status.text() == t("Sync stopped.").rstrip(".")
    ctl._on_state("idle", t("Everything is in sync."))
    assert head.state == "idle"
    ctl._on_state("error", "Something went wrong")
    assert head.state == "error"


def test_on_a_small_screen_the_rows_get_smaller_so_every_item_is_in_sight(qapp, monkeypatch):  # noqa: F811
    m, acts = _tray_menu()
    for i in range(4):
        m.add("file", f"More {i}")
    m.click = lambda: QPoint(300, 399)
    small = _Screen(QRect(0, 0, 640, 400), QRect(0, 0, 640, 360))
    monkeypatch.setattr(placement, "screen_at", lambda p: small)
    m.popup(QPoint(300, 399))
    qapp.processEvents()
    try:
        assert m.compact and m.actionGeometry(acts["Show"]).height() == menus.ROW_COMPACT
        assert m.actionGeometry(acts["status"]).height() == menus.HEADER_COMPACT
    finally:
        m.close()
    monkeypatch.setattr(placement, "screen_at", lambda p: QGuiApplication.primaryScreen())
    m.popup(QPoint(300, 399))  # back on a normal screen: the comfortable rows again
    qapp.processEvents()
    assert not m.compact and m.actionGeometry(acts["Show"]).height() == menus.ROW
    m.close()


def test_on_a_tiny_screen_optional_items_step_aside_so_quit_stays_in_sight(qapp, monkeypatch):  # noqa: F811
    """Design review, finding 27: 1366x768 at 200 % (a 336 px work area)."""
    m, acts = _tray_menu()
    extra = [m.add("file", f"Optional {i}") for i in range(6)]
    for a in extra:
        a.setProperty(menus.OPTIONAL, True)
    m.click = lambda: QPoint(300, 335)
    tiny = _Screen(QRect(0, 0, 683, 384), QRect(0, 0, 683, 336))
    monkeypatch.setattr(placement, "screen_at", lambda p: tiny)
    m.popup(QPoint(300, 335))
    qapp.processEvents()
    try:
        assert m.compact and not any(a.isVisible() for a in extra)
        assert m.sizeHint().height() <= 336 - 2 * placement.GAP
    finally:
        m.close()
    monkeypatch.setattr(placement, "screen_at", lambda p: QGuiApplication.primaryScreen())
    m.popup(QPoint(300, 399))
    qapp.processEvents()
    assert all(a.isVisible() for a in extra)
    m.close()
