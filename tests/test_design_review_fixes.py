"""Fixes from the full design review of December 2026 (one test or more per finding). Made-up data only."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer

from skyfold import i18n
from skyfold.i18n import t
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


@pytest.fixture(autouse=True)
def _english():
    yield
    i18n.set_language("en")
    # the windows these tests opened are gone before the next file's tests run (a dialog closed but
    # not deleted could be reached later from a queued event)
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is not None:
        for w in app.topLevelWidgets():
            w.close()
            w.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
    import gc

    gc.collect()


# --- 6. the panel, the tray menu and the tooltip give one answer about pending deletions -----------------

def _controller(pending):
    seen = {}
    review = SimpleNamespace(visible=None)
    review.setVisible = lambda v: setattr(review, "visible", v)
    ctl = SimpleNamespace(state="idle", _pending=pending, anim=QTimer(), m_review=review,
                          flyout=SimpleNamespace(set_state=lambda *a: None),
                          m_status=SimpleNamespace(setText=lambda v: seen.__setitem__("menu", v)),
                          menu=SimpleNamespace(set_state=lambda v: seen.__setitem__("tone", v)),
                          tray=SimpleNamespace(setToolTip=lambda v: seen.__setitem__("tip", v),
                                               setIcon=lambda _i: None))
    return ctl, seen, review


@pytest.mark.parametrize("lang", ["en", "de"])
def test_pending_deletions_are_named_in_the_menu_and_tooltip(qapp, lang):  # noqa: F811
    from skyfold import app

    i18n.set_language(lang)
    ctl, seen, review = _controller(pending=[("pc", 9)])
    app.Controller._on_state(ctl, "idle", t("Everything is in sync."))
    assert seen["menu"] == t("Waiting for your OK")
    assert t("Waiting for your OK") in seen["tip"] and t("Everything is in sync") not in seen["tip"]
    assert seen["tone"] == "attention" and review.visible is True


def test_without_pending_deletions_the_menu_says_in_sync(qapp):  # noqa: F811
    from skyfold import app

    ctl, seen, review = _controller(pending=None)
    app.Controller._on_state(ctl, "idle", t("Everything is in sync."))
    assert seen["menu"] == t("Everything is in sync") and review.visible is False


# --- 13. a Drive error stays on the Drive row -------------------------------------------------------------

def _dot(row) -> bool:
    """A row's dot is there only when the service needs attention."""
    return not row.dot.isHidden()


def test_a_drive_error_marks_only_the_drive_row(qapp):  # noqa: F811
    from skyfold.ui import flyout, theme

    f = flyout.Flyout(theme.palette("dark"))
    f.set_stats({"photos": 3, "drive_enabled": True, "notes_enabled": True,
                 "last_sync": "2026-12-01T08:00:00+00:00"})
    f.set_error_areas(["drive"])
    f.set_state("error", "Drive: couldn't read 2 folders")
    assert not _dot(f.row_photos) and not _dot(f.row_notes)
    assert _dot(f.row_drive)
    assert t("Sync problem") in f.row_drive.accessibleName()
    f.set_error_areas([])  # the whole app (e.g. the sync folder is missing): every row
    assert _dot(f.row_photos)
    f.close()


def test_the_worker_names_the_service_of_an_error(qapp):  # noqa: F811
    import threading

    from skyfold import worker

    sent = []
    w = SimpleNamespace(_state_lock=threading.Lock(), _drive_ui=("idle", ""), _last_state=("idle", ""),
                        errorAreas=SimpleNamespace(emit=lambda a: sent.append(("areas", a))),
                        stateChanged=SimpleNamespace(emit=lambda *a: sent.append(("state", a))))
    worker.SyncWorker._set_state(w, "error", "Notes: couldn't read", areas=["notes"])
    assert sent[-2] == ("areas", ["notes"])
    worker.SyncWorker._set_state(w, "error", "2 folders couldn't be read", "drive")
    assert sent[-2] == ("areas", ["notes", "drive"])  # (the app's error is shown; Drive's too)
    worker.SyncWorker._set_state(w, "idle", "")
    worker.SyncWorker._set_state(w, "error", "folder missing")
    assert sent[-2] == ("areas", [])  # an app-wide problem: every row


# --- 14. a problem's whole text is one Tab away ---------------------------------------------------------

def test_a_problem_on_the_card_has_a_details_button(qapp, monkeypatch):  # noqa: F811
    from PySide6.QtCore import Qt

    from skyfold.ui import dialogs, flyout, theme

    f = flyout.Flyout(theme.palette("dark"))
    message = t("Can't access the sync database. Check free disk space and try Sync now.")
    f.set_state("error", message)
    f.show()
    assert f.details_btn.isVisibleTo(f) and f.details_btn.focusPolicy() & Qt.TabFocus
    shown = {}
    monkeypatch.setattr(dialogs, "choose", lambda *a, **k: shown.update(text=a[2], detail=k["detail"]) or "again")
    asked = []
    f.syncNow.connect(lambda: asked.append(1))
    f.details_btn.click()
    assert shown["detail"] == message and "disk" in shown["text"].lower() and asked
    f.set_state("idle", "")
    assert not f.details_btn.isVisibleTo(f)
    f.close()


