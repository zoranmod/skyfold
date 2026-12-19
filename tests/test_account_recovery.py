"""A portable copy with old settings must not automatically enable the old account's folders."""

from types import SimpleNamespace

from skyfold import app, auth, worker
from skyfold.config import Settings
from skyfold.state import State, account_key
from tests.test_fable_review import _controller, qapp  # noqa: F401


def active_settings(tmp_path):
    return Settings(apple_id="new@example.invalid", photos_dir_confirmed=True, photos_upload=True,
                    photos_dir=str(tmp_path / "Photos"), drive_enabled=True, notes_enabled=True,
                    drive_dir=str(tmp_path / "Drive"), notes_dir=str(tmp_path / "Notes"))


def test_second_start_cannot_reactivate_folders_before_the_new_setup(qapp, tmp_path, monkeypatch):
    db = tmp_path / "state.db"
    old = State(db)
    old.set("account", account_key("old@example.invalid"))
    for _ in range(2):  # crash before the UI saved the reset
        w = worker.SyncWorker(active_settings(tmp_path))
        w.state = State(db)
        w._check_account()
        s = w.settings
        assert not (s.photos_upload or s.photos_dir_confirmed or s.notes_enabled or s.drive_enabled)

    # The user confirms a new location after the second start. It must stick.
    chosen = s.copy()
    chosen.photos_dir = str(tmp_path / "New")
    chosen.photos_dir_confirmed = True
    monkeypatch.setattr(w, "_apply_timers", lambda: None)
    monkeypatch.setattr(w, "_ensure_watchers", lambda: None)
    w.apply_settings(chosen, False)
    again = worker.SyncWorker(chosen)
    again.state = State(db)
    again._check_account()
    assert again.settings.photos_dir_confirmed


def test_foreign_database_also_resets_the_controllers_saved_view(qapp, tmp_path, monkeypatch):
    s = active_settings(tmp_path)
    w = worker.SyncWorker(s)
    w.state = State(tmp_path / "state.db")
    w.state.set("account", account_key("old@example.invalid"))
    c = _controller(s)
    c.worker = w
    c._notes_account = s.apple_id
    c.notices = SimpleNamespace(clear=lambda: None)
    monkeypatch.setattr(auth, "signed_out", lambda: False)
    w.folderChoiceRequired.connect(lambda owner: app.Controller._on_folder_choice_required(c, owner))
    w._check_account()
    assert c.settings == w.settings == Settings.load()
    assert not c.settings.drive_enabled and not c.settings.notes_enabled
    assert c.settings.drive_dir == s.drive_dir and c.settings.notes_dir == s.notes_dir
    assert not c.settings.photos_upload and not c.settings.photos_dir_confirmed


def test_stale_dialog_cannot_unlock_a_pending_setup(qapp, tmp_path, monkeypatch):
    stale = active_settings(tmp_path)
    w = worker.SyncWorker(stale)
    w.state = State(tmp_path / "state.db")
    w.state.set("account", account_key("old@example.invalid"))
    w._check_account()
    monkeypatch.setattr(w, "_apply_timers", lambda: None)
    monkeypatch.setattr(w, "_ensure_watchers", lambda: None)
    w.apply_settings(stale, True)
    assert w.needs_folder_choice and not w.settings.photos_dir_confirmed
    assert w.state.get("account_setup") == account_key(stale.apple_id)
    assert not w.settings.photos_upload and not w.settings.drive_enabled and not w.settings.notes_enabled


def test_a_fresh_choice_just_after_restart_does_not_need_to_be_made_twice(qapp, tmp_path, monkeypatch):
    s = active_settings(tmp_path)
    s.disconnect_folders()
    w = worker.SyncWorker(s)
    w.state = State(tmp_path / "state.db")
    for key in ("account", "account_setup"):
        w.state.set(key, account_key(s.apple_id))
    monkeypatch.setattr(w, "_apply_timers", lambda: None)
    monkeypatch.setattr(w, "_ensure_watchers", lambda: None)
    s.photos_dir_confirmed = True
    w.apply_settings(s, False)
    w._check_account()
    assert w.settings.photos_dir_confirmed and not w.needs_folder_choice
    assert w.state.get("account_setup") is None
