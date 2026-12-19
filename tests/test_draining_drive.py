"""A delayed upload reply must be recorded only in the library that began it."""

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from skyfold import drive_engine as de
from skyfold import worker
from skyfold.config import Settings
from skyfold.engine import Cancelled
from skyfold.state import State
from tests.test_drive import FakeDrive, write
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


def test_session_setup_never_announces_idle_before_the_first_pass(qapp, tmp_path, monkeypatch):
    """Receive every state synchronously, including those a real GUI may see before run()."""
    w = worker.SyncWorker(Settings(apple_id="test@example.invalid", photos_dir_confirmed=True))
    w.state = State(tmp_path / "startup.db")
    events = []
    w.stateChanged.connect(lambda status, text: events.append(status))
    monkeypatch.setattr(worker.auth, "make_current", lambda api: None)
    monkeypatch.setattr(worker, "ICloudRemote", lambda api: object())
    monkeypatch.setattr(w, "sync_now", lambda manual: events.append("pass"))
    w.set_api(object())
    assert events[-1] == "pass" and "idle" not in events


@pytest.fixture
def active(qapp, tmp_path, monkeypatch):
    settings = Settings(apple_id="first@example.invalid", photos_dir_confirmed=True,
                        photos_dir=str(tmp_path / "photos"), drive_enabled=True,
                        drive_dir=str(tmp_path / "original"), notifications=False)
    w = worker.SyncWorker(settings)
    w.state = State(tmp_path / "s.db")
    w.drive_state = de.DriveState(tmp_path / "d.db")
    w.api = SimpleNamespace(account_name=settings.apple_id)
    fake = FakeDrive()
    monkeypatch.setattr(worker, "ICloudDrive", lambda api: fake)
    for name in ("_ensure_watchers", "_apply_timers", "_emit_stats", "sync_now"):
        monkeypatch.setattr(w, name, lambda *args: None)
    w._check_account()
    w._make_drive()
    w.drive.run()
    return w, fake


@pytest.mark.parametrize("choice", ["new_root", "new_account", "deselect", "stop"])
def test_confirmed_during_a_settings_change(active, choice, tmp_path):
    w, fake = active
    old = w.drive
    entered, release = threading.Event(), threading.Event()
    upload = fake.upload
    failures = []
    name = "File.txt" if choice != "deselect" else "Folder/File.txt"
    write(old.root, name, b"first location")

    def held(*args, **kw):
        result = upload(*args, **kw)
        entered.set()
        assert release.wait(10)
        return result

    def run():
        try:
            old.run()
        except Cancelled:
            pass
        except BaseException as exc:
            failures.append(exc)

    fake.upload = held
    task = w._drive_thread = threading.Thread(target=run)
    task.start()
    try:
        assert entered.wait(5)
        s = w.settings.copy()
        if choice == "new_root":
            s.drive_dir = str(tmp_path / "another")
            w.apply_settings(s, False, True)
        elif choice == "new_account":
            s.apple_id = "next@example.invalid"
            w.apply_settings(s, True, True)
        elif choice == "deselect":
            s.drive_folders = []
            w.apply_settings(s, False)
        else:
            w.cancel()
    finally:
        release.set()
        task.join(10)
    assert not task.is_alive() and not failures
    assert name in fake.items and (old.root / name).is_file()
    assert (name in w.drive_state.all()) is (choice == "stop")
    if choice == "new_root":
        assert w.drive.root == Path(s.drive_dir)
        w.drive.run()
        assert (w.drive.root / name).read_bytes() == b"first location"


def test_changing_settings_clears_a_question_about_a_disabled_service(active):
    w, _ = active
    old = w.drive
    w._on_drive_pending(["example.txt"], [], w.drive)
    assert w._drive_pending is not None
    new = w.settings.copy()
    new.drive_enabled = False
    w.apply_settings(new, False)
    assert not w._drive_pending
    progress, activity = [], []
    w.progress.connect(lambda *args: progress.append(args))
    w.activity.connect(lambda *args: activity.append(args))
    old.cb.status("A late reply")
    old.cb.progress(1, 1, "old name")
    old.cb.activity("info", "old name")
    assert not progress and not activity and w._drive_ui == ("idle", "")


def test_unknown_previous_owner_resets_drive_before_trying_the_next_account(active):
    w, _ = active
    w.drive_state.put(de.Base("old.txt", False, "old", 1, 2.0, 1, False))
    w.settings.apple_id = "next@example.invalid"
    w._check_account()
    assert not w.drive_state.all()
    assert not w.settings.drive_enabled and not w.settings.notes_enabled


def test_a_new_drive_pass_waiting_during_retirement_is_not_lost(active, monkeypatch):
    w, _ = active
    old = w.drive
    w._drive_want_full = True
    calls = []

    def run(problems, changed):
        calls.append(w.drive.root)
        if w.drive is old:
            s = w.settings.copy()
            s.drive_dir = str(old.root.with_name("after"))
            w.apply_settings(s, False, True)
            w._drive_want_full = True
            return False
        return True

    monkeypatch.setattr(w, "_run_drive", run)
    w._drive_passes()
    assert calls == [old.root, w.drive.root] and not w._drive_want_full
