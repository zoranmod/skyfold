"""Startup must never turn a short read failure into a reset of an existing profile."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from skyfold import app, config
from skyfold.ui import dialogs
from tests.test_fable_review import _controller


def original():
    settings = config.Settings(apple_id="sample@example.invalid", photos_dir_confirmed=True,
                               check_updates=False, paused=True, delete_pc_to_cloud=False,
                               drive_enabled=True, drive_folders=["Projects"], language="de")
    settings.save()
    return settings


@pytest.mark.skipif(os.name != "nt", reason="Windows sharing modes")
def test_a_windows_sharing_violation_is_not_a_new_profile(monkeypatch):
    import ctypes
    from ctypes import wintypes

    expected = original()
    path = config.SETTINGS_FILE
    data = path.read_bytes()
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    new_handle = kernel.CreateFileW
    new_handle.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                           wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    new_handle.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    prompts, _ = answer(monkeypatch, app.QMessageBox.No)
    handle = new_handle(str(path), 0x80000000, 0, None, 3, 0, None)  # read, exclusive, existing
    assert handle and handle != wintypes.HANDLE(-1).value
    try:
        assert app._startup_settings() is None and len(prompts) == 1
    finally:
        assert kernel.CloseHandle(handle)
    assert app._startup_settings() == expected and path.read_bytes() == data


def answer(monkeypatch, choice):
    prompts = []
    messages = []

    def ask(*args, **kw):
        prompts.append((args, kw))
        return choice

    monkeypatch.setattr(app, "ask", ask)
    monkeypatch.setattr(app, "inform", lambda *args, **kw: messages.append((args, kw)))
    return prompts, messages


def test_unavailable_settings_cannot_be_reset_by_the_first_update_check(monkeypatch):
    original()
    path = config.SETTINGS_FILE
    data = path.read_bytes()
    prompts, _ = answer(monkeypatch, app.QMessageBox.No)
    with monkeypatch.context() as m:
        def blocked(*args, **kwargs):
            raise PermissionError("temporarily locked")

        m.setattr(Path, "read_bytes", blocked)
        m.setattr(Path, "read_text", blocked)
        settings = app._startup_settings()
    # The file becomes writable before the notification about an update arrives.
    if settings is not None:
        ctl = _controller(settings)
        ctl.flyout.set_update = lambda *_: None
        ctl.open_update = lambda: None
        ctl._show_notice = lambda *_a, **_kw: None
        monkeypatch.setattr(app.store, "packaged", lambda: False)
        monkeypatch.setattr(dialogs, "run_async", lambda fn, done, fail: done(SimpleNamespace(version="999.0.0")))
        app.Controller.check_updates(ctl, False)
    assert path.read_bytes() == data
    assert settings is None and len(prompts) == 1


def test_retry_reads_the_original_choices_in_the_same_launch(monkeypatch):
    settings = original()
    path = config.SETTINGS_FILE
    data = path.read_bytes()
    read = Path.read_bytes
    calls = []

    def transient(p):
        if p == path:
            calls.append(1)
            if len(calls) == 1:
                raise PermissionError("temporarily locked")
        return read(p)

    monkeypatch.setattr(Path, "read_bytes", transient)
    prompts, messages = answer(monkeypatch, app.QMessageBox.Yes)
    assert app._startup_settings() == settings and len(calls) == 2
    assert len(prompts) == 1 and not messages
    assert path.read_bytes() == data


def test_first_launch_and_utf8_bom_do_not_offer_a_reset(monkeypatch):
    prompts, messages = answer(monkeypatch, app.QMessageBox.No)
    assert not config.SETTINGS_FILE.exists()
    assert app._startup_settings() == config.Settings()
    expected = original()
    path = config.SETTINGS_FILE
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert app._startup_settings() == expected and config.Settings.load() == expected
    assert not prompts and not messages


@pytest.mark.parametrize("data", [b"[]", b"\xff\xfe", b'{"apple_id":"sample@example.invalid"', b"[" * 1200])
def test_invalid_settings_remain_untouched_until_an_explicit_choice(monkeypatch, data):
    path = config.SETTINGS_FILE
    path.write_bytes(data)
    prompts, messages = answer(monkeypatch, app.QMessageBox.No)
    assert app._startup_settings() is None
    assert path.read_bytes() == data and list(path.parent.iterdir()) == [path]
    assert len(prompts) == 1 and prompts[0][1]["danger"] and not messages
    assert "sample@example.invalid" not in str(prompts)


def test_reset_preserves_the_exact_bytes_and_never_reuses_an_old_backup(monkeypatch):
    path = config.SETTINGS_FILE
    data = b'{"language":"de","paused":tru'
    path.write_bytes(data)
    old = path.with_name("settings-unreadable.json")
    old.write_bytes(b"previous")
    prompts, messages = answer(monkeypatch, app.QMessageBox.Yes)
    settings = app._startup_settings()
    assert settings == config.Settings() and not settings.photos_dir_confirmed
    assert json.loads(path.read_text(encoding="utf-8"))["apple_id"] == ""
    assert old.read_bytes() == b"previous"
    kept, = set(path.parent.iterdir()) - {path, old}
    assert kept.read_bytes() == data and kept.name in str(messages)
    assert len(prompts) == 1


def test_if_the_user_has_repaired_the_file_while_the_question_was_open_read_it(monkeypatch):
    path = config.SETTINGS_FILE
    original_settings = original()
    data = path.read_bytes()
    path.write_bytes(b"[")

    def repaired(*args, **kw):
        path.write_bytes(data)
        return app.QMessageBox.Yes

    monkeypatch.setattr(app, "ask", repaired)
    monkeypatch.setattr(app, "inform", lambda *args, **kw: pytest.fail("unexpected reset"))
    assert app._startup_settings() == original_settings and path.read_bytes() == data


def test_reset_cannot_overwrite_the_only_copy_if_the_backup_fails(monkeypatch):
    path = config.SETTINGS_FILE
    path.write_bytes(b"{")
    answers = iter([app.QMessageBox.Yes, app.QMessageBox.No])
    monkeypatch.setattr(app, "ask", lambda *args, **kw: next(answers))
    monkeypatch.setattr(app, "inform", lambda *args, **kw: pytest.fail("unexpected reset"))
    monkeypatch.setattr(config, "_copy_new", lambda *_: False)
    assert app._startup_settings() is None and path.read_bytes() == b"{"


def test_a_failed_reset_preserves_both_the_existing_file_and_the_backup(monkeypatch):
    path = config.SETTINGS_FILE
    path.write_bytes(b"partial")
    answers = iter([app.QMessageBox.Yes, app.QMessageBox.No])
    monkeypatch.setattr(app, "ask", lambda *args, **kw: next(answers))
    monkeypatch.setattr(app, "inform", lambda *args, **kw: pytest.fail("unexpected reset"))

    def refused(*args, **kw):
        raise OSError("busy")

    monkeypatch.setattr(config, "save_text", refused)
    assert app._startup_settings() is None
    assert path.read_bytes() == b"partial"
    copy, = set(path.parent.iterdir()) - {path}
    assert copy.read_bytes() == b"partial"
