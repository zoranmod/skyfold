"""Optional services use the same choices on General, their pages, the panel and the tray."""

from __future__ import annotations

import sys
from itertools import product
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QDialog

from skyfold import app, auth, bookmarks, i18n
from skyfold.config import Settings
from skyfold.ui import dialogs, flyout, placement, theme
from skyfold.worker import SyncWorker
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401
from tests.test_toasts import controller  # noqa: F401


def test_all_service_combinations_and_stale_worker_messages(controller, monkeypatch):  # noqa: F811
    ctl, _ = controller
    monkeypatch.setattr(app, "_may_read_library", lambda _: True)
    panel = ctl.flyout
    seen = []
    panel.serviceClicked.disconnect()
    panel.serviceClicked.connect(seen.append)
    for choices in product((False, True), repeat=3):
        switches = dict(zip(("drive", "notes", "bookmarks"), choices))
        for key, on in switches.items():
            setattr(ctl.settings, key + "_enabled", on)
        ctl._sync_services()
        ctl._on_stats({key + "_enabled": not on for key, on in switches.items()})
        for key, on in switches.items():
            assert ctl.m_services[key].isVisible() is on
            assert panel._services[key].isHidden() is not on
            assert panel._service_lines[key].isHidden() is not on
        assert not panel.row_photos.isHidden()
    panel.row_bookmarks.click()
    assert seen == ["bookmarks"]


def test_optional_shortcuts_never_push_quit_off_a_short_screen(controller, monkeypatch):  # noqa: F811
    ctl, _ = controller
    ctl.settings.drive_enabled = ctl.settings.notes_enabled = ctl.settings.bookmarks_enabled = True
    ctl._sync_services()
    ctl.m_review.setVisible(True)
    menu = ctl.menu
    room = 336
    menu.click = lambda: QPoint(300, 335)
    screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 683, room))
    monkeypatch.setattr(placement, "screen_at", lambda _: screen)
    menu._fit_screen()
    assert menu.sizeHint().height() <= room - 2 * placement.GAP
    assert menu.actions()[-1].isVisible() and ctl.m_review.isVisible()
    room = 1000
    menu._fit_screen()
    assert all(a.isVisible() for a in ctl.m_services.values())
    ctl.settings.bookmarks_enabled = False
    ctl._sync_services()
    menu._fit_screen()
    assert not ctl.m_services["bookmarks"].isVisible()


def test_service_switches_share_validation_and_rollback(qapp, monkeypatch, tmp_path):  # noqa: F811
    settings = Settings(photos_dir=str(tmp_path / "Photos"), photos_dir_confirmed=True,
                        drive_dir=str(tmp_path / "Drive"), notes_dir=str(tmp_path / "Notes"),
                        bookmarks_dir=str(tmp_path / "Bookmarks"))
    dlg = dialogs.SettingsDialog(settings, theme.DARK)
    applied = []
    dlg.changed.connect(lambda: applied.append(dlg.result_settings().copy()))
    monkeypatch.setattr(dlg, "_ask_what_to_sync", lambda: False)
    prompts = []

    def confirm(parent, title, text, **kwargs):
        prompts.append((text, kwargs["danger"]))
        return dialogs.QMessageBox.No if len(prompts) == 1 else dialogs.QMessageBox.Yes

    monkeypatch.setattr(dialogs, "ask", confirm)
    try:
        dlg.service_switches["drive"].click()
        dlg.flush_changes()
        assert not applied and not dlg.drive_on.isChecked() and not dlg.service_switches["drive"].isChecked()
        dlg.service_switches["bookmarks"].click()
        dlg.flush_changes()
        assert len(applied) == 1 and applied[0].bookmarks_enabled and dlg.bookmarks_on.isChecked()
        assert not prompts
        dlg.service_switches["bookmarks"].click()
        dlg.flush_changes()
        assert len(applied) == 1 and dlg.bookmarks_on.isChecked() and dlg.service_switches["bookmarks"].isChecked()
        assert len(prompts) == 1 and prompts[0][1] and "undo history" in prompts[0][0]
        dlg.bookmarks_on.click()
        dlg.flush_changes()
        assert len(applied) == 2 and not applied[-1].bookmarks_enabled
        assert not dlg.service_switches["bookmarks"].isChecked()
        dlg.notes_on.click()
        dlg.flush_changes()
        assert len(applied) == 3 and applied[-1].notes_enabled and dlg.service_switches["notes"].isChecked()
        assert len(prompts) == 2 and prompts[0] == prompts[1]
    finally:
        dlg.close()


