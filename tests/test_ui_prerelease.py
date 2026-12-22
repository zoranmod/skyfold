"""Windows: findings of the pre-release review. Synthetic data, offscreen."""
import shutil
import time
from types import SimpleNamespace as NS

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QPushButton, QScrollArea

from skyfold.ui import bookmarks_window as bw
from skyfold.ui import dialogs, theme
from tests.test_bookmarks_window import Demo, _item, _wait, app, window  # noqa: F401


def edit(win):
    win.nav.setCurrentRow(7)
    win._activate()
    assert win.pages.currentWidget() == win.editor


def test_a_change_in_another_browser_does_not_stop_saving(window):  # noqa: F811
    win, api = window
    edit(win)
    win.name.setText("New name")
    api.profiles[2]["items"].append(_item("z", "Other", "z"))
    api.profiles[1]["items"].append(_item("y", "Beside it", "y"))
    win.save.click()
    _wait(win)
    assert [a["after"]["title"] for a in api.actions] == ["New name"]


def test_a_refused_save_keeps_what_was_typed(window, monkeypatch):  # noqa: F811
    win, api = window
    edit(win)
    win.name.setText("Long, carefully typed name")

    def refuse(_actions):
        raise ValueError

    monkeypatch.setattr(api, "queue", refuse)
    win.save.click()
    _wait(win)
    assert win.pages.currentWidget() == win.editor and win.name.text() == "Long, carefully typed name"
    assert win.name.isEnabled() and "still here" in win.status.text()


def test_too_long_a_name_is_said_so(window):  # noqa: F811
    win, _api = window
    edit(win)
    win.name.setMaxLength(5000)
    win.name.setText("x" * 1025)
    assert not win.save.isEnabled() and "too long" in win.status.text()


def test_a_long_address_does_not_push_the_iphone_page_aside(window):  # noqa: F811
    win, _api = window
    win.show()
    win.resize(win.minimumSize())
    win._page_show(win.mobile_page)
    address = "https://example.invalid/" + "a" * 3000
    win._mobile_result(dict(state="pending", file="Skyfold-0123456789ab.html", title="b" * 600, url=address,
                            present=True, observed="waiting"))
    bw.QApplication.processEvents()
    body = win.mobile_scroll.widget()
    assert body.width() <= win.mobile_scroll.viewport().width()
    assert body.minimumSizeHint().width() <= win.mobile_scroll.viewport().width()
    assert win.mobile_address.isVisible() and win.mobile_address.text() == address
    assert win.mobile_scroll.focusPolicy() == Qt.NoFocus


def test_history_names_the_browser_in_a_low_window(window):  # noqa: F811
    win, _api = window
    win.show()
    win._compact = True
    assert "Edge" in next(iter(win._history())).cells[1] and "\n" not in next(iter(win._history())).cells[1]


def test_links_left_by_smart_sync_are_shown(app):  # noqa: F811
    api = Demo()
    api.rules = [["safari", "edge"]]
    snap = api.snapshot
    api.snapshot = lambda: dict(snap(), waiting=[["safari", "edge", 30]])
    win = bw.BookmarksWindow(organizer=api, palette=theme.palette("dark"))
    try:
        win.show()
        _wait(win)
        assert win._smart_enabled() and "30" in win.hint.text()
    finally:
        win.close()


def _contrast(a, b):
    def lum(c):
        parts = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in
                 (c.redF(), c.greenF(), c.blueF())]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("name", ["light", "dark"])
