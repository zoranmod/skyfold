"""Settings, quitting, updates and Find My: findings of the pre-release review."""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from skyfold import app as skyapp
from skyfold import config, extras
from skyfold import updater as up
from tests.test_drive import env  # noqa: F401
from tests.test_extras_recovery import device, qapp  # noqa: F401


@pytest.fixture()
def settings_file(tmp_path, monkeypatch):
    f = tmp_path / "settings.json"
    monkeypatch.setattr(config, "SETTINGS_FILE", f)
    return f


def test_a_cloud_folder_name_with_a_colon_keeps_drive_on(settings_file):
    names = ["Work", "N:A forms", "1: x", "C: backup/2026"]
    settings_file.write_text(json.dumps({"drive_enabled": True, "drive_folders": names}), encoding="utf-8")
    s = config.Settings.load()
    assert s.drive_enabled and s.drive_folders == names


@pytest.mark.parametrize("bad", ["/x", "a//b", "..", "a/../b", "C:/Users", "C:\\Users", "a\\b", "", 3])
def test_a_damaged_folder_choice_still_turns_drive_off(settings_file, bad):
    settings_file.write_text(json.dumps({"drive_enabled": True, "drive_folders": ["Work", bad]}), encoding="utf-8")
    assert not config.Settings.load().drive_enabled


def test_a_chosen_folder_windows_cannot_hold_leaves_the_others_syncing(env):  # noqa: F811
    s, d, root, trashed = env
    d.put("Work/a.txt", b"a")
    d.put("N:A forms/b.txt", b"b")
    s.folders = ["Work", "N:A forms"]
    s.run()
    s.run()
    assert (root / "Work/a.txt").exists() and "N:A forms/b.txt" in d.items
    assert d.trashed == [] and trashed == []


def test_a_network_folder_that_times_out_is_not_called_an_overlap(tmp_path, monkeypatch):
    s = config.Settings(photos_dir=str(tmp_path / "nas" / "photos"), drive_enabled=False, notes_enabled=True,
                        notes_dir=str(tmp_path / "notes"))
    real = Path.resolve

    def resolve(self, *a, **k):
        if "nas" in self.parts:
            raise OSError(22, "The semaphore timeout period has expired", str(self), 121)
        return real(self, *a, **k)

    assert s.folder_error() is None
    monkeypatch.setattr(Path, "resolve", resolve)
    assert "can't be reached" in s.folder_error()  # choosing it: not without a look at the real place
    assert s.folder_error(syncing=True) is None  # each service then reports its own folder
    s.notes_dir = str(tmp_path / "nas" / "photos" / "in")
    assert s.folder_error(syncing=True)  # an overlap that needs no look at the disk is still one


def test_no_battery_reading_is_not_shown_as_empty():
    def battery(**kw):
        return extras.devices(SimpleNamespace(devices=SimpleNamespace(devices={"x": device(**kw)})))[0].battery

    assert battery(batteryLevel=0, batteryStatus="Unknown") is None
    assert battery(batteryLevel=0, batteryStatus="NotCharging") == 0


def test_a_frozen_app_never_downloads_without_a_verifier(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    asked = []
    with pytest.raises(up.UpdateError):
        up.download(SimpleNamespace(sha_url="x", zip_url="y", version="9"), tmp_path,
                    get=lambda *a, **k: asked.append(a))
    assert asked == []


def test_the_update_window_passes_the_verifier(monkeypatch, qapp):  # noqa: F811
    from skyfold import provenance
    from skyfold.ui import dialogs

    seen = {}
    monkeypatch.setattr(dialogs, "run_async", lambda fn, *a, **k: fn())
    monkeypatch.setattr(up, "download", lambda *a, **k: seen.update(k) or Path("x"))
    dlg = dialogs.UpdateDialog(up.Release("9.9.9", "https://example.test", "notes", "z", "s"), True)
    try:
        dlg._go()
    finally:
        dlg.close()
        dlg.deleteLater()
    assert seen["verify"] is provenance.verify


def test_quit_does_not_leave_a_hidden_process_behind(tmp_path):
    script = tmp_path / "quit.py"
    script.write_text("""
import sys, time
from types import SimpleNamespace as NS
from PySide6.QtCore import QThread, QTimer, QThreadPool
from PySide6.QtWidgets import QApplication
from skyfold import app as A
from skyfold.ui.dialogs import _Task
A.POOL_WAIT = 0.5
q = QApplication([])
dlg = NS(_cancel=False)
QThreadPool.globalInstance().start(_Task(lambda: time.sleep(60)))
thread = QThread(); thread.start()
c = NS(worker=NS(_closing=False, cancel=lambda: None, _stop_watchers=lambda: None), tray=NS(hide=lambda: None),
       thread=thread, app=q, _dialogs={})
A.Controller._close_bookmarks = lambda self: None
QTimer.singleShot(100, lambda: A.Controller.quit(c))
q.exec()
""", encoding="utf-8")
    began = time.monotonic()
    subprocess.run([sys.executable, "-B", str(script)], cwd=Path(__file__).parents[1], timeout=30,
                   env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(Path(__file__).parents[1])})
    assert time.monotonic() - began < 25


