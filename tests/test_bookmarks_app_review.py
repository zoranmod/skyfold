"""Pre-release review of the Bookmarks window: three things a user would meet. Offline, made-up data."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from skyfold import i18n
from skyfold.ui import bookmarks_window as bw
from tests.test_bookmarks_window import Demo, _wait, app, window  # noqa: F401


def test_a_question_without_rows_keeps_its_text_at_the_top(window):
    """Smart Sync and Backups have no table: the spare height was shared out between the title and
    the explanation, which left the title in the middle of the page and the text far below it."""
    win, api = window
    win.resize(1120, 720)
    win.smart.click()
    QApplication.processEvents()
    assert win.pages.currentWidget() == win.confirm and not win.changes.isVisible()
    assert win.prompt.geometry().top() == 0
    assert win.detail.geometry().top() - win.prompt.geometry().bottom() <= bw.D.SPACE["l"]
    assert win.prompt.height() <= win.prompt.sizeHint().height() + bw.D.SPACE["s"]
    assert " / " not in win.detail.text().replace("  /  ", "")  # one way to write "profile / folder"
    win.back.click()
    # a question with rows still gives the table the height
    win.select.click()
    win.review.click()
    QApplication.processEvents()
    assert win.changes.isVisible() and win.changes.height() > win.confirm.height() // 2


def test_enter_in_the_editor_saves_a_valid_bookmark_and_nothing_else(window):
    win, api = window
    win.nav.setCurrentRow(7)
    win.inspect.click()
    assert win.pages.currentWidget() == win.editor
    QTest.keyClick(win.name, Qt.Key_Return)  # nothing changed: nothing to save
    assert win.pages.currentWidget() == win.editor and not api.actions
    win.address.setText("file:///c:/unsafe")
    QTest.keyClick(win.address, Qt.Key_Return)
    assert win.pages.currentWidget() == win.editor and not api.actions
    win.address.setText(win._original["url"])
    win.name.setText("Replacement")
    QTest.keyClick(win.name, Qt.Key_Return)
    _wait(win)
    assert [a["after"]["title"] for a in api.actions] == ["Replacement"]


@pytest.mark.parametrize("lang", ["en", "de"])
def test_store_edition_is_not_sent_to_an_extension_it_cannot_reach(app, monkeypatch, lang):
    """The Microsoft Store edition never registers the extension's link (README, Controller._browser_link)."""
    i18n.set_language(lang)
    monkeypatch.setattr(bw.store, "packaged", lambda: True)
    api = Demo()
    api.profiles = api.profiles[:1]
    win = bw.BookmarksWindow(organizer=api, palette=bw.theme.palette("dark"))
    win.show()
    try:
        _wait(win)
        win.nav.setCurrentRow(0)
        _wait(win)
        assert win.view == "compare" and win.empty.isVisible()
        assert "GitHub" in win.empty.text() and "Microsoft Store" in win.empty.text()
        if lang == "de":
            assert "portable Skyfold von GitHub" in win.empty.text()
        api.profiles = []
        win.refresh()
        _wait(win)
        assert "GitHub" in win.empty.text()
    finally:
        win.clear()
        app.processEvents()
        i18n.set_language("en")


def test_portable_edition_still_points_to_the_extension(window):
    win, api = window
    api.profiles = api.profiles[:1]
    win.refresh()
    _wait(win)
    win.nav.setCurrentRow(0)
    _wait(win)
    assert win.empty.text() == bw.t("Choose a folder in the Skyfold browser extension to connect another profile.")


def test_f2_edits_and_delete_asks_first_but_never_for_safari(window):
    win, api = window
    win.nav.setCurrentRow(7)  # Edge
    win.table.setFocus()
    win.table.selectRow(0)
    QTest.keyClick(win.table, Qt.Key_F2)
    assert win.pages.currentWidget() == win.editor
    win._back()
    win.table.setFocus()
    win.table.selectRow(0)
    QTest.keyClick(win.table, Qt.Key_Delete)
    assert win.pages.currentWidget() == win.confirm and not api.actions  # a question, nothing sent yet
    win._back()
    win.nav.setCurrentRow(6)  # Safari
    assert win._current() is None or win._current().profile == "safari"
    win.table.setFocus()
    win.table.selectRow(0)
    assert win._current().profile == "safari"
    for key in (Qt.Key_F2, Qt.Key_Delete):
        QTest.keyClick(win.table, key)
        assert win.pages.currentWidget() == win.home


def test_tab_in_the_editor_reaches_save_before_delete(window):
    win, api = window
    win.nav.setCurrentRow(7)
    win.inspect.click()
    win.name.setText("Other")
    order, at = [], win.edit_folder
    for _ in range(40):
        order.append(at)
        at = at.nextInFocusChain()
    places = [order.index(w) for w in (win.edit_folder, win.name, win.address, win.save, win.cancel_edit, win.remove)]
    assert places == sorted(places)


def test_smart_sync_from_safari_offers_edits_and_deletions_but_does_not_choose_them(window):
    win, api = window
    assert (win.left.currentData(), win.right.currentData()) == ("safari", "edge")
    win.smart.click()
    assert win.smart_scope.isVisible() and win.smart_scope.currentData() == "new"
    assert "24 hours" in win.detail.text()
    win.accept_change.click()
    _wait(win)
    assert api.rules == [["safari", "edge"]] and api.followed is False
    win.smart.click()
    win.smart_scope.setCurrentIndex(win.smart_scope.findData("off"))
    win.accept_change.click()
    _wait(win)
    assert api.rules == []
    win.smart.click()
    win.smart_scope.setCurrentIndex(win.smart_scope.findData("follow"))
    win.accept_change.click()
    _wait(win)
    assert api.rules == [["safari", "edge"]] and api.followed is True