# --- 40 / 41. counts are never cut in the middle; one card shape for a sync pass -------------------------

def test_a_narrow_service_row_drops_the_size_before_the_counts(qapp):  # noqa: F811
    from skyfold.ui import flyout, theme

    i18n.set_language("de")
    f = flyout.Flyout(theme.palette("dark"))
    f.set_stats({"photos": 128456, "videos": 3412, "bytes": 86_400_000_000, "drive_enabled": True,
                 "drive_files": 30065, "drive_bytes": 12 * 10**9, "last_sync": "2026-12-01T08:00:00+00:00",
                 "drive_last_sync": "2026-12-01T08:00:00+00:00"})
    f.row_photos.resize(230, f.row_photos.height())
    f.row_photos._fit_detail()
    text = f.row_photos.detail.text()
    assert not f.row_photos.detail.clipped() or "Videos" in text
    if text != f.row_photos._detail_full:  # the shorter line: both counts whole, the size in the tooltip
        assert text == t("{photos} photos · {videos} videos", photos="128.456", videos="3.412")
        assert f.row_photos._detail_full in f.row_photos.toolTip()
    f.row_photos.resize(600, f.row_photos.height())
    f.row_photos._fit_detail()
    assert f.row_photos.detail.text() == f.row_photos._detail_full
    f.close()


def test_sync_passes_are_parted_by_the_same_line_in_both_places():
    import inspect

    from skyfold.ui import activity_window, flyout, theme, tokens

    for mode in ("light", "dark", "oled", "stealth", "oled_stealth"):
        line = flyout.pass_line(theme.palette(mode))
        assert abs(line.alphaF() - tokens.COMPONENT["line_alpha"]) < 0.01
    assert "pass_line(self.c)" in inspect.getsource(flyout.ActivityRow)
    assert "pass_line(c)" in inspect.getsource(activity_window._Rows)


# --- 2. uploads say what they send and ask first ----------------------------------------------------------

@pytest.mark.parametrize("answer", ["yes", "no", None])
def test_turning_on_uploads_asks_with_the_folder_and_cancel_saves_nothing(qapp, tmp_path, monkeypatch, answer):  # noqa: F811
    from skyfold.config import Settings
    from skyfold.ui import dialogs, theme

    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: None)
    s = Settings(photos_dir=str(tmp_path / "Photos"), photos_dir_confirmed=True, photos_upload=False)
    d = dialogs.SettingsDialog(s, theme.DARK)
    asked = []
    monkeypatch.setattr(dialogs, "choose", lambda *a, **k: asked.append((a[2], k)) or answer)
    saved = []
    d.changed.connect(lambda: saved.append(d.result_settings().photos_upload))
    try:
        d.show()
        d.upload.click()  # (click, Space and a tap all go through the switch's next state)
        assert asked and asked[0][1]["detail"] == d.dir.text() and asked[0][1]["default"] == "no"
        assert "already" in asked[0][0]
        assert d.upload.isChecked() == (answer == "yes")
        import time
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            qapp.processEvents()
        assert (saved[-1:] == [True]) if answer == "yes" else (True not in saved)
        asked.clear()
        if answer == "yes":
            d.upload.click()  # turning it off asks nothing
            assert not asked and not d.upload.isChecked()
    finally:
        d.close()


# --- 3 / 24. both deletion questions reachable; the answer sent is named ---------------------------------

def _two_way():
    from tests.test_audit_dialogs import _pending

    return _pending(7, 9, "drive")


def test_a_short_screen_asks_one_deletion_question_at_a_time(qapp, monkeypatch):  # noqa: F811
    from skyfold.ui import dialogs, theme

    monkeypatch.setattr(dialogs, "_room_for", lambda w: 300)
    d = dialogs.PendingDialog(_two_way(), theme.LIGHT, limit=5)
    sent = []
    d.decided.connect(lambda what, ids: sent.append((what, len(ids))))
    try:
        d.show()
        first, second = d._holders
        assert d._stepping and first.isVisibleTo(d) and not second.isVisibleTo(d)
        assert d._titles[0].text().startswith(t("{n} of {total}", n=1, total=2))
        keep = next(b for b in first.findChildren(dialogs.QPushButton) if b.objectName() == "Primary")
        keep.click()
        assert sent == [("reject", 7)] and second.isVisibleTo(d) and not first.isVisibleTo(d)
        assert d.isVisible()  # the second question is still open
    finally:
        d.close()


