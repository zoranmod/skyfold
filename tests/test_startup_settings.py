"""Startup must never turn a short read failure into a reset of an existing profile."""

import errno
import json
import logging
import os
from contextlib import contextmanager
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


@contextmanager
def locked(path):
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    new_handle = kernel.CreateFileW
    new_handle.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                           wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    new_handle.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = new_handle(str(path), 0x80000000, 0, None, 3, 0, None)  # read, exclusive, existing
    assert handle and handle != wintypes.HANDLE(-1).value
    try:
        yield
    finally:
        assert kernel.CloseHandle(handle)


@pytest.mark.skipif(os.name != "nt", reason="Windows sharing modes")
def test_a_windows_sharing_violation_is_not_a_new_profile(monkeypatch):
    expected = original()
    path = config.SETTINGS_FILE
    data = path.read_bytes()
    prompts, _ = answer(monkeypatch, app.QMessageBox.No)
    with locked(path):
        assert app._startup_settings() is None and len(prompts) == 1
    assert app._startup_settings() == expected and path.read_bytes() == data


@pytest.mark.parametrize("older_profile", [False, True])
@pytest.mark.parametrize("error", [PermissionError, OSError])
def test_cannot_create_probe_does_not_select_another_profile(monkeypatch, older_profile, error):
    expected = original()
    portable = config.DATA_DIR
    private = config.PRIVATE_DIR / "data"
    if older_profile:
        private.mkdir()
        (private / "settings.json").write_text(
            '{"apple_id":"other@example.invalid","paused":false,"drive_enabled":true}', encoding="utf-8")

    def full(*args, **kw):
        raise error(errno.EACCES if error is PermissionError else errno.ENOSPC, "write test failed")

    monkeypatch.setattr(config, "_probe_settings_dir", full)
    selected = config._data_dir()
    monkeypatch.setattr(config, "DATA_DIR", selected)
    monkeypatch.setattr(config, "SETTINGS_FILE", selected / "settings.json")
    assert app._startup_settings() == expected
    assert selected == portable


def test_new_read_only_install_can_still_use_the_private_folder(monkeypatch):
    def readonly(*args, **kw):
        raise PermissionError(errno.EACCES, "program folder is read-only")

    monkeypatch.setattr(config, "_probe_settings_dir", readonly)
    assert config._data_dir() == config.PRIVATE_DIR / "data"


@pytest.mark.parametrize("problem", ["disk-full", "sharing"])
def test_transient_portable_failure_does_not_activate_another_writable_profile(monkeypatch, problem):
    expected = original()
    private = config.PRIVATE_DIR / "data"
    private.mkdir()
    (private / "settings.json").write_text('{"paused":false}', encoding="utf-8")
    probe = config._probe_settings_dir

    def transient(folder):
        if folder == config.DATA_DIR:
            if problem == "disk-full":
                raise OSError(errno.ENOSPC, "out of space")
            exc = PermissionError(errno.EACCES, "sharing violation")
            exc.winerror = 32
            raise exc
        probe(folder)

    monkeypatch.setattr(config, "_probe_settings_dir", transient)
    assert config._data_dir() == config.DATA_DIR
    assert app._startup_settings() == expected


@pytest.mark.parametrize("existing_private", [True, False])
def test_read_only_portable_folder_keeps_settings_writable(monkeypatch, existing_private):
    expected = original()
    portable, private = config.DATA_DIR, config.PRIVATE_DIR / "data"
    stale = config.SETTINGS_FILE.read_bytes()
    if existing_private:
        private.mkdir()
        expected.language = "en"
        expected.delete_threshold = 73
        config.save_text(private / "settings.json", json.dumps(config.asdict(expected)))
    real_open = os.open

    def deny_portable_creation(path, flags, *args, **kwargs):
        if Path(path).parent == portable and flags & os.O_CREAT:
            raise PermissionError(errno.EACCES, "portable directory is read-only")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", deny_portable_creation)
    assert config._data_dir() == private
    monkeypatch.setattr(config, "DATA_DIR", private)
    monkeypatch.setattr(config, "SETTINGS_FILE", private / "settings.json")
    assert app._startup_settings() == expected
    expected.delete_threshold = 88
    expected.save()
    assert config._data_dir() == private and app._startup_settings() == expected
    assert (portable / "settings.json").read_bytes() == stale


@pytest.mark.skipif(os.name != "nt", reason="Windows sharing modes")
def test_locked_log_is_optional_and_recovers_with_redaction(tmp_path, monkeypatch):
    path = tmp_path / "application.log"
    path.write_text("already present\n", encoding="utf-8")
    monkeypatch.setattr(app, "LOG_FILE", path)
    monkeypatch.setattr(app, "migrate_private_files", lambda: None)
    root = logging.Logger("skyfold.synthetic")
    monkeypatch.setattr(app, "logging", SimpleNamespace(
        getLogger=lambda name=None: logging.Logger(name) if name else root,
        Formatter=logging.Formatter, INFO=logging.INFO, WARNING=logging.WARNING))
    monkeypatch.setattr(logging, "raiseExceptions", False)
    try:
        with locked(path):
            app.setup_logging()
            root.info("attempt with file busy")
        root.info("second attempt for synthetic@example.invalid")
    finally:
        for handler in root.handlers:
            handler.close()
    saved = path.read_text(encoding="utf-8")
    assert saved.startswith("already present\n") and "second attempt" in saved
    assert "synthetic@example.invalid" not in saved and "<apple-id>" in saved


def test_unfinished_migration_reaches_the_startup_prompt(tmp_path, monkeypatch):
    def unavailable():
        raise OSError(errno.ENOSPC, "cannot create the private folder")

    monkeypatch.setattr(app, "migrate_private_files", unavailable)
    monkeypatch.setattr(app, "LOG_FILE", tmp_path / "private" / "skyfold.log")
    prompts, _ = answer(monkeypatch, app.QMessageBox.No)
    assert not app._prepare_profile()
    assert len(prompts) == 1 and prompts[0][1]["detail"] == str(app.LOG_FILE.parent)
    assert not app.LOG_FILE.parent.exists()


@pytest.mark.parametrize("retry", [False, True])
def test_inaccessible_profile_must_not_be_skipped_on_startup(monkeypatch, retry):
    calls = []
    original_error = OSError(errno.ENOSPC, "private folder unavailable")

    def prepare():
        calls.append(1)
        if len(calls) == 1:
            raise original_error

    monkeypatch.setattr(app, "setup_logging", prepare)
    prompts, _ = answer(monkeypatch, app.QMessageBox.Yes if retry else app.QMessageBox.No)
    assert app._prepare_profile() is retry
    assert len(calls) == 1 + int(retry)
    assert len(prompts) == 1 and "Sync has not started" in prompts[0][0][2]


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
