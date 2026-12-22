"""Offline UI probes. No browser, user profile or Apple connection."""
import copy
import os
import threading

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from skyfold.ui import bookmarks_window as bw
from skyfold.ui import theme


def _item(key, title, path, folder="root"):
    return dict(id=key, title=title, url="https://example.invalid/" + path,
                folder=folder, index=0, changed=1775012000, stamp="one")


def _profile(key, browser, items):
    return dict(id=key, browser=browser, label="Work", scope="Reading", updated=1775012000,
                root="root", folders={"root": "Reading", "books": "Reading / Books"}, items=items)


class Demo:
    def __init__(self):
        self.profiles = [
            _profile("safari", "Safari", [_item("a", "Guide", "guide"), _item("b", "Recipes", "cook"),
                                          _item("c", "Reading list", "book"), _item("d", "Ideas", "ideas")]),
            _profile("edge", "Edge", [_item("e", "Holidays", "trips"), _item("f", "Books", "book"),
                                      _item("g", "Ideas", "ideas"), _item("h", "Ideas", "ideas", "books")]),
            _profile("other", "Firefox", [])]
        self.past = [dict(token="abc", profile="edge", kind="update", title="Books",
                          status="done", time=1775012000, undoable=True)]
        self.actions, self.rules = [], []

    def snapshot(self):
        return copy.deepcopy(dict(profiles=self.profiles, history=self.past, smart=self.rules))

    def queue(self, actions):
        self.actions.extend(actions)

    def smart(self, source, target, enabled, follow=False):
        self.followed = follow
        if enabled:
            self.rules.append([source, target])
        else:
            self.rules.clear()

    def backup(self, token):
        assert token == "abc"
        return dict(before=_item("f", "Old title", "book"), after=_item("f", "Books", "book"))

    def undo(self, token):
        self.actions.append(token)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _wait(win):
    for _ in range(200):
        QApplication.processEvents()
        if not win._reading and not win._writing:
            return
        QTest.qWait(5)
    pytest.fail("The window did not settle")


@pytest.fixture
def window(app):
    api = Demo()
    win = bw.BookmarksWindow(organizer=api, palette=theme.palette("dark"))
    win.show()
    _wait(win)
    try:
        yield win, api
    finally:
        if bw.isValid(win):
            win.clear()
        app.processEvents()


def test_compare_only_unambiguous_additions_to_writable_profiles(window):
    win, api = window
    assert win.view == "compare"
    assert not win.model.picks
    win.select.click()
    assert len(win.model.picks) == 2
    win.review.click()
    assert not api.actions
    assert win.pages.currentWidget() == win.confirm
    win.accept_change.click()
    _wait(win)
    assert {a["profile"] for a in api.actions} == {"edge"}
    assert {a["after"]["title"] for a in api.actions} == {"Guide", "Recipes"}
    assert all(a["kind"] == "add" for a in api.actions)


def test_comparison_tabs_only_match_unique_equal_entries_and_never_queue(window):
    win, api = window
    api.profiles[1]["items"].append(_item("same", "Guide", "guide"))
    win.refresh()
    _wait(win)
    win.select.click()
    assert win.model.picks
    win.differences.click()
    assert win.model.picks and win.differences.isChecked()
    win.matches.click()
    assert not win.model.picks and not win.review.isVisible()
    assert [row.item["title"] for row in win.model.rows] == ["Guide"]
    assert not win.model.selectable(0)
    win.differences.click()
    assert not win.model.picks
    assert "Guide" not in {row.item["title"] for row in win.model.rows}
    assert any(row.duplicate for row in win.model.rows)
    assert not api.actions