def test_panel_bookmarks_show_only_last_success_and_forget_account(qapp, monkeypatch, tmp_path):  # noqa: F811
    worker = SyncWorker(Settings(bookmarks_enabled=True, bookmarks_dir=str(tmp_path)))
    worker.api = object()
    worker.state = SimpleNamespace(stats=lambda: {}, get=lambda key: None)
    panel = flyout.Flyout(theme.DARK)
    worker.statsChanged.connect(panel.set_stats)
    try:
        monkeypatch.setattr(bookmarks, "export", lambda *args: (tmp_path / "file", 42, False))
        assert worker._run_bookmarks([])
        worker._emit_stats()
        assert "42" in panel.row_bookmarks.accessibleName()
        when = panel._stats["bookmarks_last_sync"]

        def failed(*_args):
            raise bookmarks.BookmarksUnavailable("temporarily unavailable")

        monkeypatch.setattr(bookmarks, "export", failed)
        assert worker._run_bookmarks([])
        worker._emit_stats()
        assert panel._stats["bookmarks_last_sync"] == when
        panel.set_error_areas(["bookmarks"])
        panel.set_state("error", "temporary")
        assert i18n.t("Sync problem") in panel.row_bookmarks.accessibleName()
        assert i18n.t("Sync problem") not in panel.row_photos.accessibleName()
        worker._forget_account_views()
        worker._emit_stats()
        assert "42" not in panel.row_bookmarks.accessibleName()
        assert "bookmarks_last_sync" not in panel._stats
    finally:
        panel.close()


def test_panel_remeasures_enabled_rows_before_first_paint(qapp, monkeypatch):  # noqa: F811
    panel = flyout.Flyout(theme.DARK)
    screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 1920, 1040))
    monkeypatch.setattr(panel, "_screen", lambda: screen)
    try:
        panel.set_state("idle", "")
        panel.set_stats(dict(drive_enabled=True, notes_enabled=True, bookmarks_enabled=True))
        panel.show_at(None)
        height = panel.height()
        for _ in range(4):
            qapp.processEvents()
        assert panel.height() == height
        panel.hide()
        panel.show_at(None)
        assert panel.height() == height
    finally:
        panel.close()


def test_bookmarks_are_account_bound_and_reused(controller, monkeypatch):  # noqa: F811
    ctl, _ = controller
    created = []

    class Window(QDialog):
        def __init__(self, *, palette, organizer):
            super().__init__()
            self.cleared = False
            created.append((self, organizer))

        def clear(self):
            self.cleared = True
            self.reject()

    monkeypatch.setitem(sys.modules, "skyfold.ui.bookmarks_window", SimpleNamespace(BookmarksWindow=Window))
    monkeypatch.setitem(sys.modules, "skyfold.organizer", SimpleNamespace(Organizer=lambda **kw: kw))
    monkeypatch.setattr(auth, "signed_out", lambda: False)
    monkeypatch.setattr(app, "_may_read_library", lambda _: True)
    ctl.settings.bookmarks_enabled = True
    ctl._sync_services()
    ctl.m_services["bookmarks"].trigger()
    ctl.flyout.row_bookmarks.click()
    assert len(created) == 1
    win, args = created[0]
    assert args["expected_account"] == ctl.settings.apple_id and win.isVisible()
    ctl._on_account_changed("second@example.invalid")
    assert win.cleared and not win.isVisible() and "bookmarks" not in ctl._dialogs
    win.deleteLater()


@pytest.mark.parametrize("key", ["notes", "bookmarks"])
def test_service_off_closes_open_window_and_removes_shortcuts(controller, monkeypatch, tmp_path, key):  # noqa: F811
    ctl, _ = controller
    monkeypatch.setattr(dialogs, "ask", lambda *args, **kw: dialogs.QMessageBox.Yes)
    monkeypatch.setattr(ctl, "_browser_link", lambda: None)
    monkeypatch.setattr(Settings, "save", lambda *_: None)
    ctl.req.applySettings.disconnect()
    ctl.settings.notifications = False
    setattr(ctl.settings, key + "_enabled", True)
    setattr(ctl.settings, key + "_dir", str(tmp_path / key))
    ctl._sync_services()
    win = QDialog()
    cleared = []
    win.clear = lambda: cleared.append(True)
    ctl._dialogs[key] = win
    ctl.open_settings()
    dlg = ctl._dialogs["settings"]
    try:
        dlg.service_switches[key].click()
        dlg.flush_changes()
        assert cleared == [True] and key not in ctl._dialogs
        assert not ctl.m_services[key].isVisible() and ctl.flyout._services[key].isHidden()
    finally:
        dlg.close()
        win.deleteLater()