def test_the_selected_row_is_readable(app, name):  # noqa: F811
    before, look, colours = app.styleSheet(), app.style().objectName(), app.palette()
    app.setStyle("Fusion")
    app.setPalette(theme.qpalette(theme.palette(name)))
    app.setStyleSheet(theme.stylesheet(theme.palette(name)))
    win = bw.BookmarksWindow(organizer=Demo(), palette=theme.palette(name))
    try:
        win.show()
        _wait(win)
        win.nav.setCurrentRow(7)
        win.table.selectRow(0)
        win.table.setFocus()
        bw.QApplication.processEvents()
        rect = win.table.visualRect(win.model.index(0, 0))
        # (the whole window: the table itself is see-through, and grabs without what lies behind it)
        rect.moveTopLeft(win.table.viewport().mapTo(win, rect.topLeft()))
        img = win.grab(rect).toImage().convertToFormat(QImage.Format_RGB32)
        fill = img.pixelColor(img.width() - 12, img.height() // 2)
        lower = [img.pixelColor(x, y) for y in range(img.height() * 11 // 20, img.height() - 8)
                 for x in range(70, img.width() - 14)]
        assert max(_contrast(p, fill) for p in lower) >= 4.5
        edge = [img.pixelColor(img.width() // 2, y) for y in range(6)]
        assert QColor(win.c["focus_ring"]).name() in [c.name() for c in edge]  # Skyfold's own focus line
    finally:
        win.close()
        app.setStyleSheet(before)
        app.setPalette(colours)
        app.setStyle(look)


def test_the_deletion_question_opens_tall_enough_for_its_pictures(app, tmp_path):  # noqa: F811
    names = [f"IMG_{n}.png" for n in range(7)]
    img = QImage(400, 300, QImage.Format_RGB32)
    img.fill(Qt.darkCyan)
    img.save(str(tmp_path / names[0]))
    for n in names[1:]:
        shutil.copy(tmp_path / names[0], tmp_path / n)
    pending = NS(to_pc=[f"A{n}" for n in range(7)], to_cloud=[], service="photos", gen=1,
                 names={f"A{n}": x for n, x in enumerate(names)})
    d = dialogs.PendingDialog(pending, theme.palette("dark"), root=tmp_path, limit=5)
    try:
        d.show()
        end = time.monotonic() + 3
        while time.monotonic() < end and not all(s.isVisible() for s in d._strips.values()):
            app.processEvents()
        for _ in range(20):
            app.processEvents()
        assert d._strips and all(s.isVisible() for s in d._strips.values())
        assert all(a.verticalScrollBar().maximum() == 0 for a in d.findChildren(QScrollArea) if a.isVisible())
        assert any(b.text() == dialogs.t("Show the list") and b.isVisible() for b in d.findChildren(QPushButton))
    finally:
        d.close()
        d.deleteLater()


@pytest.mark.parametrize("history", [True, False])
def test_signing_out_says_that_bookmark_backups_go(app, tmp_path, monkeypatch, history):  # noqa: F811
    from skyfold import bookmark_store

    path = tmp_path / "organizer.db"
    if history:
        path.write_bytes(b"x")
    monkeypatch.setattr(bookmark_store, "location", lambda: path)
    asked = []
    monkeypatch.setattr(dialogs, "ask", lambda _p, _t, text, **_k: asked.append(text) or dialogs.QMessageBox.No)
    dialogs.SettingsDialog._sign_out(NS(s=NS(bookmarks_enabled=True)))
    assert ("backups" in asked[0]) is history


def test_the_german_sync_button_has_room(app):  # noqa: F811
    from skyfold import i18n
    from skyfold.ui.flyout import Flyout

    before = app.styleSheet()
    app.setStyleSheet(theme.stylesheet(theme.palette("dark")))
    i18n.set_language("de")
    panel = Flyout(theme.palette("dark"))
    try:
        panel._fit_width()
        assert panel.sync_btn.width() >= panel.sync_btn.sizeHint().width()
        assert panel.sync_btn.text() == "Synchronisieren"
    finally:
        i18n.set_language("en")
        app.setStyleSheet(before)
        panel.deleteLater()


def test_the_deletion_question_names_photos_until_one_is_shown(app, tmp_path):  # noqa: F811
    for n in range(7):
        (tmp_path / f"IMG_{n}.png").write_bytes(b"not a picture")
    pending = NS(to_pc=[f"A{n}" for n in range(7)], to_cloud=[], service="photos", gen=1,
                 names={f"A{n}": f"IMG_{n}.png" for n in range(7)})
    d = dialogs.PendingDialog(pending, theme.palette("dark"), root=tmp_path, limit=5)
    try:
        d.show()
        end = time.monotonic() + 0.4
        while time.monotonic() < end:
            app.processEvents()
        count, = {id(c): c for c in d._counts.values()}.values()
        assert count.said.isVisible() and "IMG_0.png" in count.said.text() and not count.more.isVisible()
        img = QImage(40, 30, QImage.Format_RGB32)
        img.fill(Qt.darkCyan)
        d._shot_ready(next(iter(d._strips)), img)
        app.processEvents()
        assert not count.said.isVisible() and count.more.text() == "+6"
    finally:
        d.close()
        d.deleteLater()


def test_a_failed_save_is_not_blamed_on_the_browser(window, monkeypatch):  # noqa: F811
    win, api = window
    edit(win)
    win.name.setText("Name")

    def stale(_actions):
        raise bw.Stale

    monkeypatch.setattr(api, "queue", stale)
    win.save.click()
    _wait(win)
    assert "changed in the browser" in win.status.text()


def test_shortcuts_are_named_as_on_a_german_keyboard():
    from skyfold import i18n

    try:
        i18n.set_language("de")
        assert [i18n.shortcut(k) for k in ("Ctrl+K", "Del")] == ["Strg+K", "Entf"]
        assert "1 neues Lesezeichen" in i18n.t("Smart Sync left {n} new bookmarks for you to choose here.", n=1)
    finally:
        i18n.set_language("en")
    assert i18n.shortcut("Ctrl+K") == "Ctrl+K"


@pytest.fixture()
def settings_window(app, monkeypatch):  # noqa: F811
    from skyfold.config import Settings
    from skyfold.ui import glow

    monkeypatch.setattr(glow, "animations_on", lambda: True)
    d = dialogs.SettingsDialog(Settings(apple_id="x@example.invalid"), theme.palette("dark"))
    d.show()
    app.processEvents()
    yield d
    d.close()
    d.deleteLater()


def _until_still(app, d):  # noqa: F811
    end = time.monotonic() + 3
    while time.monotonic() < end and (d._veil.isVisible() or d._glide.state() == d._glide.State.Running
                                      or d.nav._move.state() == d.nav._move.State.Running):
        app.processEvents()
    for _ in range(5):
        app.processEvents()


def test_a_settings_page_arrives_on_one_clock_and_stays_put(app, settings_window):  # noqa: F811
    d = settings_window
    assert d._veil._anim.duration() == d._glide.duration() == d.nav._move.duration()
    d.show_page("sync")
    assert d._veil.isVisible() and d._veil.testAttribute(Qt.WA_TransparentForMouseEvents)
    for page in ("photos", "about", "general"):  # quick clicks: each starts from where things are
        d.show_page(page)
        app.processEvents()
    _until_still(app, d)
    page = d.stack.currentWidget()
    assert not d._veil.isVisible() and page.y() == 0 and d.nav._tile_at() == 0
    assert page.verticalScrollBarPolicy() == Qt.ScrollBarAsNeeded
    assert d.height() == d.window_height()


def test_settings_pages_change_at_once_with_reduced_motion(app, settings_window, monkeypatch):  # noqa: F811
    from skyfold.ui import glow

    monkeypatch.setattr(glow, "animations_on", lambda: False)
    settings_window.show_page("about")
    assert not settings_window._veil.isVisible() and settings_window.nav._tile_at() == settings_window.nav.current


def test_the_glass_is_made_once_while_settings_changes_height(app, monkeypatch):  # noqa: F811
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtGui import QPainter
    from PySide6.QtWidgets import QWidget

    from skyfold.ui import glass

    made, real = [], glass.compose
    monkeypatch.setattr(glass, "compose", lambda *a, **k: made.append(1) or real(*a, **k))
    g = glass.Glass()
    g._shot = QImage(800, 700, QImage.Format_ARGB32)
    g._shot.fill(QColor("#336699"))
    w = QWidget()
    monkeypatch.setattr(w, "mapToGlobal", lambda _p: QPoint(10, 10))
    for height in (300, 340, 420, 500):
        w.setGeometry(QRect(10, 10, 300, height))
        target = QImage(300, height, QImage.Format_ARGB32)
        p = QPainter(target)
        assert g.paint(p, w, theme.palette("dark"), 600)
        p.end()
    assert len(made) == 1
