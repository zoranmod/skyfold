"""Persistence failures must not mix accounts or leave the tray and worker disagreeing."""

from types import SimpleNamespace

import pytest

from skyfold import app, auth, config
from skyfold.ui import dialogs
from tests.test_fable_review import _controller, _pump, qapp  # noqa: F401


def refuse_write(self):
    raise PermissionError("synthetic file in use")


def later(monkeypatch):
    callbacks = []
    original = app.QTimer.singleShot

    def collect(ms, *args):
        if ms == 1500:
            callbacks.append(args[-1])
            return None
        return original(ms, *args)

    monkeypatch.setattr(app.QTimer, "singleShot", staticmethod(collect))
    return callbacks


@pytest.mark.parametrize("fail_at", ["settings", "session"])
def test_failed_account_change_keeps_the_original_folders_and_indices(qapp, tmp_path, monkeypatch, fail_at):
    original = config.Settings(apple_id="first@example.invalid", photos_dir_confirmed=True,
                               photos_upload=True, drive_enabled=True, notes_enabled=True)
    original.save()
    c = _controller(original.copy())
    commits = []

    def commit(api):
        commits.append(api)
        if fail_at == "session":
            raise PermissionError("signed-out marker in use")

    monkeypatch.setattr(auth, "commit_login", commit)
    if fail_at == "settings":
        monkeypatch.setattr(config.Settings, "save", refuse_write)
    app.Controller._open_login(c)
    dlg = c._dialogs["login"]
    try:
        dlg.loggedIn.emit(SimpleNamespace(account_name="second@example.invalid"), "second@example.invalid")
        assert c.settings == original and config.Settings.load() == original
        assert not any(name in {"applySettings", "setApi"} for name, _ in c.log)
        assert not getattr(c, "_login_api", None)
        assert not commits if fail_at == "settings" else len(commits) == 1
    finally:
        dlg.close()


def test_failed_sign_in_does_not_erase_the_in_process_sign_out_mark(monkeypatch):
    monkeypatch.setattr(auth, "_SIGNED_OUT_NOW", True)
    monkeypatch.setattr(auth, "SIGNED_OUT", SimpleNamespace(unlink=lambda **kw: refuse_write(None)))
    with pytest.raises(PermissionError):
        auth.commit_login(SimpleNamespace())
    assert auth._SIGNED_OUT_NOW


def test_pause_and_resume_reach_the_tray_and_worker_when_settings_are_busy(qapp, monkeypatch):
    c = _controller(config.Settings(apple_id="sample@example.invalid", photos_dir_confirmed=True))
    labels, immediate = [], []
    c.flyout.set_paused = labels.append
    c.worker.set_paused = immediate.append
    c._sync_pause_label = lambda: None
    callbacks = later(monkeypatch)
    monkeypatch.setattr(config.Settings, "save", refuse_write)
    app.Controller.toggle_pause(c)
    app.Controller.toggle_pause(c)
    assert labels == immediate == [True, False]
    assert [args[0].paused for name, args in c.log if name == "applySettings"] == [True, False]
    assert len(callbacks) == 1  # retry the latest settings only


def test_a_failed_write_cannot_show_a_saved_toast(qapp, monkeypatch):
    c = _controller(config.Settings(apple_id="sample@example.invalid", photos_dir_confirmed=True))
    callbacks = later(monkeypatch)
    monkeypatch.setattr(config.Settings, "save", refuse_write)
    c.open_settings()
    dlg = c._dialogs["settings"]
    try:
        dlg.videos.setChecked(False)
        _pump()
        assert callbacks and not c.settings.include_videos
        assert not any(name == "saved-toast" for name, _ in c.log)
    finally:
        dlg.close()


def test_update_notice_is_not_lost_when_its_reminder_cannot_be_saved(qapp, monkeypatch):
    c = _controller(config.Settings())
    notices = []
    c.flyout.set_update = lambda *_: None
    c._show_notice = lambda *args, **kwargs: notices.append(args)
    c.open_update = lambda: None
    callbacks = later(monkeypatch)
    monkeypatch.setattr(config.Settings, "save", refuse_write)
    monkeypatch.setattr(app.store, "packaged", lambda: False)
    monkeypatch.setattr(dialogs, "run_async", lambda fn, done, fail: done(SimpleNamespace(version="999.0.0")))
    app.Controller.check_updates(c)
    assert callbacks and len(notices) == 1 and "999.0.0" in notices[0][1]


def test_first_run_waits_for_a_durable_folder_choice(qapp, tmp_path, monkeypatch):
    c = _controller(config.Settings(apple_id="sample@example.invalid"))
    problems = []
    monkeypatch.setattr(app, "warn", lambda *args: problems.append(args))
    c.open_setup()
    dlg = c._dialogs["setup"]
    try:
        dlg.chosen_path = lambda: str(tmp_path / "library")
        with monkeypatch.context() as m:
            m.setattr(config.Settings, "save", refuse_write)
            dlg.accepted.emit()
        assert not c.settings.photos_dir_confirmed and problems
        assert not any(name in {"applySettings", "syncNow"} for name, _ in c.log)
        dlg.accepted.emit()
        assert config.Settings.load().photos_dir == str(tmp_path / "library")
        assert any(name == "syncNow" for name, _ in c.log)
    finally:
        dlg.close()
