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
