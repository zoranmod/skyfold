"""The real pinned session files, a made-up Apple response and no network."""

import json
from pathlib import Path

import pytest
from pyicloud import PyiCloudService

from skyfold import auth, worker
from skyfold.config import Settings
from tests.test_signin_lifecycle import pump, start, ui  # noqa: F401

ONE = "test.name@example.invalid"
OTHER = "testname@example.invalid"  # pyicloud strips punctuation for both filenames


def fake_response(api, *args, **kw):
    api.data = {"hsaTrustedBrowser": True, "dsInfo": {"hsaVersion": 2, "dsid": "sample"}, "webservices": {}}
    api.session.data["session_token"] = "test session"
    api.session.cookies.set("test", "test cookie", domain=".icloud.com", path="/")
    api.session._save_session_data()


@pytest.fixture
def local(monkeypatch):
    monkeypatch.setattr(PyiCloudService, "authenticate", fake_response)
    auth._serialize_session_saves()


def test_login_is_not_saved_until_its_window_accepts_it(local):
    candidate = auth.start_login(ONE, "test password").api
    assert candidate._password_raw is None
    assert not list(auth.SESSION_DIR.iterdir())
    auth.commit_login(candidate)
    assert json.loads(Path(candidate.session.session_path).read_text())["session_token"] == "test session"
    assert "test cookie" in Path(candidate.session.cookiejar_path).read_text()


def test_discarded_try_does_not_displace_the_last_good_session(local, monkeypatch):
    old = auth.start_login(ONE, "test password").api
    auth.commit_login(old)
    original = {p: p.read_bytes() for p in auth.SESSION_DIR.iterdir()}
    monkeypatch.setattr(auth, "_CURRENT", None)  # next start
    other = auth.start_login(ONE, "another password").api
    other.session.data["session_token"] = "cancelled"
    other.session._save_session_data()
    assert {p: p.read_bytes() for p in auth.SESSION_DIR.iterdir()} == original


def test_lookalike_pyicloud_filename_does_not_mix_accounts(local, monkeypatch):
    old = auth.start_login(ONE, "test password").api
    old.session.data["trust_token"] = "previous"
    auth.commit_login(old)
    monkeypatch.setattr(auth, "_CURRENT", None)
    called = []

    def login(api, *args, **kw):
        called.append((api.session.data.get("trust_token"), api.session.cookies.get("test")))
        fake_response(api)

    monkeypatch.setattr(PyiCloudService, "authenticate", login)
    assert auth.restore(OTHER) is None and called == []
    other = auth.start_login(OTHER, "another password").api
    assert other.session.session_path == old.session.session_path
    assert called == [(None, None)]
    auth.commit_login(other)
    assert auth.restore(OTHER.upper()) is not None


def test_restoring_after_sign_out_cannot_revive_a_session(local, monkeypatch):
    auth.commit_login(auth.start_login(ONE, "test password").api)

    def during_restore(api):
        auth.logout()
        fake_response(api)

    monkeypatch.setattr(PyiCloudService, "authenticate", during_restore)
    assert auth.restore(ONE) is None
    assert auth.signed_out() and not auth.SESSION_DIR.exists()


def test_old_restore_cannot_replace_a_newer_login(local, monkeypatch):
    auth.commit_login(auth.start_login(ONE, "test password").api)
    newer = auth.start_login(OTHER, "another password").api

    def during_restore(api):
        auth.commit_login(newer)
        fake_response(api)

    monkeypatch.setattr(PyiCloudService, "authenticate", during_restore)
    assert auth.restore(ONE) is None and auth._CURRENT is newer.session


def test_worker_discards_a_stale_queued_sign_in_after_sign_out(local):
    api = auth.start_login(ONE, "test password").api
    auth.commit_login(api)
    auth.logout()
    w = worker.SyncWorker(Settings(apple_id=ONE, photos_dir_confirmed=True, paused=True))
    used = []
    w._storage_ready = lambda: True
    w._prepare_services = used.append
    w.set_api(api)
    assert not used and auth._CURRENT is not api.session


def test_only_a_bookmarks_choice_is_also_retired_at_startup(tmp_path):
    from skyfold.state import State, account_key

    w = worker.SyncWorker(Settings(apple_id=ONE, photos_dir_confirmed=False, bookmarks_enabled=True))
    w.state = State(tmp_path / "owner.sqlite")
    w.state.set("account", account_key(OTHER))
    w._check_account()
    assert w.needs_folder_choice and not w.settings.bookmarks_enabled
    assert w.state.get("account_setup") == account_key(ONE)


def test_sign_out_discards_even_a_hidden_sign_in_attempt(ui, monkeypatch):
    qt, controller, accepted, _ = ui
    dialog, _, _ = start(ui, monkeypatch)
    assert pump(qt, dialog.code.isVisible)
    dialog.close()  # usually hides, preserving the code entry
    controller._find_my_after_login = True
    controller.sign_out()
    dialog._finish()  # the old code reply has finally arrived
    assert not accepted and dialog._cancelled and dialog.api is None
    assert not controller._find_my_after_login


def test_cookie_file_keeps_its_own_identity_across_an_interrupted_swap(local, monkeypatch):
    old = auth.start_login(ONE, "test password").api
    auth.commit_login(old)
    cookies = Path(old.session.cookiejar_path)
    old_bytes = cookies.read_bytes()
    new = auth.start_login(OTHER, "test password").api
    auth.commit_login(new)
    assert auth.restore(OTHER) is not None
    cookies.write_bytes(old_bytes)  # simulate the old cookie file still being in place
    monkeypatch.setattr(auth, "_CURRENT", None)
    assert auth.restore(OTHER) is None