def test_quit_stops_a_running_update_download():
    dlg = SimpleNamespace(cancel_download=lambda: seen.append(1))
    seen = []
    skyapp.Controller._stop_update_download(SimpleNamespace(_dialogs={"update": dlg, "settings": None}))
    assert seen == [1]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell")
@pytest.mark.parametrize("seconds", [3, 60])
def test_a_rollback_never_mixes_two_versions(tmp_path, monkeypatch, seconds):
    app = tmp_path / "app"
    (app / "_internal").mkdir(parents=True)
    exe = Path(os.environ["SystemRoot"], "System32", "where.exe").read_bytes()  # ends at once: "didn't start"
    (app / "Skyfold.exe").write_bytes(exe + b"OLD")
    (app / "_internal/old.dll").write_bytes(b"old")
    stage = app / f"{up.STAGE}-probe"
    new = stage / "unpacked" / "Skyfold"
    (new / "_internal").mkdir(parents=True)
    (new / "Skyfold.exe").write_bytes(exe + b"NEW")
    (new / "_internal/new.dll").write_bytes(b"new")
    monkeypatch.setattr("skyfold.config.LOG_FILE", tmp_path / "log.txt")
    up._prepared[new] = stage.stat()
    procs = []

    def popen(args, **kw):
        kw["cwd"] = str(tmp_path)
        procs.append(subprocess.Popen(args, **kw))

    up.start_install(new, app, pid=999999, popen=popen)
    done = threading.Event()

    def hold():  # an antivirus reading a file of the new version
        end = time.monotonic() + 40
        while time.monotonic() < end and not done.is_set():
            try:
                with open(app / "_internal/new.dll", "rb"):
                    done.wait(5 + seconds)
                return
            except OSError:
                time.sleep(0.02)

    t = threading.Thread(target=hold)
    t.start()
    try:
        procs[0].wait(90)
    finally:
        done.set()
        t.join()
    which = (app / "Skyfold.exe").read_bytes()[-3:]
    old_dll, new_dll = (app / "_internal/old.dll").exists(), (app / "_internal/new.dll").exists()
    assert (which, old_dll, new_dll) == ((b"OLD", True, False) if seconds == 3 else (b"NEW", False, True))
    if seconds == 60:  # nothing that could still repair it was thrown away
        assert list(app.glob("Skyfold.exe.old-*")) and list(app.glob("_internal.old-*"))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows access rights")
def test_an_update_keeps_the_rights_of_the_app_folder(tmp_path):
    made = up._make_stage(tmp_path)
    plain = tmp_path / "plain"
    plain.mkdir()

    def rights(p):
        out = subprocess.run(["icacls", str(p)], capture_output=True, text=True, errors="replace").stdout
        return sorted(line.replace(str(p), "").strip() for line in out.splitlines()[:-2] if line.strip())

    assert made.name.startswith(up.STAGE + "-") and rights(made) == rights(plain)


def test_a_damaged_folder_choice_is_said_and_only_when_drive_was_on(tmp_path, monkeypatch):
    import json

    from skyfold import config

    path = tmp_path / "settings.json"
    monkeypatch.setattr(config, "SETTINGS_FILE", path)
    for on, choice, lost in ((True, ["../x"], True), (False, ["../x"], False), (True, ["Work"], False)):
        path.write_text(json.dumps({"drive_enabled": on, "drive_folders": choice}), encoding="utf-8")
        s = config.Settings.load()
        assert s.folder_choice_lost is lost and s.drive_enabled is (on and not lost)
        assert "folder_choice_lost" not in {f.name for f in config.fields(s)}


def _made_up_update(app):
    (app / "_internal").mkdir(parents=True)
    exe = Path(os.environ["SystemRoot"], "System32", "where.exe").read_bytes()
    (app / "Skyfold.exe").write_bytes(exe + b"OLD")
    (app / "_internal/old.dll").write_bytes(b"old")
    stage = app / f"{up.STAGE}-probe"
    new = stage / "unpacked" / "Skyfold"
    (new / "_internal").mkdir(parents=True)
    (new / "Skyfold.exe").write_bytes(exe + b"NEW")
    (new / "_internal/new.dll").write_bytes(b"new")
    up._prepared[new] = stage.stat()
    return new


