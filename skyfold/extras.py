"""Small iCloud extras: storage usage and Find My (list devices, play a sound)."""

from __future__ import annotations

import logging
from copy import copy
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from . import auth
from .auth import _describe
from .i18n import t
from .remote import AuthRequired, RemoteUnavailable, _translate
from .safelog import code as safe_code

log = logging.getLogger(__name__)


def _call(fn):
    try:
        return fn()
    except (AuthRequired, RemoteUnavailable, FindMyNeedsSignIn):
        raise
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc


def storage(api: Any) -> dict[str, Any]:
    """{"used": bytes, "total": bytes, "parts": [(label, bytes, key)]} for the iCloud plan.
    Keys seen: photos, backup, docs (iCloud Drive and app documents), mail, messages."""
    def run() -> dict[str, Any]:
        st = api.account.storage
        usage = st.usage
        parts = [(m.label, int(m.usage_in_bytes), str(key)) for key, m in st.usages_by_media.items()
                 if m.usage_in_bytes]
        return {"used": int(usage.used_storage_in_bytes), "total": int(usage.total_storage_in_bytes),
                "parts": sorted(parts, key=lambda p: -p[1])}
    return _call(run)


PHOTO_MAX = 8 * 1024 * 1024


def _card_photo_url(raw: Any) -> str | None:
    contacts = raw.get("contacts") if isinstance(raw, dict) else None
    contact = contacts[0] if isinstance(contacts, list) and contacts and isinstance(contacts[0], dict) else {}
    photo = contact.get("photo")
    url = photo.get("url") if isinstance(photo, dict) else None
    return url if isinstance(url, str) and url.startswith("https://") else None


def account_photo(api: Any) -> bytes | None:
    """The picture on the user's own card in Contacts ("My Card"), as iCloud.com shows it, or None
    when the card has none. Read-only, a few small requests.

    Apple answers the card only with the parameters its own Contacts web app sends (pyicloud's
    plain request got 400), and on some accounts only after the app's start-up request, whose
    tokens it then passes along: tried in that order, stopping at the first answer."""
    def get(url: str, params: dict) -> Any:
        try:
            r = api.session.get(url, params=params, timeout=30)
        except Exception as exc:  # noqa: BLE001 - pyicloud raises on Apple's error answers
            code = getattr(exc, "code", None) or getattr(getattr(exc, "response", None), "status_code", None)
            tried.append(safe_code(code) if code else type(exc).__name__)
            return None
        tried.append(safe_code(r.status_code))
        if r.status_code != 200:
            return None
        try:
            return r.json()
        except ValueError:
            return None

    def run() -> bytes | None:
        root = api.get_webservice_url("contacts") + "/co"
        params = dict(api.params)
        params.update({"clientVersion": "2.1", "locale": "en_US", "order": "last,first"})
        raw = get(f"{root}/mecard/", params) or get(f"{root}/mecard", params)
        if raw is None:
            start = get(f"{root}/startup", params)
            if isinstance(start, dict) and start.get("prefToken") is not None:
                params.update({"prefToken": start.get("prefToken"), "syncToken": start.get("syncToken")})
                raw = get(f"{root}/mecard/", params)
        if raw is None:
            log.info("Account picture: no card (answers %s)", ", ".join(tried))
            return None
        url = _card_photo_url(raw)
        if url is None:
            return None  # a card without a photo
        r = api.session.get(url, timeout=30, stream=True)
        try:
            if r.status_code != 200:
                log.info("Account picture: photo not downloaded (%s)", safe_code(r.status_code))
                return None
            kind = str(getattr(r, "headers", {}).get("Content-Type", "image/")).lower()
            if not kind.startswith("image/"):
                return None
            data = bytearray()
            for chunk in r.iter_content(64 * 1024):
                if len(data) + len(chunk) > PHOTO_MAX:
                    return None
                data += chunk
            return bytes(data) or None
        finally:
            close = getattr(r, "close", None)
            if close is not None:
                close()

    tried: list[str] = []
    return _call(run)


@dataclass
class Device:
    id: str
    name: str
    model: str
    battery: float | None  # 0..1
    charging: bool
    online: bool
    lat: float | None
    lon: float | None
    located_at: str | None  # ISO time of the last location fix
    can_sound: bool