def test_title_search_control_does_not_drag_window_and_hides_on_review(window):
    win, api = window
    for width, height in [(1120, 720), (683, 336), (1120, 720)]:
        win.resize(width, height)
        QApplication.processEvents()
        assert win.title_bar.zone(win.search_field.geometry().center()) == "control"
        assert not win.search_field.geometry().intersects(win.menu.geometry())
        assert not win.search_field.geometry().intersects(win.title_bar.min_button.geometry())
        assert win.left.height() >= (bw.D.METRIC["preview"] if width == 1120 else bw.D.METRIC["xxl"])
        if width == 683:
            assert not win.split.sizes()[0]
            assert win.table.viewport().height() >= win.table.rowHeight(0)
    win.select.click()
    win.review.click()
    assert win.search_field.isHidden() and win.menu.isHidden()
    win.back.click()
    assert win.search_field.isVisible()
    assert not api.actions


def test_proposed_action_click_opens_only_an_editor(window):
    win, api = window
    cell = win.model.index(0, 2)
    QTest.mouseClick(win.table.viewport(), Qt.LeftButton, pos=win.table.visualRect(cell).center())
    assert win.pages.currentWidget() == win.editor
    assert win.name.text() == "Guide"
    assert not api.actions


def test_periodic_browser_check_preserves_current_row_and_updates_time(window):
    win, api = window
    win.nav.setCurrentRow(7)
    win.table.selectRow(2)
    row, hint = win._current(), win.hint.text()
    api.profiles[1]["updated"] += 600
    win._poll()
    _wait(win)
    assert win._current() is row
    assert win.hint.text() != hint
    api.profiles[1]["items"].clear()
    win.refresh()
    _wait(win)
    assert win._current() is None


def test_stale_review_cannot_copy_removed_source(window):
    win, api = window
    win.select.click()
    win.review.click()
    api.profiles[0]["items"].clear()
    win.accept_change.click()
    _wait(win)
    assert not api.actions
    assert win.status.text()


def test_duplicates_only_in_same_profile_delete_requires_review(window):
    win, api = window
    win.nav.setCurrentRow(3)
    assert [r.item["id"] for r in win.model.rows] == ["g", "h"]
    win.table.selectRow(1)
    win.inspect.click()
    win.remove.click()
    assert not api.actions
    win.back.click()
    assert not api.actions
    win.inspect.click()
    win.remove.click()
    win.accept_change.click()
    _wait(win)
    assert api.actions[0]["before"]["id"] == "h"
    assert api.actions[0]["kind"] == "delete"


def test_read_only_safari_and_no_reverse_smart_sync(window):
    win, api = window
    win.swap.click()
    assert not win.smart.isEnabled()
    win.swap.click()
    win.smart.click()
    assert not api.rules
    win.accept_change.click()
    _wait(win)
    assert api.rules == [["safari", "edge"]]
    win.nav.setCurrentRow(6)
    win.inspect.click()
    assert win.address.isReadOnly() and win.save.isHidden() and win.remove.isHidden()
    win._save()
    win._delete()
    assert not api.actions


def test_manual_add_chosen_folder_and_invalid_scheme(window):
    win, api = window
    win.nav.setCurrentRow(8)
    win.add.click()
    win.name.setText("Plan")
    win.address.setText("file:///example/path")
    win.save.click()
    assert win.pages.currentWidget() == win.editor
    win.address.setText("https://example.invalid/plan?q=1#top")
    win.edit_folder.setCurrentIndex(1)
    win.save.click()
    _wait(win)
    assert win.pages.currentWidget() == win.home
    assert api.actions[0]["after"]["folder"] == "books"
    assert api.actions[0]["profile"] == "other"


def test_history_and_undo(window):
    win, api = window
    win.nav.setCurrentRow(4)
    win.inspect.click()
    _wait(win)
    assert win.summary.rowCount() == 2 and win.accept_change.isHidden()
    win.back.click()
    win.undo.click()
    win.accept_change.click()
    _wait(win)
    assert api.actions == ["abc"]


def test_no_profiles_and_late_signout(app):
    api = Demo()
    api.profiles.clear()
    win = bw.BookmarksWindow(organizer=api, palette=theme.palette("light"))
    win.show()
    _wait(win)
    assert win.empty.isVisible() and not win.export.isEnabled()
    gate = threading.Event()
    original = Demo().snapshot
    api.snapshot = lambda: (gate.wait(2), original())[1]
    win.refresh()
    win.clear()
    gate.set()
    assert win.closed and not win.profiles and win.nav.count() == 0
    assert win._data is None and win.api is None
    QTest.qWait(30)


