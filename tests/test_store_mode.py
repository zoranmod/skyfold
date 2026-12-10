"""The Microsoft Store's copy of Skyfold (skyfold/store.py, packaging/msix). Windows tells a packaged
program its package family name; these tests stand in for Windows with a made-up one and check what
changes then: updates come from the Store, starting with Windows is the package's startup task, the
files live in the package's own folder, the browser link is left alone. Outside a package nothing
changes. Nothing here opens a real Settings page or the Store."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from skyfold import config, store

FAMILY = "Adaptiva.Skyfold_test0family"


@pytest.fixture
def opened(monkeypatch):
    links: list[str] = []
    monkeypatch.setattr(store, "open_link", links.append)
    return links


@pytest.fixture
def packaged(monkeypatch, opened):
    monkeypatch.setattr(store, "family_name", lambda: FAMILY)
    return opened


def test_tests_and_the_github_copy_are_not_packaged():
    assert store.family_name() is None  # (pytest runs as a plain python.exe)
    assert not store.packaged()
    assert not store.started_at_logon()
    assert "Packages" not in config.PRIVATE_DIR.parts


def test_the_github_copy_keeps_its_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert config._private_dir() == tmp_path / "Skyfold"


def test_the_store_copy_keeps_its_files_in_its_package_folder(monkeypatch, tmp_path, packaged):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert config._private_dir() == tmp_path / "Packages" / FAMILY / "LocalState"


def test_the_store_copy_never_tries_its_read_only_install_folder(monkeypatch, tmp_path, packaged):
    monkeypatch.setattr(config, "PRIVATE_DIR", tmp_path / "LocalState")
    monkeypatch.setattr(config, "APP_DIR", tmp_path / "WindowsApps")  # (would be written to, if tried)
    monkeypatch.delenv("_SKYFOLD_TEST_DATA_DIR", raising=False)
    assert config._data_dir() == tmp_path / "LocalState" / "data"
    assert not (tmp_path / "WindowsApps").exists()


def test_the_store_page_is_found_by_the_package(packaged):
    assert store.store_page() == f"ms-windows-store://pdp/?PFN={FAMILY}"


# starting with Windows ------------------------------------------------------------------------
class _Key:
    def __init__(self, state):
        self.state = state

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_registry(monkeypatch, state):
    import winreg

    seen = []

    def open_key(root, path, *a):
        seen.append(path)
        if state is None:
            raise FileNotFoundError(path)
        return _Key(state)

    monkeypatch.setattr(winreg, "OpenKey", open_key)
    monkeypatch.setattr(winreg, "QueryValueEx", lambda k, name: (k.state, 4))
    return seen


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' registry")
@pytest.mark.parametrize("state, on", [(None, True), (0, False), (1, False), (2, True), (3, False), (4, True)])
def test_start_with_windows_is_what_the_startup_task_says(monkeypatch, packaged, state, on):
    seen = _fake_registry(monkeypatch, state)
    assert config.starts_with_windows(False) is on  # (the setting itself no longer counts)
    assert config.starts_with_windows(True) is on
    assert seen and seen[0].endswith(rf"\SystemAppData\{FAMILY}\{store.STARTUP_TASK}")


def test_switching_start_with_windows_opens_windows_startup_page(monkeypatch, packaged):
    import winreg

    monkeypatch.setattr(winreg, "SetValueEx", lambda *a: pytest.fail("the Run key was written"))
    monkeypatch.setattr(winreg, "DeleteValue", lambda *a: pytest.fail("the Run key was written"))
    config.set_start_with_windows(True)
    config.set_start_with_windows(False)
    assert packaged == [store.STARTUP_SETTINGS, store.STARTUP_SETTINGS]


def test_startup_task_matches_the_manifest():
    manifest = (Path(__file__).resolve().parent.parent / "packaging" / "msix" / "AppxManifest.xml").read_text("utf-8")
    assert f'TaskId="{store.STARTUP_TASK}"' in manifest
    assert 'Executable="Skyfold.exe"' in manifest


def test_started_by_the_startup_task_waits_in_the_tray(monkeypatch, packaged):
    monkeypatch.setattr(store, "_activation_kind", lambda: 1020)
    assert store.started_at_logon()
    monkeypatch.setattr(store, "_activation_kind", lambda: 0)  # from Start or the taskbar
    assert not store.started_at_logon()

    def broken():
        raise OSError("no WinRT")

    monkeypatch.setattr(store, "_activation_kind", broken)
    assert not store.started_at_logon()  # (not knowing: the panel opens, as from Start)


def test_outside_a_package_windows_is_never_asked_how_it_started(monkeypatch):
    monkeypatch.setattr(store, "_activation_kind", lambda: pytest.fail("asked"))
    assert not store.started_at_logon()


# updates ---------------------------------------------------------------------------------------
def _controller():
    calls = []
    fake = SimpleNamespace(settings=SimpleNamespace(check_updates=True, update_told=""),
                           _update_task=None, flyout=SimpleNamespace(set_update=lambda v: calls.append(v)))
    return fake, calls


def test_the_store_copy_never_asks_github(monkeypatch, packaged):
    from skyfold import app as appmod, updater

    monkeypatch.setattr(updater, "latest_release", lambda *a, **k: pytest.fail("GitHub was asked"))
    monkeypatch.setattr("skyfold.ui.dialogs.run_async", lambda *a, **k: pytest.fail("GitHub was asked"))
    fake, _ = _controller()
    appmod.Controller.check_updates(fake, False)
    assert packaged == []
    appmod.Controller.check_updates(fake, True)  # "Check for updates": the Store page
    assert packaged == [f"ms-windows-store://pdp/?PFN={FAMILY}"]


def test_the_github_copy_still_asks_github(monkeypatch, opened):
    from skyfold import app as appmod

    asked = []
    monkeypatch.setattr("skyfold.ui.dialogs.run_async", lambda fn, done, fail: asked.append(fn))
    fake, _ = _controller()
    appmod.Controller.check_updates(fake, True)
    assert len(asked) == 1 and opened == []


# the browser extension ---------------------------------------------------------------------------
def test_the_store_copy_leaves_the_browser_registration_alone(monkeypatch, packaged):
    from skyfold import app as appmod, native_host

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(native_host, "register", lambda *a, **k: pytest.fail("registered"))
    appmod.Controller._browser_link(SimpleNamespace(settings=SimpleNamespace(bookmarks_enabled=True)))


# Settings ----------------------------------------------------------------------------------------
@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication

    yield QApplication.instance() or QApplication([])


def _texts(d) -> list[str]:
    from PySide6.QtWidgets import QLabel

    return [lb.text() for lb in d.findChildren(QLabel)]


def test_settings_of_the_store_copy(app, monkeypatch, packaged):
    from skyfold.config import Settings
    from skyfold.ui import dialogs, theme

    monkeypatch.setattr(store, "startup_task_on", lambda: True)
    d = dialogs.SettingsDialog(Settings(check_updates=True), theme.LIGHT)
    try:
        texts = _texts(d)
        assert dialogs.t("The Microsoft Store keeps Skyfold up to date.") in texts
        assert dialogs.t("Check for new versions of Skyfold") not in texts
        assert dialogs.t("Turned on and off in Windows' Startup apps.") in texts
        assert d.autostart.isChecked()  # (the startup task, not the setting, which is off)
        assert not d.updates.isVisibleTo(d)
    finally:
        d.close()


def test_settings_of_the_github_copy(app):
    from skyfold.config import Settings
    from skyfold.ui import dialogs, theme

    d = dialogs.SettingsDialog(Settings(), theme.LIGHT)
    try:
        texts = _texts(d)
        assert dialogs.t("Check for new versions of Skyfold") in texts
        assert dialogs.t("The Microsoft Store keeps Skyfold up to date.") not in texts
    finally:
        d.close()
