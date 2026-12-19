"""The same sync folder reached by two Windows names must still be recognised."""

import json
import os
import threading

import pytest

from skyfold import app, config, worker
from skyfold.ui import dialogs, theme
from tests.test_fable_review import _controller, qapp  # noqa: F401


def settings(tmp_path):
    return config.Settings(apple_id="a@example.invalid", photos_dir_confirmed=True,
                           photos_dir=str(tmp_path / "Photos"), drive_enabled=True,
                           drive_dir=str(tmp_path / "Drive"), notes_enabled=True,
                           notes_dir=str(tmp_path / "Notes"))


def test_private_profile_and_its_parent_are_never_drive_roots(tmp_path, monkeypatch):
    private = tmp_path / "Portable" / "AppData" / "Local" / "Skyfold"
    monkeypatch.setattr(config, "PRIVATE_DIR", private)
    for path in (private, private / "session", private.parent, tmp_path / "Portable"):
        assert config.check_photos_dir(str(path))[0]
    assert not config.check_photos_dir(str(tmp_path / "Portable" / "Documents"))[0]


@pytest.mark.skipif(os.name != "nt", reason="Windows folder junctions")
@pytest.mark.parametrize("other", ["drive", "notes"])
def test_settings_recognise_a_junction_to_the_photos_folder(qapp, tmp_path, monkeypatch, other):
    import _winapi

    (tmp_path / "Photos").mkdir()
    alias = tmp_path / "Alias"
    _winapi.CreateJunction(str(tmp_path / "Photos"), str(alias))
    dlg = dialogs.SettingsDialog(settings(tmp_path), theme.LIGHT)
    problems = []
    monkeypatch.setattr(dialogs, "ask", lambda *_: dialogs.QMessageBox.Yes)
    monkeypatch.setattr(dialogs, "warn", lambda *args: problems.append(args))
    try:
        getattr(dlg, other + "_dir").setText(str(alias / "Nested"))
        assert not dlg._save()
        assert problems and not dlg.reset_state and not dlg.reset_drive
        assert dlg.result_settings().photos_dir == str(tmp_path / "Photos")
    finally:
        dlg.close()


def test_existing_settings_are_rechecked_before_an_ordinary_sync(qapp, tmp_path):
    s = settings(tmp_path)
    s.notes_dir = str(tmp_path / "Drive" / "Notes")
    w = worker.SyncWorker(s)
    w.syncer = object()
    started = []
    w._cycle = lambda *args: started.append("cycle")
    w.sync_now()
    assert not started and w._last_state[0] == "error"


def test_watchdog_does_not_start_a_drive_pass_for_a_private_directory(qapp, tmp_path, monkeypatch):
    s = settings(tmp_path)
    monkeypatch.setattr(config, "PRIVATE_DIR", tmp_path / "Drive" / "test-private")
    w = worker.SyncWorker(s)
    w.drive = object()
    started = []
    monkeypatch.setattr(threading.Thread, "start", lambda self: started.append(self.name))
    w._drive_changed()
    assert not started and w._drive_ui[0] == "error"


def test_the_first_run_window_cannot_overrule_a_drive_choice(qapp, tmp_path, monkeypatch):
    c = _controller(settings(tmp_path))
    c.settings.photos_dir_confirmed = False
    problems = []
    monkeypatch.setattr(app, "warn", lambda *args: problems.append(args))
    c.open_setup()
    dlg = c._dialogs["setup"]
    try:
        dlg.chosen_path = lambda: str(tmp_path / "Drive" / "Pictures")
        dlg.accepted.emit()
        assert problems and not c.settings.photos_dir_confirmed
        assert not any(name == "syncNow" for name, args in c.log)
    finally:
        dlg.close()


@pytest.mark.parametrize("bad", ["Docs", ["Docs", 7], ["../Docs"], [""]])
def test_a_damaged_choice_never_silently_enables_all_of_drive(bad):
    config.SETTINGS_FILE.write_text(json.dumps({"drive_enabled": True, "drive_folders": bad}), encoding="utf-8")
    assert not config.Settings.load().drive_enabled


def test_all_and_no_drive_folders_are_still_distinct():
    for selection in (None, [], ["Team/Subfolder", "Pictures"]):
        config.Settings(drive_enabled=True, drive_folders=selection).save()
        restored = config.Settings.load()
        assert restored.drive_enabled and restored.drive_folders == selection