def test_filtering_discards_hidden_selection_and_untrusted_text(window):
    win, api = window
    api.profiles[0]["items"][0]["title"] = "<img src='//host/path'>"
    win.refresh()
    _wait(win)
    win.nav.setCurrentRow(1)
    win.select.click()
    win.search.setText("guide")
    win._populate()
    assert win.model.rowCount() == 1 and not win.model.picks
    assert "<img" not in win.model.data(win.model.index(0, 0), Qt.ToolTipRole)
    win.search.clear()
    win._populate()
    win.table.setFocus()
    QTest.keyClick(win.table, Qt.Key_Space)
    assert win.model.picks == {0}


@pytest.mark.parametrize("mode", ["light", "dark", "oled", "stealth", "oled_stealth"])
def test_palette_and_small_work_area(window, mode):
    win, _ = window
    win.apply_palette(theme.palette(mode))
    win.resize(683, 336)
    QApplication.processEvents()
    assert win.width() <= 683 and win.height() <= 336
    assert win.title_bar is not None
    assert not win.grab().isNull()


def test_root_relative_paths_and_browser_spelling():
    local = _profile("edge", "Edge", [_item("1", "A", ""), _item("2", "B", "read", "books")])
    safari = _profile("safari", "Safari", copy.deepcopy(local["items"]))
    safari["folders"] = {"root": "Safari", "books": "Safari / Books"}
    safari["items"][0]["url"] = "https://example.invalid"
    assert list(bw._compare(safari, local)) == []
    safari["items"][0]["url"] += "#new"
    assert len(list(bw._compare(safari, local))) == 2


def test_connected_profiles_with_equal_labels_get_distinct_names():
    first, second = _profile("a", "Edge", []), _profile("b", "Edge", [])
    names = bw._profiles(dict(profiles=[first, second]))
    assert bw._name(names["a"]) != bw._name(names["b"])


def test_whole_scope_shows_actual_default_destination(window):
    win, api = window
    api.profiles[1].update(scope="Everything", defaultFolder="root", folders={"root": "Other bookmarks"})
    win.refresh()
    _wait(win)
    win.smart.click()
    assert "Other bookmarks" in win.detail.text()
    win.back.click()
    win.select.click()
    win.review.click()
    assert all(row.cells[1] == "Other bookmarks" for row in win.summary.rows)


def test_restore_only_selected_items_after_second_review(window, monkeypatch):
    win, api = window
    snapshot = api.snapshot
    monkeypatch.setattr(api, "snapshot", lambda: dict(snapshot(), versions=[
        dict(token="one", profile="edge", time=1775012000, count=2),
        dict(token="two", profile="other", time=1775012000, count=1)]))

    def missing(token):
        assert token == "one"
        return [dict(profile="edge", before=None, kind="add", after=dict(
            title="Missing " + slug, folder="books", url="https://example.invalid/" + slug))
            for slug in ["first", "second"]]

    api.missing = missing
    win.refresh()
    _wait(win)
    win.nav.setCurrentRow(7)
    win.backups.click()
    assert win.version.count() == 1
    win.accept_change.click()
    _wait(win)
    assert not win.accept_change.isEnabled()
    win.summary.setData(win.summary.index(1, 0), Qt.Checked, Qt.CheckStateRole)
    win.accept_change.click()
    assert not api.actions
    assert win.summary.rowCount() == 1
    assert win.summary.rows[0].cells[1] == "Reading / Books"
    win.accept_change.click()
    _wait(win)
    assert api.actions == [missing("one")[1]]


def test_invalid_review_does_not_reach_queue(window):
    win, api = window
    win.nav.setCurrentRow(7)
    win.add.click()
    win.address.setText("https://secret@example.invalid/private")
    win.name.setText("Test")
    win.save.click()
    assert win.pages.currentWidget() == win.editor
    assert not api.actions
