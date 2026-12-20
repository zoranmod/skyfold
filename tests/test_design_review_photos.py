"""Photos window fixes from the December 2026 design review. Made-up photos only."""
from __future__ import annotations

import pytest

from skyfold import i18n
from skyfold.i18n import t
from tests.test_photos_window import made_up, pump, qapp, window  # noqa: F401


@pytest.fixture(autouse=True)
def _english():
    yield
    i18n.set_language("en")


def _select(w, ids):
    rows = [r for r, it in enumerate(w.model.items) if it.asset_id in ids]
    w.set_selecting(True)
    w._select_rows(rows)
    w._selection_changed()


# --- 5. the selection bar's heart says what it will do --------------------------------------------------

def test_the_heart_button_says_add_or_remove(qapp, made_up):  # noqa: F811
    w = window(qapp, made_up)
    try:
        _select(w, {"A1", "A7"})  # both favourites already
        assert w.fav_btn.text() == t("Remove from Favourites")
        _select(w, {"A1", "A3"})  # mixed: the missing hearts are filled
        assert w.fav_btn.text() == t("Add to Favourites")
        asked = []
        w.favoriteRequested.connect(lambda ids, v: asked.append((sorted(ids), v)))
        w.favorite_selected()
        assert asked == [(["A3"], True)] and w.fav_btn.text() == t("Remove from Favourites")
    finally:
        w.close()


# --- 12. a refused heart is undone in the open Info too -------------------------------------------------

def test_info_follows_a_refused_heart(qapp, made_up):  # noqa: F811
    w = window(qapp, made_up)
    try:
        row = next(r for r, it in enumerate(w.model.items) if it.asset_id == "A3")
        w.open_viewer(row)
        w._show_info(True)
        filled = []
        real = w._fill_info
        w._fill_info = lambda it: (filled.append(it.favorite), real(it))
        it = w.viewer_items[w.viewer_row]
        w.set_favorite([it], True)
        w.favorite_result(["A3"], True, ["A3"], "no network")
        assert filled and filled[-1] is False
    finally:
        w.close()


# --- 4. a Delete that partly fails says both, and keeps what is left selected ----------------------------

def test_a_mixed_delete_reports_both_and_keeps_the_failed_selected(qapp, made_up):  # noqa: F811
    w = window(qapp, made_up)
    try:
        _select(w, {"A3", "A5", "A6"})
        w._deleted(["A3", "A5"], [("A6", "the file is in use")])
        text = w.toast.text()
        assert t("{n} items moved to the Recycle Bin", n=2) in text and "IMG_106" in text
        assert [i.asset_id for i in w.chosen_items()] == ["A6"]
    finally:
        w.close()


# --- 9. Tab alone shows the focus ring --------------------------------------------------------------------

def test_the_first_tab_turns_on_the_focus_ring(qapp, made_up):  # noqa: F811
    w = window(qapp, made_up)
    try:
        assert not w.keyboard_used
        w.focusNextPrevChild(True)
        assert w.keyboard_used
    finally:
        w.close()


# --- 10. Info scrolls and copies the path -----------------------------------------------------------------

def test_info_scrolls_and_copies_the_path(qapp, made_up):  # noqa: F811
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QScrollArea

    w = window(qapp, made_up)
    try:
        w.resize(900, 360)  # a short window: the details are taller than it
        w.open_viewer(5)
        w._show_info(True)
        qapp.processEvents()
        assert isinstance(w.info, QScrollArea)
        assert w.info_text.textInteractionFlags() & Qt.TextSelectableByKeyboard
        assert w.copy_path_btn.isVisibleTo(w)
        w.copy_path_btn.click()
        assert QApplication.clipboard().text() == str(w.viewer_items[w.viewer_row].files[0])
    finally:
        w.close()


# --- 26 / 29. readable small counts in Light; no sideways bar under the albums ----------------------------

def test_small_counts_in_light_use_the_quiet_text_role(qapp):  # noqa: F811
    from PySide6.QtGui import QColor

    from skyfold.ui import pills, theme

    c = theme.palette("light")
    assert pills._tokens(c, False)["text3"] == QColor(c["muted2"])


def test_the_sidebar_never_scrolls_sideways(qapp, made_up):  # noqa: F811
    from PySide6.QtCore import Qt

    w = window(qapp, made_up)
    try:
        assert w.side.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff
    finally:
        w.close()


# --- 7. the library windows fit a short work area ---------------------------------------------------------

@pytest.mark.parametrize("which", ["photos", "activity"])
def test_library_windows_never_ask_for_more_than_the_work_area(qapp, made_up, which, monkeypatch):  # noqa: F811
    from PySide6.QtCore import QRect

    from skyfold.ui.library_frame import LibraryDialog

    small = type("S", (), {"availableGeometry": lambda self: QRect(0, 0, 683, 336)})()
    monkeypatch.setattr(LibraryDialog, "screen", lambda self: small)
    if which == "photos":
        w = window(qapp, made_up)
    else:
        from skyfold.ui import theme
        from skyfold.ui.activity_window import ActivityDialog

        w = ActivityDialog(theme.palette("dark"), made_up[1].parent / "missing.sqlite3")
        w.show()
    try:
        w._apply_floor()
        assert w.minimumHeight() <= 336 and w.minimumWidth() <= 683
    finally:
        w.close()


# --- 17. the picture on screen has a name ---------------------------------------------------------------

def test_the_viewer_names_the_picture(qapp, made_up):  # noqa: F811
    w = window(qapp, made_up)
    try:
        w.open_viewer(3)
        it = w.viewer_items[w.viewer_row]
        assert it.name in w.picture.accessibleName()
    finally:
        w.close()



def test_held_enter_on_the_viewer_picture_does_not_keep_toggling(qapp):
    """Enter opens the viewer from the grid; its auto-repeat on the picture must not flip the bars."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent

    from skyfold.ui import photos_window

    pic = photos_window.Picture(None)
    clicks = []
    pic.clicked.connect(lambda *_: clicks.append(1))
    pic.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier, "", True))
    assert clicks == []
    pic.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier))
    assert clicks == [1]
