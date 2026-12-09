"""The pre-release audit of the Sky family version: a refused change resets nothing, a number is applied
only when whole, values set by hand stay, an unplugged drive blocks only its own folder, the note's
time and hover, one note never in another's glass, the bell list read safely, Stealth's tray icon on a
light taskbar, the Settings tabs for screen readers. Made-up settings and paths only."""

from __future__ import annotations

import json
import time

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QFocusEvent
from PySide6.QtWidgets import QApplication

from skyfold.config import Settings
from skyfold.ui import dialogs, icons, theme, toast
from skyfold.ui.notices import NoticeLog
from skyfold.ui.toast import Toasts
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


def _settle(app, ms: int = 0) -> None:
    end = time.monotonic() + ms / 1000
    while True:
        for _ in range(5):
            app.processEvents()
        if time.monotonic() >= end:
            return
        time.sleep(0.02)


def _dialog(s: Settings, monkeypatch):
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: None)
    d = dialogs.SettingsDialog(s, theme.DARK)
    d.applied = []
    d.changed.connect(lambda: d.applied.append((d.result_settings(), d.reset_state, d.reset_drive)))
    return d


# Settings ----------------------------------------------------------------------------------------
def test_a_refused_change_leaves_no_reset_behind(qapp, tmp_path, monkeypatch):  # noqa: F811
    """A new Drive folder that the notes check then refused must not reset Drive later (on any change)."""
    monkeypatch.setattr(dialogs, "check_photos_dir", lambda path: (None, None))
    s = Settings(photos_dir=str(tmp_path / "Photos"), photos_dir_confirmed=True, drive_enabled=True,
                 drive_dir=str(tmp_path / "Drive"), notes_enabled=True, notes_dir=str(tmp_path / "Shared" / "Notes"))
    d = _dialog(s, monkeypatch)
    monkeypatch.setattr(d, "_check_folder", lambda new, old, title: True if new != old else False)
    try:
        d.drive_dir.setText(str(tmp_path / "Shared"))  # the notes folder is inside it: refused
        _settle(qapp)
        assert not d.applied and d.drive_dir.text() == str(tmp_path / "Drive")
        assert not d.reset_drive and not d.reset_state
        d.drive_on.setChecked(False)
        _settle(qapp, 300)
        assert d.applied and d.applied[-1][2] is False  # Drive switched off: nothing of it reset
    finally:
        d.close()


def test_a_number_is_applied_only_when_whole(qapp, tmp_path, monkeypatch):  # noqa: F811
    d = _dialog(Settings(photos_dir=str(tmp_path / "P"), photos_dir_confirmed=True, delete_threshold=50), monkeypatch)
    try:
        for half in ("", "0"):
            d.threshold.setText(half)
            _settle(qapp, 900)
            assert not d.applied
        d.videos.setChecked(not d.videos.isChecked())  # another change while the field is half-typed
        _settle(qapp, 300)
        assert d.applied[-1][0].delete_threshold == 50  # (not the 1 a half-typed field clamps to)
        d.threshold.focusOutEvent(QFocusEvent(QEvent.FocusOut, Qt.TabFocusReason))  # leaving the field
        assert d.threshold.text() == "50"  # (Qt sends no editingFinished for a half-typed number)
        d.threshold.setText("120")
        _settle(qapp, 900)
        assert d.applied and d.applied[-1][0].delete_threshold == 120
    finally:
        d.close()


def test_values_set_by_hand_stay(qapp, tmp_path, monkeypatch):  # noqa: F811
    s = Settings(photos_dir=str(tmp_path / "P"), photos_dir_confirmed=True)
    s.speed_limit_mb, s.poll_minutes, s.upload_buffer_mb = 3, 7, 12
    d = _dialog(s, monkeypatch)
    try:
        d.videos.setChecked(not d.videos.isChecked())
        _settle(qapp, 300)
        got = d.applied[-1][0]
        assert (got.speed_limit_mb, got.poll_minutes, got.upload_buffer_mb) == (3, 7, 12)
        d.limit.setCurrentIndex(d.limit.findData(0))  # (already showing "No limit": pick another, then back)
        other = next(i for i in range(d.limit.count()) if d.limit.itemData(i) != 3 and i != d.limit.currentIndex())
        d.limit.setCurrentIndex(other)
        _settle(qapp, 300)
        assert d.applied[-1][0].speed_limit_mb == d.limit.itemData(other)
    finally:
        d.close()


