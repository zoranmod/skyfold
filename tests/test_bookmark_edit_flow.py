"""Single-bookmark interaction and native-host receipt tests, all offline."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from skyfold import i18n
from skyfold.ui import bookmarks_window as bw
from tests.test_bookmark_organizer import Browser, link, org  # noqa: F401
from tests.test_bookmarks_window import Demo, _wait, app, window  # noqa: F401


def _actions(win):
    return {a.text(): a for a in win._row_menu(win._current()).actions() if not a.isSeparator()}


@pytest.mark.parametrize("lang", ["en", "de"])
def test_menu_respects_profile_and_language(app, lang, monkeypatch):
    i18n.set_language(lang)
    win = bw.BookmarksWindow(organizer=Demo(), palette=bw.theme.palette("dark"))
    opened = []
    monkeypatch.setattr(bw, "QDesktopServices", SimpleNamespace(openUrl=lambda u: opened.append(u.toString()) or True))
    copied = []
    monkeypatch.setattr(win, "_copy_address", copied.append)
    win.show()
    try:
        _wait(win)
        win.nav.setCurrentRow(6)
        actions = _actions(win)
        assert list(actions) == (["Copy address", "Open in browser"] if lang == "en" else
                                 ["Adresse kopieren", "Im Browser öffnen"])
        for action in actions.values():
            action.trigger()
        assert opened == copied == [win._current().item["url"]]
        win.nav.setCurrentRow(7)
        actions = _actions(win)
        assert list(actions)[:3] == (["Edit", "Move to…", "Delete"] if lang == "en" else
                                     ["Bearbeiten", "Verschieben nach…", "Löschen"])
        actions[bw.t("Edit")].trigger()
        assert win.pages.currentWidget() == win.editor
        assert win.save.text() == ("Save" if lang == "en" else "Speichern")
        QTest.keyClick(win.name, Qt.Key_Escape)
        assert win.pages.currentWidget() == win.home
        actions[bw.t("Delete")].trigger()
        assert win.pages.currentWidget() == win.confirm
        assert win.accept_change.text() == bw.t("Delete")
        QTest.keyClick(win.back, Qt.Key_Escape)
        assert win.pages.currentWidget() == win.home and not win.api.actions
    finally:
        win.clear()
        app.processEvents()
        i18n.set_language("en")


def test_context_targets_clicked_row_and_stale_action_does_nothing(window):
    win, api = window
    win.nav.setCurrentRow(7)
    idx = win.model.index(1, 0)
    win._show_context(win.table.visualRect(idx).center())
    assert win._context.isVisible() and win._current().item["id"] == "f"
    actions = _actions(win)
    win._context.close()
    api.profiles[1]["items"].pop(1)
    win.refresh()
    _wait(win)
    actions[bw.t("Delete")].trigger()
    assert win.pages.currentWidget() == win.home and not api.actions


def test_no_unsafe_open_action(window):
    win, api = window
    win.nav.setCurrentRow(7)
    win._current().item["url"] = "file:///somewhere"
    assert bw.t("Open in browser") not in _actions(win)


@pytest.mark.parametrize("gesture", ["enter", "double"])
def test_activation_edits_directly_including_paired_rows(window, gesture):
    win, api = window
    api.profiles[1]["items"][1]["title"] = "Other name"
    win.refresh()
    _wait(win)
    i = next(i for i, row in enumerate(win.model.rows) if row.item["id"] == "c")
    win.table.selectRow(i)
    win.table.setFocus()
    if gesture == "enter":
        QTest.keyClick(win.table, Qt.Key_Return)
    else:
        pt = win.table.visualRect(win.model.index(i, 0)).center()
        QTest.mouseClick(win.table.viewport(), Qt.LeftButton, pos=pt)
        QTest.mouseDClick(win.table.viewport(), Qt.LeftButton, pos=pt)
    assert win.pages.currentWidget() == win.editor
    assert win.name.text() == "Other name" and win._target == "edge"
    assert not api.actions


def test_save_is_live_and_queues_once_without_extra_page(window):
    win, api = window
    win.nav.setCurrentRow(7)
    win.inspect.click()
    assert not win.save.isEnabled()
    win.name.setText("  ")
    assert not win.save.isEnabled()
    win.name.setText("Replacement")
    assert win.save.isEnabled()
    for address in ("", "file:///c:/unsafe", "http://", "https://user@example.invalid",
                    "https://example.invalid:70000", "HTTPS://EXAMPLE.INVALID:443/book"):
        win.address.setText(address)
        assert not win.save.isEnabled() and win.status.text()
    win.address.setText("https://example.invalid/new")
    assert win.save.isEnabled() and not win.status.text()
    win.save.click()
    win._save()
    _wait(win)
    assert win.pages.currentWidget() == win.home
    assert len(api.actions) == 1 and api.actions[0]["after"]["title"] == "Replacement"


def test_move_only_and_cancel(window):
    win, api = window
    win.nav.setCurrentRow(7)
    _actions(win)[bw.t("Move to…")].trigger()
    assert win.edit_folder.view().isVisible()
    QTest.keyClick(win.edit_folder.view(), Qt.Key_Down)
    QTest.keyClick(win.edit_folder.view(), Qt.Key_Return)
    assert win.save.isEnabled()
    win.save.click()
    _wait(win)
    action, = api.actions
    assert action["after"]["folder"] == "books" and action["before"]["folder"] == "root"
    win.add.click()
    assert not win.save.isEnabled()
    win.cancel_edit.click()
    assert win.pages.currentWidget() == win.home and api.actions == [action]


@pytest.fixture
def connected(org, app):
    browser = Browser()
    browser.sync([link()])
    win = bw.BookmarksWindow(organizer=org, palette=bw.theme.palette("dark"))
    win.show()
    _wait(win)
    win.nav.setCurrentRow(6)
    try:
        yield win, browser
    finally:
        win.clear()
        app.processEvents()


def _tick(win):
    win.poll.timeout.emit()
    _wait(win)


@pytest.mark.parametrize("kind", ["update", "add", "delete"])
def test_queue_preview_survives_ack_until_complete_snapshot(connected, kind):
    win, browser = connected
    if kind == "delete":
        _actions(win)[bw.t("Delete")].trigger()
        assert not win.api.snapshot()["history"]
        win.accept_change.click()
        expected = None
    else:
        if kind == "add":
            win.add.click()
        else:
            win.inspect.click()
        expected = link("2" if kind == "add" else "1", title="Saved title")
        win.name.setText(expected["title"])
        win.address.setText(expected["url"])
        win.save.click()
    _wait(win)
    assert win.pages.currentWidget() == win.home
    pending, = [row for row in win.model.rows if row.waiting]
    assert pending.cells[0].splitlines()[0] == (expected or link())["title"]
    assert pending.waiting == bw.t("Deletion pending" if kind == "delete" else "Waiting for the browser")
    win.table.selectRow(win.model.rows.index(pending))
    assert bw.t("Edit") not in _actions(win)
    assert win.api.snapshot()["profiles"][0]["items"][0]["title"] == link()["title"]
    action, = browser.sync([link()])
    _tick(win)
    assert any(r.waiting for r in win.model.rows)
    assert browser.ack(action, expected)["ok"]
    _tick(win)
    assert any(r.waiting == bw.t("Confirmed") for r in win.model.rows)
    rows = ([] if kind == "delete" else [link(), expected] if kind == "add" else [expected])
    assert not browser.sync(rows)
    _tick(win)
    assert [r.item["title"] for r in win.model.rows] == [v["title"] for v in rows]
    assert not any(r.waiting for r in win.model.rows)
    assert win.status.text() == bw.t("Confirmed")


@pytest.mark.parametrize("result", ["unknown", "stale"])
def test_failure_restores_actual_title_without_manual_refresh(connected, result):
    win, browser = connected
    win.inspect.click()
    win.name.setText("New")
    win.save.click()
    _wait(win)
    action, = browser.sync([link()])
    assert browser.ack(action, result=result)["ok"]
    _tick(win)
    assert win._current().item["title"] == link()["title"]
    assert not win._current().waiting and "not confirmed" in win.status.text()
    assert win._current().problem == bw._status(result)
    assert not browser.sync([link()])


def test_duplicate_validation_includes_pending_add(connected):
    win, browser = connected
    win.add.click()
    win.name.setText("First")
    win.address.setText("https://example.invalid/added")
    win.save.click()
    _wait(win)
    win.add.click()
    win.name.setText("Second")
    win.address.setText("https://EXAMPLE.invalid:443/added")
    assert not win.save.isEnabled() and "Duplicates" in win.status.text()


def test_keyboard_menu_uses_current_row(window):
    win, api = window
    win.nav.setCurrentRow(7)
    win.table.selectRow(2)
    win.table.setFocus()
    QApplication.processEvents()
    QTest.keyClick(win.table, Qt.Key_F10, Qt.ShiftModifier)
    assert win._context and win._context.isVisible()
    QTest.keyClick(win._context, Qt.Key_Escape)
    assert win._current().item["id"] == "g" and not api.actions


def test_menu_command_click_edits_the_requested_copy(window):
    win, api = window
    win.nav.setCurrentRow(7)
    idx = win.model.index(1, 0)
    win._show_context(win.table.visualRect(idx).center())
    menu = win._context
    QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(menu.actions()[0]).center())
    assert win.pages.currentWidget() == win.editor and win._original["id"] == "f"
    QTest.keyClick(win.name, Qt.Key_Left, Qt.AltModifier)
    assert win.pages.currentWidget() == win.home and not api.actions


def test_new_item_is_revealed_and_keeps_selection_through_ack(connected):
    win, browser = connected
    rows = [link(str(i)) for i in range(70)]
    browser.sync(rows)
    _tick(win)
    win.add.click()
    new = link("brand-new")
    win.name.setText(new["title"])
    win.address.setText(new["url"])
    win.save.click()
    _wait(win)
    assert win._current().waiting
    assert win.table.viewport().rect().intersects(win.table.visualRect(win.table.currentIndex()))
    action, = browser.sync(rows)
    assert browser.ack(action, new)["ok"]
    browser.sync(rows + [new])
    _tick(win)
    assert win._current().item["id"] == "brand-new" and not win._current().waiting


def test_rename_does_not_disappear_behind_old_filter(connected):
    win, browser = connected
    win.search.setText("prototype")
    win._populate()
    win.inspect.click()
    win.name.setText("New title")
    win.save.click()
    _wait(win)
    assert win._current().waiting and win._current().item["title"] == "New title"
    assert not win.search.text()
