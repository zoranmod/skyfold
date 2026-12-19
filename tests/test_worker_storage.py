"""Synthetic disk and SQLite failures at the boundaries between Qt and the sync engines."""

import sqlite3
from types import SimpleNamespace

import pytest

from skyfold import app, auth, worker
from skyfold.config import Settings
from skyfold.engine import OWNER_FILE, Syncer
from skyfold.state import State, account_key
from tests.test_engine import FakeRemote
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


@pytest.fixture
def subject(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "STATE_DB", tmp_path / "database.db")
    monkeypatch.setattr(auth, "restore", lambda *args: None)
    monkeypatch.setattr(auth, "signed_out", lambda: False)
    settings = Settings(apple_id="storage@example.invalid", photos_dir_confirmed=True,
                        photos_dir=str(tmp_path / "Photos"), notifications=False)
    w = worker.SyncWorker(settings)
    for method in ("_refresh_storage", "_refresh_avatar", "_ensure_watchers"):
        monkeypatch.setattr(w, method, lambda *a, **kw: None)
    yield w
    w.shutdown()
    if hasattr(w, "poll"):
        w.poll.stop()


def unavailable(*args, **kwargs):
    raise sqlite3.OperationalError("synthetic disk full")


def test_startup_recovers_as_one_unit_when_a_table_was_unavailable(subject, monkeypatch):
    w = subject
    with monkeypatch.context() as m:
        m.setattr(worker, "DriveState", unavailable)
        w.start()
        assert w._last_state[0] == "error" and w.poll.isActive()
        assert w.state is w.drive_state is w.notes_state is None
        poll = w.poll
    w.sync_now()
    assert w.state and w.drive_state and w.notes_state and w.poll is poll
    assert w._last_state[0] == "auth"


def test_a_damaged_database_is_never_replaced_by_an_empty_one(subject):
    worker.STATE_DB.write_bytes(b"damaged data")
    subject.start()
    assert subject.state is None and subject._last_state[0] == "error"
    subject.sync_now()
    assert worker.STATE_DB.read_bytes() == b"damaged data"


@pytest.mark.parametrize("failure", ["read", "write"])
def test_storage_failure_finishes_the_pass_with_an_error_and_a_retry_works(subject, monkeypatch, failure):
    w = subject
    w.start()
    w._check_account()
    w.syncer = Syncer(w.state, FakeRemote(), w.settings, worker._Bridge(w))
    with monkeypatch.context() as m:
        if failure == "read":
            m.setattr(w.state, "get", unavailable)
        else:
            w.state._db.execute("PRAGMA query_only=on")
        try:
            w.sync_now()
            assert not w.busy and w._last_state[0] == "error"
        finally:
            w.state._db.execute("PRAGMA query_only=off")
    w.sync_now()
    assert not w.busy and w._last_state[0] == "idle"


def test_failure_to_record_an_error_cannot_hide_the_error_itself(subject, monkeypatch):
    w = subject
    w.start()
    monkeypatch.setattr(w.state, "log_activity", unavailable)
    problems, shown = [], []
    w.activity.connect(lambda *args: shown.append(args))
    assert w._handle(worker.SyncError("test"), problems, "Photos")
    assert problems and len(shown) == 1 and shown[0][1] == "error"


@pytest.mark.parametrize("action", ["clear_history", "clear_activity", "restore_excluded"])
def test_an_unsaved_action_cannot_signal_that_the_history_was_cleared(subject, action):
    w = subject
    w.start()
    cleared = []
    w.historyCleared.connect(lambda: cleared.append(True))
    w.state._db.execute("PRAGMA query_only=on")
    if action == "clear_history":
        w.clear_history(100)
    else:
        getattr(w, action)()
    assert not cleared and w._last_state[0] == "error"