def test_a_tall_screen_shows_both_and_names_the_answer_sent(qapp, monkeypatch):  # noqa: F811
    from skyfold.ui import dialogs, theme

    monkeypatch.setattr(dialogs, "_room_for", lambda w: 4000)
    d = dialogs.PendingDialog(_two_way(), theme.LIGHT, limit=5)
    try:
        d.show()
        assert not getattr(d, "_stepping", False)
        first = d._holders[0]
        yes = next(b for b in first.findChildren(dialogs.QPushButton) if b.objectName() == "Danger")
        yes.click()
        label = next(lb for lb in first.findChildren(dialogs.QLabel) if lb.text().startswith(t("Answer sent: {answer}", answer="")))
        assert yes.text() in label.text() and not yes.isVisible()
    finally:
        d.close()


# --- 11. every folder that stops syncing is listed --------------------------------------------------------

def test_a_message_lists_every_item(qapp):  # noqa: F811
    from skyfold.ui import dialogs, theme

    names = [f"Made-up folder {i}" for i in range(8)]
    d = dialogs.MessageDialog(None, "iCloud Drive", "They stay in iCloud either way.", heading="8 folders",
                              items=names, buttons=[("cancel", "Cancel", "cancel"), ("keep", "Keep", "primary")],
                              palette=theme.DARK)
    try:
        assert d.items.count() == 8 and [d.items.item(i).text() for i in range(8)] == names
    finally:
        d.close()


def test_unsynced_folders_go_to_the_question_whole(qapp, tmp_path, monkeypatch):  # noqa: F811
    from skyfold import drive_engine
    from skyfold.config import Settings
    from skyfold.ui import dialogs, theme

    gone = [f"Folder {i}" for i in range(8)]
    monkeypatch.setattr(drive_engine, "unsynced_local_dirs", lambda *a: gone)
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: None)
    d = dialogs.SettingsDialog(Settings(photos_dir=str(tmp_path / "P"), photos_dir_confirmed=True), theme.DARK)
    seen = {}
    monkeypatch.setattr(dialogs, "choose", lambda *a, **k: seen.update(k) or "keep")
    try:
        assert d._ask_about_unsynced(str(tmp_path / "Drive"))
        assert seen["items"] == gone and seen["default"] == "keep"
    finally:
        d.close()


# --- 15 / 19 / 22 / 25. Settings words and the version under the tabs ------------------------------------

def test_the_version_is_left_out_when_it_would_cover_the_last_tab(qapp):  # noqa: F811
    from skyfold.ui import settings_parts, theme

    tabs = settings_parts.SettingsTabs("Skyfold", "Settings", "1.5.2", theme.DARK)
    for name in ("General", "Photos", "Drive", "Notes", "Bookmarks", "About"):
        tabs.add(name, "info")
    tabs.resize(200, tabs.needed_height() - 30)
    assert not tabs.version_shown()
    tabs.grab()  # (painted without it)
    tabs.resize(200, tabs.needed_height() + 10)
    assert tabs.version_shown()


def test_notifications_off_is_named_for_what_it_still_shows(qapp, tmp_path, monkeypatch):  # noqa: F811
    from skyfold.config import Settings
    from skyfold.ui import dialogs, theme

    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: None)
    d = dialogs.SettingsDialog(Settings(photos_dir=str(tmp_path / "P"), photos_dir_confirmed=True), theme.DARK)
    try:
        assert d.notif.itemText(d.notif.findData("off")) == t("Important only")
    finally:
        d.close()


# --- 8. the large mark steps aside on a short screen ------------------------------------------------------

def test_the_sign_in_top_is_compact_on_a_short_screen(qapp, monkeypatch):  # noqa: F811
    from skyfold.ui import dialogs, theme

    monkeypatch.setattr(dialogs.Hero, "_short_screen", classmethod(lambda cls: True))
    hero = dialogs.Hero(theme.DARK, 0)
    hero.set_text("Sign in to iCloud", "Your password is only used to sign in.", 0)
    assert hero.compact and not hero.logo.isVisibleTo(hero)
    tall = dialogs.Hero(theme.DARK, 0)
    tall.set_compact(False)
    assert tall.logo.isVisibleTo(tall)
    assert hero.sizeHint().height() < tall.sizeHint().height() - 60


# --- 21. the Drive chooser reads the top folders again in place -------------------------------------------

def test_the_drive_chooser_offers_try_again(qapp, monkeypatch):  # noqa: F811
    from skyfold.ui import dialogs, theme

    calls = []

    def fake_run(fetch, done, fail):
        calls.append(1)
        if len(calls) == 1:
            fail("no connection")
        else:
            done(([], False))
        return SimpleNamespace(cancel=lambda: None)

    monkeypatch.setattr(dialogs, "run_async", fake_run)
    d = dialogs.DriveFoldersDialog(None, theme.DARK, lambda: object())
    try:
        d.show()
        assert d.retry.isVisibleTo(d) and "no connection" in d.info.text()
        d.retry.click()
        assert len(calls) == 2 and not d.retry.isVisibleTo(d)
    finally:
        d.close()
