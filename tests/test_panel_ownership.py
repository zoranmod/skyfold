"""The panel and Settings must not keep the UI of a previous sign-in."""

import json
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QPushButton

from skyfold import app, auth, config
from skyfold.state import State, account_key
from skyfold.ui import dialogs
from skyfold.ui.notices import Notice, NoticeLog
from tests.test_toasts import controller, qapp  # noqa: F401

OTHER = "next@example.invalid"


def test_an_open_settings_window_goes_to_the_tab_the_panel_requested(controller, monkeypatch):
    ctl, _ = controller
    ctl.open_settings()
    dlg = ctl._dialogs["settings"]
    try:
        made = []
        constructor = app.SettingsDialog

        def track(*args, **kwargs):
            made.append(True)
            return constructor(*args, **kwargs)

        monkeypatch.setattr(app, "SettingsDialog", track)
        ctl.open_settings("notes")
        assert ctl._dialogs["settings"] is dlg
        assert dlg.stack.currentIndex() == dlg.PAGES.index("notes") and not made
    finally:
        dlg.close()


def test_settings_after_logout_offer_sign_in_without_exposing_the_old_account(controller, monkeypatch):
    ctl, _ = controller
    remembered = ctl.settings.apple_id
    monkeypatch.setattr(auth, "signed_out", lambda: True)
    called = []
    monkeypatch.setattr(ctl, "open_login", lambda: called.append(True))
    ctl.open_settings()
    dlg = ctl._dialogs["settings"]
    try:
        buttons = dlg.findChildren(QPushButton)
        assert not any(b.text() == "Sign out" or remembered in b.accessibleDescription() for b in buttons)
        next(b for b in buttons if b.text() == "Sign in").click()
        assert called == [True] and not dlg.isVisible()
        assert ctl.settings.apple_id == remembered
    finally:
        dlg.close()


def test_settings_never_let_a_previous_connection_supply_the_next_folder_picker(controller):
    ctl, _ = controller
    ctl.worker.api = SimpleNamespace(account_name="old@example.invalid")
    ctl.worker._storage = {"total": 123456, "used": 500}
    ctl._login_api = new = SimpleNamespace(account_name=ctl.settings.apple_id)
    ctl.open_settings()
    dlg = ctl._dialogs["settings"]
    try:
        assert dlg.get_api() is new and not dlg.storage
        ctl._login_api = None
        assert dlg.get_api() is None
        ctl.worker.api = new
        assert dlg.get_api() is new
    finally:
        dlg.close()


def test_switching_while_worker_is_busy_removes_panel_data_immediately(controller, monkeypatch):
    ctl, _ = controller
    monkeypatch.setattr(auth, "commit_login", lambda api: None)
    monkeypatch.setattr(app, "inform", lambda *a, **k: None)
    monkeypatch.setattr(ctl, "_browser_link", lambda: None)
    ctl.req.applySettings.disconnect()
    ctl.req.setApi.disconnect()  # queued behind an old slow pass
    ctl._pending = object()
    ctl.flyout.set_stats({"photos": 23, "storage": {"total": 500, "used": 100}})
    ctl.flyout.add_activity("2026-05-03T12:00:00+00:00", "download", "first.JPG", "", "photos", "p")
    ctl.open_login()
    dlg = ctl._dialogs["login"]
    try:
        dlg.loggedIn.emit(SimpleNamespace(account_name=OTHER), OTHER)
        assert ctl.settings.apple_id == OTHER
        assert ctl._pending is None and not ctl.flyout._activity_rows() and not ctl.flyout._stats
    finally:
        dlg._cancel_sign_in()


def test_stale_bell_file_cannot_load_for_another_account_or_after_logout(tmp_path, monkeypatch):
    path = tmp_path / "notifications.json"
    monkeypatch.setattr(config, "PRIVATE_DIR", tmp_path)
    who = "example@example.invalid"
    monkeypatch.setattr(auth, "signed_out", lambda: False)
    log = app._notice_log(who)
    log.add(Notice("Photos synced", "Downloaded: 57", "photo", None, ("open_photos",)))
    assert who not in path.read_text(encoding="utf-8")
    assert app._notice_log(who.upper()).unseen == 1
    assert not app._notice_log(OTHER).items
    monkeypatch.setattr(auth, "signed_out", lambda: True)
    assert not app._notice_log(who).items


def test_previous_release_bell_is_kept_only_with_matching_local_history(tmp_path, monkeypatch):
    db = tmp_path / "state.db"
    monkeypatch.setattr(config, "PRIVATE_DIR", tmp_path)
    monkeypatch.setattr(config, "STATE_DB", db)
    monkeypatch.setattr(auth, "signed_out", lambda: False)
    state = State(db)
    state.set("account", account_key(OTHER))
    path = tmp_path / "notifications.json"
    path.write_text(json.dumps({"items": [{"title": "Drive", "text": "Uploaded: 2"}], "unseen": 1}))
    assert not app._notice_log("previous@example.invalid").items
    assert app._notice_log(OTHER).unseen == 1
    assert json.loads(path.read_text())["owner"] == account_key(OTHER)


def test_saving_a_notice_does_not_consume_a_preexisting_temporary_file(tmp_path):
    temp = tmp_path / "notifications.json.tmp"
    temp.write_bytes(b"unrelated file")
    NoticeLog(tmp_path / "notifications.json").add(Notice("Drive", "sample"))
    assert temp.read_bytes() == b"unrelated file"


@pytest.mark.parametrize("cause", ["file", "explorer"])
def test_open_unavailable_folder_gives_feedback_instead_of_raising(controller, tmp_path, monkeypatch, cause):
    ctl, _ = controller
    target = tmp_path / "Photos"
    ctl.settings.photos_dir = str(target)
    if cause == "file":
        target.write_bytes(b"unrelated")
    else:
        target.mkdir()
    warnings = []
    monkeypatch.setattr(app, "QDesktopServices", SimpleNamespace(openUrl=lambda url: False))
    monkeypatch.setattr(app, "warn", lambda *args: warnings.append(args))
    ctl.open_folder()
    assert warnings and (cause != "file" or target.read_bytes() == b"unrelated")