def _run_update(tmp_path, monkeypatch, app, new, hold=None):
    monkeypatch.setattr("skyfold.config.LOG_FILE", tmp_path / "log.txt")
    procs, done = [], threading.Event()
    up.start_install(new, app, pid=999999,
                     popen=lambda a, **k: procs.append(subprocess.Popen(a, **{**k, "cwd": str(tmp_path)})))
    t = threading.Thread(target=hold, args=(done,)) if hold else None
    if t:
        t.start()
    try:
        procs[0].wait(90)
    finally:
        done.set()
        if t:
            t.join()
    return (tmp_path / "log.txt").read_text("utf-8-sig")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell")
def test_a_new_exe_that_is_held_never_ends_up_beside_the_old_files(tmp_path, monkeypatch):
    app = tmp_path / "app"
    new = _made_up_update(app)

    def hold(done):
        while not done.is_set():
            try:
                with open(app / "Skyfold.exe", "rb") as f:
                    if f.read()[-3:] == b"NEW":
                        done.wait(60)
                        return
            except OSError:
                pass
            time.sleep(0.02)

    _run_update(tmp_path, monkeypatch, app, new, hold)
    which = (app / "Skyfold.exe").read_bytes()[-3:]
    assert (which == b"OLD") == (app / "_internal/old.dll").exists()
    assert (which == b"NEW") == (app / "_internal/new.dll").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell")
def test_an_update_starts_skyfold_from_a_folder_with_brackets(tmp_path, monkeypatch):
    app = tmp_path / "Tools [x64]" / "Skyfold"
    said = _run_update(tmp_path, monkeypatch, app, _made_up_update(app))
    assert "Cannot" not in said and "either" not in said


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell")
def test_an_update_waits_for_a_file_held_for_a_moment(tmp_path, monkeypatch):
    app = tmp_path / "app"
    new = _made_up_update(app)

    def hold(done):
        with open(app / "_internal/old.dll", "rb"):
            done.wait(4)

    assert "Update installed" in _run_update(tmp_path, monkeypatch, app, new, hold)


def test_a_download_folder_left_by_a_killed_skyfold_is_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PRIVATE_DIR", tmp_path / "private")
    (tmp_path / "private").mkdir()
    app = tmp_path / "app"
    left, mine = app / f"{up.STAGE}-left", app / f"{up.STAGE}-other"
    for folder in (left, mine):
        folder.mkdir(parents=True)
        (folder / "x").write_bytes(b"x")
    up._note_stage(left, left.stat())
    up.remove_unfinished(app)
    assert not left.exists() and mine.exists()  # only the exact folder that was written down
    up._note_stage(mine, SimpleNamespace(st_dev=1, st_ino=1))  # another folder of that name by now
    up.remove_unfinished(app)
    assert mine.exists() and not (tmp_path / "private/update-download.json").exists()


def test_a_folder_that_times_out_does_not_stop_the_sync_button(qapp, tmp_path, monkeypatch):  # noqa: F811
    from skyfold import auth, worker
    from skyfold.engine import Syncer
    from tests.test_engine import FakeRemote

    monkeypatch.setattr(worker, "STATE_DB", tmp_path / "d.db")
    monkeypatch.setattr(auth, "restore", lambda *a: None)
    monkeypatch.setattr(auth, "signed_out", lambda: False)
    w = worker.SyncWorker(config.Settings(apple_id="x@example.invalid", photos_dir_confirmed=True,
                                          photos_dir=str(tmp_path / "nas" / "Photos"), notifications=False))
    for m in ("_refresh_storage", "_refresh_avatar"):
        monkeypatch.setattr(w, m, lambda *a, **k: None)
    w.start()
    w._check_account()
    w.syncer = Syncer(w.state, FakeRemote(), w.settings, worker._Bridge(w))
    real_stat, real_resolve = os.stat, Path.resolve

    def away(p):
        return OSError(22, "The semaphore timeout period has expired", str(p), 121)

    def stat_(p, *a, **k):
        if "nas" in Path(str(p)).parts:
            raise away(p)
        return real_stat(p, *a, **k)

    def resolve(self, *a, **k):
        if "nas" in self.parts:
            raise away(self)
        return real_resolve(self, *a, **k)

    with monkeypatch.context() as m:
        m.setattr(os, "stat", stat_)
        m.setattr(Path, "resolve", resolve)
        w.sync_now()
    w.shutdown()
    w.poll.stop()
    assert w._last_state[0] != "syncing"
