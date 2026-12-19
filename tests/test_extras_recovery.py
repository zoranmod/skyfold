"""Synthetic device metadata, diagnostics and account pictures. No service calls."""

import logging
from types import SimpleNamespace

import pytest
from pyicloud import PyiCloudService, exceptions

from skyfold import auth, avatar, extras, worker
from skyfold.config import Settings
from skyfold.ui import dialogs, theme
from tests.test_avatar import _png, _Api, PHOTO_URL
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


def device(**changes):
    data = {"name": "Phone", "deviceStatus": "200", "batteryLevel": .45, "deviceDisplayName": "Test"}
    data.update(changes)
    return SimpleNamespace(data=data, location=data.get("location"), sound_available=True)


def test_refresh_failure_is_not_reported_as_a_success():
    def refresh(**kwargs):
        raise extras.RemoteUnavailable("offline")

    mgr = SimpleNamespace(refresh=refresh, devices={"one": device()})
    with pytest.raises(extras.RemoteUnavailable):
        extras.devices(SimpleNamespace(devices=mgr), refresh=True)


def test_failed_refresh_that_needs_a_login_is_actionable():
    def refresh(**kwargs):
        raise exceptions.PyiCloudFailedLoginException("no password")

    mgr = SimpleNamespace(refresh=refresh, devices={"one": device()})
    with pytest.raises(extras.FindMyNeedsSignIn):
        extras.devices(SimpleNamespace(devices=mgr), refresh=True)


def test_reopening_find_my_uses_a_current_list_without_forcing_a_fix(tmp_path, monkeypatch):
    api = PyiCloudService("device@example.invalid", None, cookie_directory=str(tmp_path), authenticate=False,
                          refresh_interval=None)
    monkeypatch.setattr(api, "get_webservice_url", lambda _: "https://find.example.invalid")
    snapshots = [["one", "two"], ["two"], []]
    requests = []

    def post(*args, **kwargs):
        requests.append(kwargs["json"])
        data = [dict(device().data, id=identifier, features={"SND": True}) for identifier in snapshots.pop(0)]
        return SimpleNamespace(json=lambda: {"content": data, "serverContext": {"example": True}})

    monkeypatch.setattr(api.session, "post", post)
    assert {d.id for d in extras.devices(api)} == {"one", "two"}
    assert [d.id for d in extras.devices(api)] == ["two"]
    assert extras.devices(api, refresh=True) == []
    assert len(requests) == 3 and not any(r["clientContext"].get("shouldLocate") for r in requests)


@pytest.mark.parametrize("location", [
    {"latitude": 2}, {"latitude": 1, "longitude": float("nan")}, {"latitude": 100, "longitude": 3},
    {"latitude": 1, "longitude": "invalid", "timeStamp": "yesterday"},
])
def test_bad_location_or_battery_cannot_break_the_other_devices(qapp, location):
    mgr = SimpleNamespace(devices={"bad": device(location=location, batteryLevel=float("inf")),
                                   "ok": device(location={"latitude": 0, "longitude": 0})})
    result = {d.id: d for d in extras.devices(SimpleNamespace(devices=mgr))}
    assert result["bad"].battery is None
    assert result["bad"].lat is result["bad"].lon is None
    assert not dialogs.DeviceRow(result["bad"], theme.LIGHT, lambda: None).map_btn.isEnabled()
    assert result["ok"].lat == result["ok"].lon == 0


def test_play_sound_does_not_use_a_retired_session(monkeypatch):
    calls = []
    dev = SimpleNamespace(play_sound=lambda **kwargs: calls.append(kwargs))
    api = SimpleNamespace(devices=SimpleNamespace(devices={"one": dev}))
    monkeypatch.setattr(auth, "is_current", lambda api: False)
    with pytest.raises(extras.FindMyNeedsSignIn):
        extras.play_sound(api, "one")
    assert calls == []


def test_profile_picture_io_error_does_not_abort_sync(monkeypatch):
    w = worker.SyncWorker(Settings(apple_id="account@example.test"))
    w.api = object()
    monkeypatch.setattr(extras, "account_photo", lambda _: b"made up")

    def fail(*a, **kw):
        raise PermissionError("busy")

    monkeypatch.setattr(avatar, "save", fail)
    w._refresh_avatar()


def test_a_failed_avatar_swap_does_not_leave_the_photo_on_disk(tmp_path, monkeypatch, qapp):
    def busy(*a):
        raise PermissionError("locked")

    with monkeypatch.context() as m:
        m.setattr(avatar.os, "replace", busy)
        try:
            avatar.save("account@example.test", _png(20, 20), tmp_path)
        except PermissionError:
            pass
    assert not list(tmp_path.iterdir())


def test_forget_only_removes_account_pictures(tmp_path, qapp):
    user = tmp_path / "account-picture.png"
    user.write_bytes(b"unrelated")
    assert avatar.save("user@example.test", _png(50, 50), tmp_path)
    avatar.forget_all(tmp_path)
    assert list(tmp_path.iterdir()) == [user]


def test_retired_avatar_cannot_reappear_when_decoding_finishes(tmp_path, qapp):
    assert not avatar.save("user@example.test", _png(40, 40), tmp_path, current=lambda: False)
    assert not list(tmp_path.iterdir())


def test_zero_percent_is_a_known_battery_level():
    mgr = SimpleNamespace(devices={"empty": device(batteryLevel=0)})
    assert extras.devices(SimpleNamespace(devices=mgr))[0].battery == 0


def test_untrusted_contact_codes_are_not_logged(caplog):
    def fail(*a, **kw):
        error = ValueError()
        error.code = "synthetic-private-value"
        raise error

    api = _Api(None)
    api.session.get = fail
    with caplog.at_level(logging.INFO, logger=extras.log.name):
        assert extras.account_photo(api) is None
    assert "synthetic-private-value" not in caplog.text


def test_bad_picture_response_is_always_closed():
    api = _Api({"contacts": [{"photo": {"url": PHOTO_URL}}]}, status=404)
    closed = []

    def get(url, **kwargs):
        r = api._get(url, **kwargs)
        r.close = lambda: closed.append(url)
        return r

    api.session.get = get
    assert extras.account_photo(api) is None
    assert PHOTO_URL in closed