def test_unmarked_legacy_session_migrates_after_validation(local, monkeypatch):
    old = auth.start_login(ONE, "test password").api
    auth.commit_login(old)
    path = Path(old.session.session_path)
    jar = Path(old.session.cookiejar_path)
    data = json.loads(path.read_text())
    data.pop("_skyfold_owner", None)
    path.write_text(json.dumps(data))
    jar.write_bytes(b"\n".join(line for line in jar.read_bytes().splitlines() if not line.startswith(b"# Skyfold")) + b"\n")
    monkeypatch.setattr(auth, "_CURRENT", None)
    seen = []

    def authenticate(api):
        seen.append((api.session.data.get("session_token"), api.session.cookies.get("test")))
        fake_response(api)

    monkeypatch.setattr(PyiCloudService, "authenticate", authenticate)
    assert auth.restore(ONE)
    assert seen == [("test session", "test cookie")]
    assert "_skyfold_owner" in json.loads(path.read_text())


def test_unrelated_files_are_preserved_when_switching_accounts(local):
    a = auth.start_login(ONE, "test password").api
    keep = auth.SESSION_DIR / "instructions.txt"
    keep.write_bytes(b"unrelated")
    auth.commit_login(a)
    assert keep.read_bytes() == b"unrelated"
    auth.logout()
    assert list(auth.SESSION_DIR.iterdir()) == [keep]


def test_a_new_login_after_sign_out_does_not_reuse_leftover_trust(local, monkeypatch):
    api = auth.start_login(ONE, "test password").api
    api.session.data["trust_token"] = "old trust"
    auth.commit_login(api)
    auth.SIGNED_OUT.touch()  # the old files could not be removed
    seen = []

    def inspect(candidate, **kw):
        seen.append((candidate.session.data.get("trust_token"), candidate.session.cookies.get("test")))
        fake_response(candidate)

    monkeypatch.setattr(PyiCloudService, "authenticate", inspect)
    auth.start_login(ONE, "test password")
    assert seen == [(None, None)] and auth.signed_out()


@pytest.mark.parametrize("broken", [b"null", b"[]", b'"text"', b"{", b"\xff\xfe", b'{"client_id": []}'])
def test_broken_saved_session_does_not_block_manual_login_or_lend_cookies(local, monkeypatch, broken):
    old = auth.start_login(ONE, "synthetic").api
    auth.commit_login(old)
    path = Path(old.session.session_path)
    path.write_bytes(broken)
    monkeypatch.setattr(auth, "_CURRENT", None)
    seen = []

    def check(api, **kw):
        seen.append(api.session.cookies.get("test"))
        fake_response(api)

    monkeypatch.setattr(PyiCloudService, "authenticate", check)
    assert auth.restore(ONE) is None and not seen
    new = auth.start_login(ONE, "synthetic").api
    assert seen == [None] and path.read_bytes() == broken
    auth.commit_login(new)
    assert auth.restore(ONE) is not None


@pytest.mark.parametrize("part", ["session", "cookiejar"])
def test_an_unwritable_session_cannot_publish_a_login_or_remove_previous_files(local, monkeypatch, part):
    old = auth.start_login(ONE, "synthetic").api
    auth.commit_login(old)
    previous = {p: p.read_bytes() for p in auth.SESSION_DIR.iterdir()}
    new = auth.start_login(OTHER, "synthetic").api  # same basename
    new.session.data["session_token"] = "new"
    new.session.cookies.set("test", "new cookie", domain=".icloud.com", path="/")
    replace = auth.os.replace

    def unavailable(src, dst):
        if str(dst).endswith("." + part):
            raise OSError("test disk full")
        return replace(src, dst)

    with monkeypatch.context() as m:
        m.setattr(auth.os, "replace", unavailable)
        with pytest.raises(OSError):
            auth.commit_login(new)
    assert auth.is_current(old) and not auth.is_current(new)
    assert {p: p.read_bytes() for p in auth.SESSION_DIR.iterdir()} == previous
    auth.commit_login(new)
    assert auth.is_current(new) and auth.restore(OTHER) is not None


@pytest.mark.parametrize("needs_code", [True, False])
def test_retry_saving_an_accepted_login_without_repeating_authentication(ui, monkeypatch, needs_code):
    app, controller, accepted, _ = ui
    codes, saves = [], []
    monkeypatch.setattr(auth, "submit_code", lambda api, code: codes.append(code))

    def save(settings):
        saves.append(settings.apple_id)
        if len(saves) == 1:
            raise OSError("synthetic file unavailable")

    monkeypatch.setattr(Settings, "save", save)
    dlg, _, api = start(ui, monkeypatch, needs_code=needs_code)
    if needs_code:
        assert pump(app, dlg.code.isVisible)
        dlg.code.setText("123456")
    assert pump(app, dlg.error.isVisible) and not accepted
    assert not dlg.code.text() and not dlg.password.text()
    assert not dlg.email.isEnabled() and not dlg.password.isEnabled() and not dlg.code.isEnabled()
    assert dlg.ok.isEnabled() and dlg.ok.text() == "Try again"
    dlg.ok.click()
    assert pump(app, lambda: accepted == [api])
    assert saves == ["demo@example.invalid"] * 2 and codes == (["123456"] if needs_code else [])
    assert "login" not in controller._dialogs