def test_an_unplugged_drive_blocks_only_its_own_folder(qapp, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(dialogs, "check_photos_dir", lambda path: ("Drive X: is not available.", None))
    d = _dialog(Settings(photos_dir=str(tmp_path / "P"), photos_dir_confirmed=True, notes_enabled=True,
                         notes_dir=str(tmp_path / "Notes")), monkeypatch)
    try:
        d.theme.setCurrentIndex(d.theme.findData("oled"))
        _settle(qapp, 300)
        assert d.applied and d.applied[-1][0].theme == "oled"
    finally:
        d.close()


def test_start_with_windows_that_failed_is_shown_off(qapp, tmp_path, monkeypatch):  # noqa: F811
    d = _dialog(Settings(photos_dir=str(tmp_path / "P"), photos_dir_confirmed=True), monkeypatch)
    try:
        d.autostart.setChecked(True)
        _settle(qapp, 300)
        n = len(d.applied)
        d.keep_autostart(False)
        _settle(qapp, 300)
        assert not d.autostart.isChecked() and d.s.start_with_windows is False
        assert len(d.applied) == n  # (putting it back is not another change)
    finally:
        d.close()


def test_tabs_say_which_one_is_chosen(qapp, tmp_path, monkeypatch):  # noqa: F811
    d = _dialog(Settings(photos_dir=str(tmp_path / "P"), photos_dir_confirmed=True), monkeypatch)
    try:
        d.nav.set_current(1)
        name = d.nav.tabs[1][0]
        assert name in d.nav.accessibleName()
        assert d.nav.accessibleDescription().startswith("2 of ")
    finally:
        d.close()


# the note --------------------------------------------------------------------------------------------
def _loud() -> None:
    return None


@pytest.fixture
def still(monkeypatch):
    monkeypatch.setattr(toast, "animations_on", lambda: False)


def test_a_new_note_replaces_the_old_at_once(qapp, still):  # noqa: F811
    toasts = Toasts(theme.DARK, quiet=_loud)
    try:
        old = toasts.show("Photos synced", "Downloaded: 2")
        new = toasts.show("Drive synced", "Uploaded: 1")
        assert not old.isVisible() and toasts.visible() == [new]
        assert not new.isVisible()  # a moment later: Windows first draws the screen without the old one
        _settle(qapp, toast.GONE_MS + 100)
        assert new.isVisible()
    finally:
        toasts.close_all()
        _settle(qapp)


def test_saved_never_replaces_a_note_that_asks(qapp, still):  # noqa: F811
    toasts = Toasts(theme.DARK, quiet=_loud)
    try:
        ask = toasts.show("Sign-in required", "Sign in again.", actions=[("Sign in", lambda: None)])
        assert toasts.saved() is None and toasts.visible() == [ask]
    finally:
        toasts.close_all()
        _settle(qapp)


def test_the_note_keeps_its_time_after_the_pointer(qapp, still, monkeypatch):  # noqa: F811
    monkeypatch.setattr(toast, "hold_ms", lambda detail, button=False: 5000)
    toasts = Toasts(theme.DARK, quiet=_loud)
    try:
        card = toasts.show("Photos synced", "Downloaded: 2")
        edge = QPointF(2, 2)  # the clear room for the shadow: not the note
        QApplication.sendEvent(card, QEnterEvent(edge, edge, card.mapToGlobal(edge)))
        assert not card.hovered
        p = QPointF(toast.M + 10, toast.M + 10)
        QApplication.sendEvent(card, QEnterEvent(p, p, card.mapToGlobal(p)))
        assert card.hovered
        QApplication.sendEvent(card, QEvent(QEvent.Leave))
        assert card.remaining() > toast.LINGER_MS  # not cut to the short linger
        assert card.inside is not None
    finally:
        toasts.close_all()
        _settle(qapp)


def test_a_clicked_note_goes_before_its_action(qapp, still):  # noqa: F811
    toasts = Toasts(theme.DARK, quiet=_loud)
    seen = []
    try:
        card = toasts.show("Photos synced", "Downloaded: 2", on_click=lambda: seen.append(list(toasts.cards)))
        card.clicked.emit()
        assert not seen and not card.isVisible() and not toasts.cards
        _settle(qapp, toast.GONE_MS + 100)
        assert seen == [[]]  # the panel opened by the click never sees the note in its glass
    finally:
        toasts.close_all()
        _settle(qapp)


# the bell, the tray ------------------------------------------------------------------------------------
@pytest.mark.parametrize("unseen", ['"x"', "NaN", "[1]", '{"a": 1}'])
def test_a_damaged_bell_file_never_stops_skyfold(tmp_path, unseen):
    path = tmp_path / "notifications.json"
    item = {"title": "Photos synced", "text": "Downloaded: 2", "icon": "photos", "ts": ""}
    path.write_text('{"items": [' + json.dumps(item) + '], "unseen": ' + unseen + "}", encoding="utf-8")
    log = NoticeLog(path)
    assert [n.title for n in log.items] == ["Photos synced"] and log.unseen == 0


def test_stealth_tray_icon_shows_on_a_light_taskbar(qapp, monkeypatch):  # noqa: F811
    monkeypatch.setattr(icons, "LOGO_MONO", True)
    monkeypatch.setattr(icons, "TRAY_STYLE", "colour")
    img = icons.tray_icon("idle", light_taskbar=True).pixmap(32, 32).toImage()
    seen = [img.pixelColor(x, y) for x in range(32) for y in range(32) if img.pixelColor(x, y).alpha() > 200]
    assert seen and max(c.lightness() for c in seen) < 100  # dark on the light taskbar


# The second audit ----------------------------------------------------------------------------------
def test_a_number_with_a_separator_is_never_saved(qapp, tmp_path, monkeypatch):  # noqa: F811
    """"1.000" (a thousands separator) is not 1: the number in use stays."""
    d = _dialog(Settings(photos_dir=str(tmp_path / "P"), photos_dir_confirmed=True, delete_threshold=50), monkeypatch)
    try:
        for typed in ("1.000", "1,000"):
            d.threshold.setText(typed)
            d.videos.setChecked(not d.videos.isChecked())
            _settle(qapp, 300)
            assert d.applied[-1][0].delete_threshold == 50, typed
    finally:
        d.close()


def test_sign_out_is_named_sign_out(qapp, tmp_path, monkeypatch):  # noqa: F811
    d = _dialog(Settings(photos_dir=str(tmp_path / "P"), photos_dir_confirmed=True, apple_id="someone@example.invalid"),
                monkeypatch)
    try:
        out = next(b for b in d.findChildren(dialogs.QPushButton) if b.text() == dialogs.t("Sign out"))
        assert out.accessibleName() == dialogs.t("Sign out")
    finally:
        d.close()


def test_a_note_with_a_button_never_takes_over_another(qapp, still):  # noqa: F811
    """A newer note of the same kind with a button gets its own card: the button acts on its own files."""
    toasts = Toasts(theme.DARK, quiet=_loud)
    ran = []
    try:
        first = toasts.show("Photos synced", "Deleted: 2")
        second = toasts.show("Photos synced", "Downloaded: 1", actions=[("Show in folder", lambda: ran.append("new"))])
        assert second is not first and toasts.visible() == [second]
        third = toasts.show("Photos synced", "Deleted: 5")
        assert third is not second  # (the old card's button never stays on newer words)
    finally:
        toasts.close_all()
        _settle(qapp)


def test_a_long_title_never_runs_off_the_screen(qapp):  # noqa: F811
    card = toast.ToastCard("Synced " * 200, "Downloaded: 1", theme.DARK, "cloud", None,
                           [("Show " * 100, lambda: None)], 5000, ())
    try:
        assert card.note_width() < 3 * toast.MAX_DETAIL
    finally:
        card.close()


def test_the_words_before_a_path_stay(qapp):  # noqa: F811
    title, detail = toast._fonts()
    shown = toast.fit("Uploaded: Projects/Early planning/2026/Budget for the whole year final.xlsx", detail, 200)
    assert shown.startswith("Uploaded: …") and shown.endswith(".xlsx")


def test_a_bell_time_windows_cannot_show_is_dropped(tmp_path):
    path = tmp_path / "notifications.json"
    item = {"title": "Photos synced", "text": "Downloaded: 2", "icon": "photos", "ts": "0001-01-01T00:00:00"}
    path.write_text('{"items": [' + json.dumps(item) + '], "unseen": 1}', encoding="utf-8")
    log = NoticeLog(path)
    assert [n.ts for n in log.items] == [""]


def test_glass_never_stretches_over_another_screen(qapp):  # noqa: F811
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtGui import QImage

    from skyfold.ui.glass import Glass

    g = Glass()
    g._shot = QImage(1000, 800, QImage.Format_ARGB32)
    g._shot.fill(0)
    g._origin = QPoint(0, 0)
    assert g.image(QRect(100, 100, 300, 300), "dark") is not None
    assert g.image(QRect(800, 100, 300, 300), "dark") is None  # (half off the snapshot: the solid surface)
