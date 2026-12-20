"""The Sky family's Settings (Skyshot's, DESIGN.md section 10): a change applies at once, with a quiet
"Saved" note (D18); a refused change puts the controls back; Check for updates is in About (D7b); the
tabs' column and the window's size come from the tokens. Made-up settings only."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QPushButton

from skyfold.config import Settings
from skyfold.ui import dialogs, theme, toast
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


@pytest.fixture
def dlg(qapp, tmp_path):  # noqa: F811
    d = dialogs.SettingsDialog(Settings(photos_dir=str(tmp_path / "Photos"), photos_dir_confirmed=True), theme.DARK)
    applied = []
    d.changed.connect(lambda: applied.append(d.result_settings()))
    d.applied = applied
    yield d
    d.close()


def _settle(qapp) -> None:  # noqa: F811
    for _ in range(5):
        qapp.processEvents()


def test_bookmark_import_paths_are_separate_and_do_not_imply_reverse_sync(dlg):
    from PySide6.QtWidgets import QLabel

    page = dlg.stack.widget(dlg.PAGES.index("bookmarks")).widget()
    for browser, item in (("Chrome", "Bookmarks and lists"), ("Microsoft Edge", "Profiles"),
                          ("Firefox", "Ctrl+Shift+O")):
        title, = (w for w in page.findChildren(QLabel, "RowLabel") if w.text() == browser)
        hint = title.parentWidget().findChild(QLabel, "RowSub")
        assert hint.wordWrap() and item in hint.text()
    text = " ".join(w.text() for w in page.findChildren(QLabel))
    assert "never go back to Safari" in text
    assert "Importing again can add duplicates" in text
    assert "Keep personal links outside it" in text


def test_there_is_no_save_or_cancel(dlg):
    words = {b.text() for b in dlg.findChildren(QPushButton)}
    assert dialogs.t("Save") not in words and dialogs.t("Cancel") not in words


def test_a_switch_applies_at_once(qapp, dlg):  # noqa: F811
    was = dlg.s.include_videos
    dlg.videos.setChecked(not was)
    _settle(qapp)
    assert len(dlg.applied) == 1 and dlg.applied[0].include_videos is (not was)
    assert dlg.s.include_videos is (not was)  # (what the window now compares against)
    dlg.theme.setCurrentIndex(dlg.theme.findData("oled"))
    _settle(qapp)
    assert len(dlg.applied) == 2 and dlg.applied[1].theme == "oled"


def test_result_settings_is_a_copy(dlg):
    first = dlg.result_settings()
    first.include_videos = not first.include_videos
    assert dlg.result_settings().include_videos != first.include_videos


def test_a_refused_change_puts_the_controls_back(qapp, dlg, monkeypatch):  # noqa: F811
    warned = []
    monkeypatch.setattr(dialogs, "warn", lambda parent, title, message, **kw: warned.append(message))
    monkeypatch.setattr(dialogs, "check_photos_dir", lambda path: ("That folder can't be used.", None))
    before = dlg.dir.text()
    dlg.dir.setText("Z:\\nowhere")
    _settle(qapp)
    assert warned and not dlg.applied
    assert dlg.dir.text() == before  # back as it was


def test_a_number_applies_after_a_short_pause(qapp, dlg):  # noqa: F811
    from PySide6.QtTest import QTest

    dlg.threshold.setText("123")
    _settle(qapp)
    assert not dlg.applied  # (typing goes on)
    QTest.qWait(900)
    assert dlg.applied and dlg.applied[-1].delete_threshold == 123


def test_updates_are_in_about(dlg):
    about = dlg.stack.widget(dlg.PAGES.index("about")).widget()
    general = dlg.stack.widget(dlg.PAGES.index("general")).widget()
    assert about.isAncestorOf(dlg.updates) and not general.isAncestorOf(dlg.updates)
    words = {b.text() for b in about.findChildren(QPushButton)}
    assert dialogs.t("Check for updates") in words


def test_the_window_and_tabs_measure_as_the_tokens_say(qapp, dlg):  # noqa: F811
    from skyfold.ui.tokens import TOKENS

    size = TOKENS["size"]["settings"]
    assert dlg.width() == size["width"] and dlg.nav.width() == size["sidebar_width"]
    r = dlg.nav.tab_rect(0)
    assert (r.width(), r.height()) == tuple(size["tab"])
    assert dlg.nav.tab_rect(1).top() - r.bottom() == size["tab_gap"]
    assert [name for name, _glyph in dlg.nav.tabs] == ["General", "Photos", "iCloud Drive", "Notes", "Bookmarks", "About"]


def test_a_click_on_a_tab_shows_it(qapp, dlg):  # noqa: F811
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    dlg.show()
    _settle(qapp)
    QTest.mouseClick(dlg.nav, Qt.LeftButton, pos=dlg.nav.tab_rect(dlg.PAGES.index("notes")).center().toPoint())
    assert dlg.stack.currentIndex() == dlg.PAGES.index("notes") and dlg.tab_title.text() == "Notes"


def test_the_saved_note(qapp, monkeypatch):  # noqa: F811
    monkeypatch.setattr(toast, "animations_on", lambda: False)
    notes = toast.Toasts(theme.DARK, quiet=lambda: None)
    try:
        note = notes.saved()
        assert note.title == "Saved" and note.detail == "" and 0 < note.remaining() <= 1500
    finally:
        notes.close_all()
        QApplication.processEvents()


def test_the_wheel_over_a_choice_scrolls_the_page_and_changes_nothing(qapp, dlg):  # noqa: F811
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    dlg.show()
    _settle(qapp)
    before = dlg.notif.currentIndex()
    centre = QPointF(dlg.notif.rect().center())
    wheel = QWheelEvent(centre, QPointF(dlg.notif.mapToGlobal(centre.toPoint())), QPoint(0, 0), QPoint(0, -120),
                        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(dlg.notif, wheel)
    _settle(qapp)
    assert dlg.notif.currentIndex() == before and not dlg.applied  # (it switched notifications off)


def test_free_space_as_file_explorer_counts_it(monkeypatch, tmp_path):
    import shutil
    from types import SimpleNamespace

    # (the owner's drive: Explorer says 315 GB for 338,723,102,720 bytes free)
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: SimpleNamespace(free=338_723_102_720, total=0, used=0))
    assert dialogs._free_text(str(tmp_path)) == "315 GB free on this drive"
    from skyfold.ui_text import disk_text

    assert disk_text(1_023_154_319_360) == "952 GB" and disk_text(684_431_216_640) == "637 GB"  # (its capacity, used)
    assert disk_text(33_872_310_272) == "31.5 GB" and disk_text(3_387_231_027) == "3.15 GB"
    assert disk_text(2 * 1024**4) == "2.00 TB"


def test_a_tall_tab_never_reaches_under_the_taskbar(qapp, dlg, monkeypatch):  # noqa: F811
    from PySide6.QtCore import QRect

    from skyfold.ui import glow

    monkeypatch.setattr(glow, "animations_on", lambda: False)
    screen = QApplication.primaryScreen()
    monkeypatch.setattr(type(screen), "availableGeometry", lambda _s: QRect(0, 0, 1920, 1040))
    dlg.show()
    dlg.show_page("about")
    _settle(qapp)
    dlg.move(600, 1040 - dlg.frameGeometry().height() - 20)  # low on the screen, on a short tab
    dlg.show_page("photos")  # a taller one
    _settle(qapp)
    assert dlg.frameGeometry().bottom() <= 1040 - 8 and dlg.y() >= 8


def test_every_tab_has_the_same_window_size(qapp, dlg, monkeypatch):  # noqa: F811
    """The window keeps one size: changing the tab never makes it grow or shrink."""
    from PySide6.QtCore import QRect

    from skyfold.ui import glow

    monkeypatch.setattr(glow, "animations_on", lambda: False)
    screen = QApplication.primaryScreen()
    monkeypatch.setattr(type(screen), "availableGeometry", lambda _s: QRect(0, 0, 1920, 1040))
    dlg.show()
    _settle(qapp)
    sizes, columns = set(), {}
    for name in dlg.PAGES:
        dlg.show_page(name)
        _settle(qapp)
        sizes.add((dlg.width(), dlg.height()))
        body = dlg.stack.currentWidget().widget()
        first = body.layout().itemAt(0).widget()
        columns[name] = first.width()  # the lines wrap at the same width on every tab
    assert len(sizes) == 1, sizes
    assert len(set(columns.values())) == 1, columns


def test_a_short_screen_keeps_the_cards_one_width(qapp, dlg, monkeypatch):  # noqa: F811
    """A tab that scrolls (a short screen) gives its scroll bar room from its margin: the text never shifts."""
    from PySide6.QtCore import QRect

    from skyfold.ui import glow

    monkeypatch.setattr(glow, "animations_on", lambda: False)
    screen = QApplication.primaryScreen()
    monkeypatch.setattr(type(screen), "availableGeometry", lambda _s: QRect(0, 0, 1280, 560))
    dlg.show()
    _settle(qapp)
    columns = {}
    for name in dlg.PAGES:
        dlg.show_page(name)
        _settle(qapp)
        _settle(qapp)
        page = dlg.stack.currentWidget()
        columns[name] = (page.widget().layout().itemAt(0).widget().width(), page.verticalScrollBar().maximum() > 0)
    assert any(scrolls for _w, scrolls in columns.values())  # (the screen is short enough)
    assert len({w for w, _s in columns.values()}) == 1, columns


@pytest.mark.parametrize("height", [1040, 600])
def test_the_cards_never_change_width_when_the_tab_changes(qapp, dlg, monkeypatch, height):  # noqa: F811
    """Not even for a moment: a tab's cards are as wide as soon as it shows as after it settles, on
    every visit (a hidden tab's stale scroll bar once changed them a little on arrival)."""
    from PySide6.QtCore import QRect

    from skyfold.ui import glow

    monkeypatch.setattr(glow, "animations_on", lambda: False)
    screen = QApplication.primaryScreen()
    monkeypatch.setattr(type(screen), "availableGeometry", lambda _s: QRect(0, 0, 1280, height))
    dlg.show()
    _settle(qapp)
    seen = set()
    for name in list(dlg.PAGES) * 2:
        dlg.show_page(name)
        qapp.processEvents()
        card = dlg.stack.currentWidget().widget().layout().itemAt(0).widget()
        seen.add((name, "arrival", card.width()))
        _settle(qapp)
        seen.add((name, "settled", card.width()))
    assert len({w for _n, _when, w in seen}) == 1, sorted(seen)


def test_only_hovered_unselected_tab_paints_a_service_tile(dlg, monkeypatch):
    from skyfold.ui import settings_parts

    calls = []
    paint = settings_parts.paint_hover

    def record(painter, slot, ink, light, surface):
        calls.append((surface, ink.name()))
        paint(painter, slot, ink, light, surface)

    monkeypatch.setattr(settings_parts, "paint_hover", record)
    dlg.nav.hover = dlg.nav.current
    dlg.nav.grab()
    assert not calls
    dlg.nav.hover = dlg.PAGES.index("photos")
    dlg.nav.grab()
    assert calls == [("settings", theme.service_color(theme.DARK, "photo"))]
