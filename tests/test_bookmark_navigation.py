"""Exercise the top-level transfer destinations with an in-memory organizer."""

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from skyfold.ui import bookmarks_window as bw, theme
from tests.test_bookmarks_window import Demo, _wait


@pytest.fixture
def window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(type(app.primaryScreen()), "availableGeometry", lambda _: QRect(0, 0, 1400, 940))
    api = Demo()
    api.calls = []

    def favorites(op):
        api.calls.append(("favorites", op))
        return dict(enabled=False)

    def mobile(op, *args):
        api.calls.append(("mobile", op))
        return dict(state="pending", observed="waiting", file="trial.html", present=True,
                    title="Test", url="https://example.invalid/")

    api.favorites = favorites
    api.mobile_import = mobile
    w = bw.BookmarksWindow(organizer=api, palette=theme.DARK)
    try:
        w.resize(1120, 720)
        w.show()
        _wait(w)
        yield w
    finally:
        w.clear()
        app.processEvents()


def choose(w, view, key=None):
    assert w.nav.isEnabled() and w.split.sizes()[0] > 0
    item = next(w.nav.item(i) for i in range(w.nav.count())
                if w.nav.item(i).data(Qt.UserRole) == (view, key))
    w.nav.scrollToItem(item)
    QTest.mouseClick(w.nav.viewport(), Qt.LeftButton, pos=w.nav.visualItemRect(item).center())
    _wait(w)
    assert w.nav.currentItem() == item


def test_favorites_directly_to_duplicates_then_profile(window):
    w = window
    choose(w, "favorites")
    assert w.pages.currentWidget() == w.favorites_page
    w.pair_code.setText("not-a-key")
    choose(w, "duplicates")
    assert w.view == "duplicates" and w.pages.currentWidget() == w.home
    assert w.search_field.isVisible() and not w.pair_code.text()
    assert len(w.model.rows) == 2
    choose(w, "favorites")
    choose(w, "profile", "edge")
    assert w.profile == "edge" and w.pages.currentWidget() == w.home
    assert w.api.calls == [("favorites", "status")] * 2


def test_narrow_transfer_pages_keep_toggle_and_pending_receipt(window):
    w = window
    w.resize(760, 500)
    QApplication.processEvents()
    for view in ("favorites", "mobile", "favorites", "mobile", "history"):
        assert w.menu.isVisible() and w.menu.isEnabled() and not w.split.sizes()[0]
        w.menu.click()
        choose(w, view)
        if view == "favorites":
            assert not w.mobile_detail.text() and not w._transfer
            w.pair_code.setText("private")
        if view == "mobile":
            assert not w.pair_code.text() and w._transfer["state"] == "pending"
    assert w.pages.currentWidget() == w.home and w.view == "history"
    assert w.api.calls == [("favorites", "status"), ("mobile", "status")] * 2


def test_keyboard_between_destinations_and_back_keeps_batch(window):
    w = window
    w.select.click()
    picked = w.model.picks.copy()
    assert picked
    w.nav.setFocus()
    QTest.keyClick(w.nav, Qt.Key_End)
    _wait(w)
    assert w.pages.currentWidget() == w.favorites_page and w.nav.hasFocus()
    QTest.keyClick(w.nav, Qt.Key_Up)
    _wait(w)
    assert w.pages.currentWidget() == w.mobile_page and w.nav.hasFocus()
    choose(w, "compare")
    assert w.model.picks == picked and w.pages.currentWidget() == w.home
    w.review.click()
    assert w.pages.currentWidget() == w.confirm and not w.nav.isEnabled() and w.menu.isHidden()
    QTest.keyClick(w, Qt.Key_Escape)
    assert w.nav.isEnabled() and w.menu.isVisible() and not w.api.actions


def test_editor_keeps_unsaved_text_until_cancel(window):
    w = window
    choose(w, "profile", "edge")
    w.add.click()
    w.name.setText("Unsaved")
    assert w.pages.currentWidget() == w.editor and not w.nav.isEnabled() and w.menu.isHidden()
    QTest.mouseClick(w.nav.viewport(), Qt.LeftButton, pos=w.nav.visualItemRect(w.nav.item(3)).center())
    assert w.pages.currentWidget() == w.editor and w.name.text() == "Unsaved"
    QTest.keyClick(w, Qt.Key_Escape)
    assert w.nav.isEnabled() and w.menu.isVisible() and not w.api.actions


def test_first_snapshot_cannot_override_destination_after_status_failure(window, monkeypatch):
    w = window
    # Restore the just-opened state with a delayed first snapshot and no profiles yet.
    w._data = None
    w.profiles = {}
    w.view = "all"
    w._navigation()
    pending = []
    monkeypatch.setattr(bw, "run_async", lambda read, done, fail: pending.append((read, done, fail)))
    w.refresh()
    w.nav.setCurrentRow(w.nav.count() - 1)
    assert w.pages.currentWidget() == w.favorites_page and not w.nav.isEnabled()
    pending[1][2]("status unavailable")
    assert w.nav.isEnabled() and w.menu.isEnabled()
    w.nav.setCurrentRow(1)
    read, done, _ = pending[0]
    done(read())
    read, done, _ = pending[2]
    done(read())
    assert w.pages.currentWidget() == w.home and w.view == "all"
    assert w.nav.currentRow() == 1 and w.model.rows


def test_transfer_pages_share_the_library_surface(window):
    for scroll in (window.mobile_scroll, window.pair_scroll):
        assert not scroll.widget().autoFillBackground()
        assert not scroll.viewport().autoFillBackground()
    assert window.pair_start.objectName() == "Primary"
    assert window.pair_stop.objectName() == "Destructive"