class FindMyNeedsSignIn(Exception):
    """Apple wants the password again before it shows the devices (a sign-in restored from the
    saved session isn't always enough for Find My). The password is never stored, so the user
    signs in once more."""


def sign_in_again_text() -> str:
    return t("Sign in again to see your devices. Photos, Drive and Notes keep syncing without this step. "
             "Skyfold does not save your password.")


def _check_session(api: Any) -> None:
    if not auth.is_current(api) or auth.signed_out():
        raise FindMyNeedsSignIn(sign_in_again_text())


def _number(value: Any, limit: int) -> float | None:
    if type(value) in (int, float) and -limit <= value <= limit:
        return float(value)
    return None


def devices(api: Any, refresh: bool = False) -> list[Device]:
    """Devices on the account (and family, if shared) with their last reported location.

    We deliberately don't ask Apple to locate the devices again: while a fresh fix is in
    progress Apple returns the devices without battery and online status. The devices report
    their location regularly on their own, so the last known one is usually minutes old.
    """
    def run() -> list[Device]:
        _check_session(api)
        try:
            # The pinned manager merges responses without removing absent devices, and
            # with the monitor disabled a second window sees its initial result forever.
            # Fetch a new snapshot without disturbing an in-flight Play sound request.
            if getattr(api, "_devices", None) is not None:
                snapshot = copy(api)
                snapshot._devices = None
                mgr = snapshot.devices
                _check_session(api)
                api._devices = mgr
            else:
                mgr = api.devices
                if refresh and getattr(api, "_devices", None) is not mgr:
                    mgr.refresh(locate=False)
        except Exception as exc:  # noqa: BLE001
            from pyicloud.exceptions import (PyiCloudAuthRequiredException, PyiCloudFailedLoginException,
                                              PyiCloudNoDevicesException)

            if isinstance(exc, PyiCloudNoDevicesException):
                api._devices = None
                return []
            chain = [exc, exc.__cause__, exc.__context__]
            if any(isinstance(e, (PyiCloudFailedLoginException, PyiCloudAuthRequiredException))
                   or safe_code(getattr(e, "code", None)) in ("401", "421", "450") for e in chain):
                log.info("Find My wants a fresh sign-in: %s", _describe(exc))
                api._devices = None
                raise FindMyNeedsSignIn(sign_in_again_text()) from exc
            log.info("Find My refresh failed: %s", _describe(exc))
            raise  # the window keeps the previous list and labels it with its actual time
        out: list[Device] = []
        for dev_id, dev in mgr.devices.items():
            data = dev.data
            loc = None
            try:
                loc = dev.location
            except Exception:  # noqa: BLE001
                loc = None
            loc = loc if isinstance(loc, dict) else {}
            lat, lon = _number(loc.get("latitude"), 90), _number(loc.get("longitude"), 180)
            if lat is None or lon is None:
                lat = lon = None
            ts = None
            stamp = _number(loc.get("timeStamp"), 253402300799999)
            if stamp and stamp > 0:
                try:
                    ts = datetime.fromtimestamp(stamp / 1000, timezone.utc).isoformat()
                except (OSError, ValueError, OverflowError):
                    pass
            battery = _number(data.get("batteryLevel"), 1)
            out.append(Device(
                id=str(dev_id),
                name=str(data.get("name") or dev.name),
                model=str(data.get("deviceDisplayName") or getattr(dev, "model_name", "")),
                # (0 with the status "Unknown": Apple has no reading, not an empty battery)
                battery=battery if battery is not None and (battery > 0 or (
                    battery == 0 and str(data.get("batteryStatus", "")).lower() != "unknown")) else None,
                charging=str(data.get("batteryStatus", "")).lower() == "charging",
                online=str(data.get("deviceStatus")) == "200",
                lat=lat,
                lon=lon,
                located_at=ts,
                can_sound=bool(getattr(dev, "sound_available", True)),
            ))
        return sorted(out, key=lambda d: (not d.online, d.name.lower()))
    return _call(run)


def play_sound(api: Any, device_id: str) -> None:
    def run() -> None:
        from .drive_remote import _before_send

        _check_session(api)
        dev = api.devices.devices[device_id]
        with _before_send(getattr(api, "session", None), lambda: _check_session(api)):
            dev.play_sound(subject="Skyfold")
    _call(run)