def test_background_db_error_cannot_end_as_success(subject, monkeypatch):
    import threading

    w = subject
    w.start()
    w.drive = SimpleNamespace(cancel_flag=threading.Event())
    w._drive_want_full = True
    w._set_state("idle", "finished")
    w._set_state("syncing", "drive", "drive")
    monkeypatch.setattr(w.state, "get", unavailable)
    w._drive_loop()
    assert w._drive_ui[0] == "error" and not w._drive_last


@pytest.mark.parametrize("reason", ["photos", "drive", "folders"])
def test_failed_settings_transition_waits_for_storage_before_using_new_paths(subject, monkeypatch, tmp_path, reason):
    from skyfold.drive_engine import Base

    w = subject
    w.start()
    w._check_account()
    w.state.set("library", "old_library")
    w.drive_state.put(Base("Garden", True, "e1", None, None, None, False))
    w.syncer = Syncer(w.state, FakeRemote(), w.settings, worker._Bridge(w))
    w.api = object()
    next_settings = w.settings.copy()
    if reason == "photos":
        next_settings.photos_dir = str(tmp_path / "new library")
    elif reason == "drive":
        next_settings.drive_dir = str(tmp_path / "new drive")
    else:
        next_settings.drive_folders = []
    with monkeypatch.context() as m:
        m.setattr(w.state if reason == "photos" else w.drive_state,
                  "drop_many" if reason == "folders" else "reset", unavailable)
        w.apply_settings(next_settings, reason == "photos", reason == "drive")
        w.sync_now()
        assert w._last_state[0] == "error" and w.syncer is w.drive is None
        assert w.state.get("library") == "old_library"
        assert "Garden" in w.drive_state.all()
    w.sync_now()
    assert w._last_state[0] == "auth" and w.settings == next_settings
    assert (w.state.get("library") is None) == (reason == "photos")
    assert ("Garden" in w.drive_state.all()) == (reason == "photos")


def test_db_error_preparing_notes_after_sign_in_does_not_leave_a_half_session(subject, monkeypatch):
    w = subject
    w.start()
    w.settings.notes_enabled = True
    monkeypatch.setattr(worker.auth, "make_current", lambda api: None)
    monkeypatch.setattr(worker, "ICloudRemote", lambda api: FakeRemote())
    monkeypatch.setattr(w.notes_state, "set", unavailable)
    w.set_api(object())
    assert w.api is w.syncer is w.notes is None and w._last_state[0] == "error"


def test_a_busy_database_does_not_expose_private_views_or_throw_in_a_ui_slot(subject, monkeypatch):
    w = subject
    w.start()
    w.settings.notes_enabled = True
    host = SimpleNamespace(worker=w, settings=w.settings.copy())
    monkeypatch.setattr(w.state, "get", unavailable)
    assert app.Controller._photos_source(host) is None
    assert app.Controller._notes_source(host) is None


@pytest.mark.parametrize("change", ["pending", "offline", "owner", "library", "setup"])
def test_gallery_never_pairs_the_old_index_with_another_library(subject, tmp_path, change):
    w = subject
    w.state = State(worker.STATE_DB)
    owner = account_key(w.settings.apple_id)
    w.state.set("account", owner)
    w.state.set("library", "library1")
    host = SimpleNamespace(worker=w, settings=w.settings.copy())
    root = tmp_path / "Photos"
    root.mkdir()
    marker = root / OWNER_FILE
    marker.write_text(f"{owner} library1")
    assert app.Controller._photos_source(host) == (w.state, root)
    if change == "pending":
        other = tmp_path / "Other"
        other.mkdir()
        (other / OWNER_FILE).write_text(f"{owner} library1")
        host.settings.photos_dir = str(other)
    elif change == "offline":
        marker.unlink()
    elif change == "owner":
        marker.write_text("unrelated library1")
    elif change == "library":
        marker.write_text(f"{owner} library2")
    else:
        host.settings.photos_dir_confirmed = False
    assert app.Controller._photos_source(host) is None
