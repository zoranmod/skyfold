"""Apple ID sign-in. The password is never stored; only Apple's session cookies are kept, in %LOCALAPPDATA%/Skyfold/session."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import PRIVATE_DIR, SESSION_DIR

SIGNED_OUT = PRIVATE_DIR / "signed-out"  # set by Sign out; a session left behind is then never used
from .i18n import t
from .netpolicy import NetworkPolicyBlocked
from .safelog import value
from .state import account_key

log = logging.getLogger(__name__)


class LoginError(Exception):
    pass


class Offline(Exception):
    """Apple could not be reached; the saved session may still be fine."""


_SAVE_LOCK = threading.RLock()  # also guards _CURRENT: checked and saved in one step
_CURRENT: Any = None  # the PyiCloudSession whose state belongs on disk (None: any)
_OWNER = "_skyfold_owner"  # private metadata, read and removed before any requests
_JAR_MARK = b"# Skyfold owner: "
TIMEOUT = (20, 300)  # connect, read (per chunk): a stalled connection must not hang a thread forever


def _prepare_session(api: Any, apple_id: str) -> bool:
    """Hold writes until validation or explicit acceptance. pyicloud's filenames ignore
    punctuation, so two different addresses can otherwise load each other's tokens."""
    from pyicloud.session import PyiCloudSession

    session = getattr(api, "session", None)
    if not isinstance(session, PyiCloudSession):
        return True
    session._skyfold_managed = True
    if getattr(session, "_skyfold_invalid_session", False):
        return False
    owner = account_key(apple_id)
    saved = session.data.pop(_OWNER, None)
    cookie_owner = None
    try:
        with open(session.cookiejar_path, "rb") as jar:
            jar.seek(max(0, jar.seek(0, os.SEEK_END) - 64))
            line = jar.read().rstrip().rpartition(b"\n")[2]
            if line.startswith(_JAR_MARK):
                cookie_owner = line[len(_JAR_MARK):].decode("ascii", "replace")
    except FileNotFoundError:
        pass
    except OSError:
        return False
    # Older Skyfold versions had neither mark. Adopt those only after successful validation.
    return not signed_out() and saved in (None, owner) and cookie_owner in (None, owner)


def is_current(api: Any) -> bool:
    """A queued login/restore must never republish a session retired in the meantime."""
    session = getattr(api, "session", None)
    if not getattr(session, "_skyfold_managed", False):
        return True
    with _SAVE_LOCK:
        return session is _CURRENT and not _SIGNED_OUT_NOW


def make_current(api: Any) -> None:
    """This sign-in is the one in use: from now on only its session is saved to disk. An older
    session object that is still finishing a request must not overwrite the new token with its
    old one (the next start would then restore a stale sign-in)."""
    global _CURRENT
    session = getattr(api, "session", None)
    with _SAVE_LOCK:
        _CURRENT = session
        if session is not None:
            try:
                session._save_session_data()
            except Exception as exc:  # noqa: BLE001
                log.warning("Couldn't save the session: %s", _describe(exc))


_DELIVERY = ("sms", "voice", "trusted_device", "device", "security_key", "unknown")  # known ways a code is sent


def _describe(exc: BaseException) -> str:
    """What went wrong, safe for the log and the window (see safelog)."""
    from .safelog import describe

    return describe(exc)


def _server_code(code: Any) -> bool:
    """429 or 5xx, also when Apple sends the number as text ("503")."""
    try:
        n = int(str(code).strip())
    except (TypeError, ValueError):
        return False
    return n == 429 or 500 <= n <= 599


def _trouble_in(exc: BaseException) -> bool:
    from pyicloud.exceptions import PyiCloudConnectionException
    from requests.exceptions import ConnectionError as RequestsConnectionError, Timeout

    if isinstance(exc, (PyiCloudConnectionException, RequestsConnectionError, Timeout)):
        return True
    return _server_code(getattr(exc, "code", None)) or \
        _server_code(getattr(getattr(exc, "response", None), "status_code", None))


def _had_trouble(api: Any) -> bool:
    return bool(getattr(getattr(api, "session", None), "_skyfold_trouble", False))


def _verification_page(method: str, url: str, exc: BaseException) -> Any:
    """After the password, pyicloud asks Apple for the two-factor page (GET .../appleauth/auth as
    HTML). Apple may answer it with 409 "verification needed" together with the page itself; pyicloud
    would raise on that 409 and the sign-in stops. Hand pyicloud the page it asked for instead."""
    from urllib.parse import urlparse

    from pyicloud.exceptions import PyiCloudAPIResponseException

    response = getattr(exc, "response", None)
    if (not isinstance(exc, PyiCloudAPIResponseException) or str(method).upper() != "GET"
            or response is None or getattr(response, "status_code", None) != 409
            or not urlparse(url).path.rstrip("/").endswith("/appleauth/auth")
            or "html" not in str(response.headers.get("Content-Type", "")).lower()):
        return None
    log.info("Sign-in: Apple sent the two-factor page with status 409; continuing with it")
    return response


def _replace_file(target: str, write: Any) -> None:
    """Write a new version next to `target`, then swap it in: a crash or power loss mid-write
    leaves the previous file whole instead of a cut-off one (which would mean signing in again)."""
    import tempfile

    fd, tmp = tempfile.mkstemp(prefix="skyfold-", suffix=".tmp", dir=os.path.dirname(target) or ".")
    os.close(fd)
    try:
        write(tmp)
        for attempt in range(5):
            try:
                os.replace(tmp, target)
                return
            except PermissionError:  # Windows: the file is open elsewhere for a moment
                if attempt == 4:
                    raise
                time.sleep(0.05)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _save_atomically(session: Any, *, required: bool = False) -> bool:
    """pyicloud's own save, but each file is replaced in one step. False: this pyicloud doesn't
    look like the one this was written for, so its own save is used."""
    import json
    from http.cookiejar import LWPCookieJar

    try:
        from pyicloud.session import NON_PERSISTED_SESSION_KEYS
        data = {k: v for k, v in dict(session._data).items() if k not in NON_PERSISTED_SESSION_KEYS}
        session_path, jar_path = session.session_path, session.cookiejar_path
        cookies = session.cookies
    except (ImportError, AttributeError):
        return False
    folder = os.path.dirname(session_path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    name = getattr(getattr(session, "service", None), "account_name", None)
    owner = account_key(name) if isinstance(name, str) and name else ""
    if owner:
        data[_OWNER] = owner

    def write_session(tmp: str) -> None:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())

    try:
        _replace_file(session_path, write_session)
    except OSError as exc:
        if required:
            raise
        log.warning("Couldn't save the session: %s", _describe(exc))
        return True
    if not jar_path:
        return True
    try:
        jar = cookies.copy()  # responses running at the same time may change the live jar

        def write_jar(tmp: str) -> None:
            LWPCookieJar.save(jar, filename=tmp, ignore_discard=True, ignore_expires=False)
            with open(tmp, "ab") as f:
                if owner:
                    # LWP cookie files permit comments. Keep each half self-identifying
                    # if Windows exits between the two independent file replacements.
                    f.write(_JAR_MARK + owner.encode("ascii") + b"\n")
                    f.flush()
                os.fsync(f.fileno())

        _replace_file(jar_path, write_jar)
    except (OSError, ValueError, RuntimeError) as exc:
        if required:
            raise
        log.warning("Couldn't save the session cookies: %s", _describe(exc))
    return True


def _serialize_session_saves() -> None:
    """pyicloud rewrites the session files after every request. Drive downloads run several
    requests at once, so those writes must take turns or the saved sign-in could be corrupted."""
    from pyicloud.session import PyiCloudSession

    from . import netpolicy

    netpolicy.install()  # before the first request: only Apple's iCloud (and GitHub's updates)
    original = PyiCloudSession._save_session_data
    if getattr(original, "_skyfold_locked", False):
        return
    original_load = PyiCloudSession._load_session_data

    def load(self: Any) -> None:
        # The pinned constructor calls .get() immediately after loading JSON. A bad
        # file must neither lock out manual sign-in nor lend cookies to another login.
        with _SAVE_LOCK:
            try:
                original_load(self)
            except (ValueError, RecursionError):
                self._data = {}
            data = self._data
            if (not isinstance(data, dict)
                    or (not data and not _known_missing(Path(self.session_path)))
                    or any(data.get(k) is not None and not isinstance(data[k], str)
                           for k in ("client_id", "session_token", "trust_token", _OWNER))):
                self._skyfold_invalid_session = True
                self._data = {}
                self.cookies.clear()

    PyiCloudSession._load_session_data = load  # type: ignore[method-assign]

    def save(self: Any) -> None:
        import os

        with _SAVE_LOCK:  # checked under the same lock that sign-in and sign-out change it with
            if self is not _CURRENT and (_CURRENT is not None or getattr(self, "_skyfold_managed", False)):
                return  # a replaced sign-in: never write its old token over the new one
            folder = getattr(self, "_cookie_directory", None)
            if folder and not os.path.isdir(folder):
                return  # signed out meanwhile: don't bring the session back
            if not _save_atomically(self):
                original(self)

    save._skyfold_locked = True  # type: ignore[attr-defined]
    PyiCloudSession._save_session_data = save  # type: ignore[method-assign]

    original_request = PyiCloudSession._request

    def request(self: Any, method: str, url: str, **kwargs: Any) -> Any:
        if kwargs.get("timeout") is None:
            kwargs["timeout"] = TIMEOUT
        try:
            response = original_request(self, method, url, **kwargs)
        except Exception as exc:  # noqa: BLE001
            page = _verification_page(method, url, exc)
            if page is None:
                if _trouble_in(exc):
                    self._skyfold_trouble = True  # pyicloud may swallow it and fall back to a password
                raise
            return page
        if _server_code(getattr(response, "status_code", None)):
            self._skyfold_trouble = True
        return response

    PyiCloudSession._request = request  # type: ignore[method-assign]

    original_raw = PyiCloudSession._request_raw

    def request_raw(self: Any, method: str, url: str, **kwargs: Any) -> Any:
        if kwargs.get("timeout") is None:
            kwargs["timeout"] = TIMEOUT
        return original_raw(self, method, url, **kwargs)

    PyiCloudSession._request_raw = request_raw  # type: ignore[method-assign]


@dataclass
class LoginStep:
    api: Any
    needs_code: bool
    notice: str = ""


def _known_missing(p: Path) -> bool:
    try:
        os.lstat(p)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False
    return False


_SIGNED_OUT_NOW = False  # Sign out in this run (holds even when the mark couldn't be written)


def signed_out() -> bool:
    """Signed out with Sign out (and not signed in since). A mark that can't be looked at counts as there."""
    return _SIGNED_OUT_NOW or not _known_missing(SIGNED_OUT)


def restore(apple_id: str) -> Any | None:
    """Reuse the saved session. Returns None when the user has to sign in again."""
    from pyicloud import PyiCloudService

    with _SAVE_LOCK:
        if not apple_id or not SESSION_DIR.exists() or signed_out():
            return None  # a sign-out mark that can't be looked at counts as there
        previous = _CURRENT
    from pyicloud.exceptions import PyiCloudConnectionException
    from requests.exceptions import ConnectionError as RequestsConnectionError, Timeout

    api = None
    try:
        # authenticate=False skips pyicloud's Windows Credential Manager lookup (we never store
        # the password there); the saved session token is then validated explicitly.
        _serialize_session_saves()
        api = PyiCloudService(apple_id, None, cookie_directory=str(SESSION_DIR), authenticate=False,
                              refresh_interval=None)  # no background Find My polling
        if not _prepare_session(api, apple_id):
            return None
        api.authenticate()
    except (PyiCloudConnectionException, RequestsConnectionError, Timeout) as exc:
        raise Offline(_describe(exc)) from exc
    except NetworkPolicyBlocked as exc:  # not "sign in again": the address was refused here
        raise Offline(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - anything else means "sign in again"
        # pyicloud falls back to a password login when validating the token fails, and a 5xx there
        # then ends as "No password set": an outage seen on the way is still an outage
        if _server_trouble(exc) or _had_trouble(api):
            log.warning("Session restore: Apple's servers answered with an error (%s); trying again later",
                        _describe(exc))
            raise Offline(_describe(exc)) from exc
        log.warning("Session restore failed: %s", _describe(exc))
        return None
    if (api.requires_2fa or api.requires_2sa) and _had_trouble(api):
        log.warning("Session restore: Apple's servers had trouble; trying again later")
        raise Offline("Apple's servers answered with an error")
    if api.requires_2fa or api.requires_2sa:
        log.warning("Session restore: Apple asks for two-factor authentication again (trusted=%s)",
                    value(getattr(api, "is_trusted_session", None)))
        return None
    with _SAVE_LOCK:
        if _CURRENT is not previous or signed_out():
            return None  # Sign out or a different sign-in won while Apple was answering
        make_current(api)
    return api


def _server_trouble(exc: BaseException) -> bool:
    """An Apple 5xx or a connection problem anywhere in the exception chain."""
    from pyicloud.exceptions import PyiCloudAPIResponseException, PyiCloudConnectionException
    from requests.exceptions import ConnectionError as RequestsConnectionError, Timeout

    seen: set[int] = set()
    e: BaseException | None = exc
    while e is not None and id(e) not in seen:
        seen.add(id(e))
        if isinstance(e, (PyiCloudConnectionException, RequestsConnectionError, Timeout)):
            return True
        code = getattr(e, "code", None)
        if isinstance(e, PyiCloudAPIResponseException) and _server_code(code):
            return True
        e = e.__cause__ or e.__context__
    return False


def start_login(apple_id: str, password: str) -> LoginStep:
    from pyicloud import PyiCloudService
    from pyicloud import exceptions as ex

    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    log.info("Sign-in started")
    try:
        _serialize_session_saves()
        api = PyiCloudService(apple_id, password, cookie_directory=str(SESSION_DIR), authenticate=False,
                              refresh_interval=None)
        if not _prepare_session(api, apple_id):
            # A different account owns the files. Keep them until this sign-in is accepted.
            import uuid

            new_id = str(uuid.uuid4())
            api.session.data.clear()
            api.session.cookies.clear()
            api._client_id = api.params["clientId"] = api.session.data["client_id"] = new_id
        # Always check the password with Apple. pyicloud would otherwise reuse the saved session
        # token (even with force_refresh) and never look at the password: a wrong one "succeeded",
        # and services that want a fresh sign-in (Find My after a restart) kept refusing. The trust
        # token stays, so a trusted PC isn't asked for a 2FA code again.
        api.session.data.pop("session_token", None)
        try:
            api.authenticate(force_refresh=True)
        finally:
            # The pinned client otherwise retains the password for a possible later
            # re-authentication for as long as the tray process lives.
            if hasattr(api, "_password_raw"):
                api._password_raw = None
    except NetworkPolicyBlocked as exc:
        log.warning("Sign-in: a request to an unknown address was blocked")
        raise LoginError(str(exc)) from exc
    except ex.PyiCloudAcceptTermsException as exc:
        log.warning("Sign-in: Apple's new terms must be accepted first")
        raise LoginError(t("Apple has updated its terms. Accept them on your iPhone (Settings) or at "
                           "icloud.com, then sign in here again.")) from exc
    except ex.PyiCloudAccountLockedException as exc:
        log.warning("Sign-in: account locked")
        raise LoginError(t("This Apple account is locked. Unlock it at iforgot.apple.com.")) from exc
    except ex.PyiCloudFailedLoginException as exc:
        if _server_trouble(exc):  # an Apple outage, not a wrong password
            log.warning("Sign-in: Apple's servers failed: %s", _describe(exc))
            raise LoginError(t("Can't reach Apple's servers. Check your internet connection.")) from exc
        if "initiate srp" in str(exc).lower():
            # Apple refused to even start: the password wasn't checked yet. Usually after several
            # sign-ins in a short time; it passes after a while.
            log.warning("Sign-in not started by Apple: %s", _describe(exc))
            raise LoginError(t("Apple didn't let the sign-in start right now (this happens after several "
                               "attempts in a short time). Wait about 15 minutes, then try again.")) from exc
        log.warning("Sign-in rejected: %s", _describe(exc))
        raise LoginError(t("Wrong Apple ID or password.")) from exc
    except ex.PyiCloudConnectionException as exc:
        log.warning("Sign-in: Apple unreachable: %s", _describe(exc))
        raise LoginError(t("Can't reach Apple's servers. Check your internet connection.")) from exc
    except Exception as exc:  # noqa: BLE001
        log.warning("Sign-in failed: %s", _describe(exc))  # no traceback text: Apple's page could be in it
        raise LoginError(t("Sign-in failed: {error}", error=_describe(exc).split(" at ")[0])) from None

    log.info("Sign-in: password accepted (2FA required=%s, 2SA=%s, trusted=%s)",
             value(api.requires_2fa), value(api.requires_2sa), value(getattr(api, "is_trusted_session", None)))
    if api.requires_2sa and not api.requires_2fa:
        raise LoginError(t("This account uses the old two-step verification, which isn't supported."))
    if not api.requires_2fa:
        return LoginStep(api, needs_code=False)

    # A security key is a property of the Apple account (not of USB devices plugged into this PC).
    if getattr(api, "security_key_names", None):
        log.warning("Sign-in: account uses security keys")
        raise LoginError(t("This account requires a security key (FIDO), which isn't supported yet."))
    notice = t("Enter the 6-digit code shown on your iPhone, iPad or Mac.")
    try:
        sent = api.request_2fa_code()
        log.info("Sign-in: code requested (sent=%s, via %s)", value(sent),
                 value(getattr(api, "two_factor_delivery_method", None), _DELIVERY))
        if not sent:
            # Apple usually shows the code on trusted devices on its own; ask for it anyway.
            api.use_existing_trusted_device_code()
        elif getattr(api, "two_factor_delivery_method", "") == "sms":
            notice = t("We sent a code by SMS to your phone number. Enter it below.")
    except Exception as exc:  # noqa: BLE001 - the code may still arrive on a trusted device
        log.warning("Sign-in: requesting the code failed: %s", _describe(exc))
        try:
            api.use_existing_trusted_device_code()
        except Exception:  # noqa: BLE001
            pass
    return LoginStep(api, needs_code=True, notice=notice)


def submit_code(api: Any, code: str) -> None:
    from pyicloud import exceptions as ex

    try:
        ok = api.validate_2fa_code(code.strip().replace(" ", ""))
    except ex.PyiCloudException as exc:
        log.warning("Sign-in: code check failed: %s", _describe(exc))
        raise LoginError(t("Code check failed: {error}", error=_describe(exc).split(" at ")[0])) from None
    log.info("Sign-in: code accepted=%s", value(ok))
    if not ok:
        raise LoginError(t("That code isn't right. Try again."))
    if not api.is_trusted_session and not api.trust_session():
        log.warning("Sign-in: Apple didn't mark this PC as trusted; the code may be asked again after a restart")


@contextmanager
def _keep_until_accepted(path: Path):
    """A local sign-in can fail after replacing just one of the two files. Keep
    the previous bytes next to it, so rollback also works on a full volume."""
    import shutil
    import tempfile

    if path.is_symlink() or path.parent.is_symlink() or path.parent.is_junction():
        raise OSError("Unexpected session link")
    backup = None
    try:
        if not _known_missing(path):
            fd, name = tempfile.mkstemp(prefix="skyfold-", suffix=".tmp", dir=path.parent)
            os.close(fd)
            backup = Path(name)
            shutil.copyfile(path, backup)
        try:
            yield
        except BaseException:
            try:
                if backup is None:
                    path.unlink(missing_ok=True)
                else:
                    os.replace(backup, path)
            except OSError as exc:
                log.warning("Couldn't restore the previous session file: %s", _describe(exc))
            raise
    finally:
        if backup is not None:
            try:
                backup.unlink(missing_ok=True)
            except OSError as exc:
                log.warning("Couldn't remove a temporary session file: %s", _describe(exc))


def commit_login(api: Any) -> None:
    """The user's sign-in is complete and accepted: it becomes the one in use."""
    from pyicloud.session import PyiCloudSession

    global _CURRENT, _SIGNED_OUT_NOW
    with _SAVE_LOCK:
        session = getattr(api, "session", None)
        with ExitStack() as previous:
            if isinstance(session, PyiCloudSession):
                previous.enter_context(_keep_until_accepted(Path(session.session_path)))
                previous.enter_context(_keep_until_accepted(Path(session.cookiejar_path)))
                if not _save_atomically(session, required=True):
                    raise OSError("Unsupported session format")
            SIGNED_OUT.unlink(missing_ok=True)
        _SIGNED_OUT_NOW = False
        _CURRENT = session
        try:
            _remove_other_sessions(api)
        except OSError as exc:
            log.warning("Couldn't list old session files: %s", type(exc).__name__)


def _remove_other_sessions(api: Any) -> None:
    """Only the session in use stays on disk (an earlier Apple ID's token never lingers)."""
    from pathlib import Path

    session = getattr(api, "session", None)
    keep = set()
    for attr in ("session_path", "cookiejar_path"):
        value = getattr(session, attr, None) or getattr(api, attr, None)
        if value:
            keep.add(Path(value).name.lower())
    if not keep or not SESSION_DIR.exists():
        return
    for p in _session_files():
        if p.name.lower() not in keep:
            try:
                p.unlink()
            except OSError as exc:
                log.warning("Couldn't remove an old session file: %s", _describe(exc))


def _session_files() -> list[Path]:
    """Only pyicloud's two files and our interrupted writes. Do not follow a moved folder."""
    if SESSION_DIR.is_symlink() or SESSION_DIR.is_junction():
        raise OSError("session directory is a link")
    names = re.compile(r"(?:\w+\.(?:session|cookiejar)(?:\.\d+\.\d+\.tmp)?|skyfold-[a-z0-9_]+\.tmp)", re.I)
    return [p for p in SESSION_DIR.iterdir() if names.fullmatch(p.name) and not p.is_dir()]


def logout() -> bool:
    """Always block this process. Report whether the restart marker and cleanup also succeeded."""
    global _CURRENT, _SIGNED_OUT_NOW
    recorded = False
    with _SAVE_LOCK:  # a save already waiting for the lock then sees it is no longer current
        _CURRENT = object()  # no session object may save itself again after this
        _SIGNED_OUT_NOW = True  # at once, whether or not the mark below can be written
        try:
            SIGNED_OUT.parent.mkdir(parents=True, exist_ok=True)
            SIGNED_OUT.write_text("", encoding="utf-8")  # even if a session file can't be deleted, it's never used
            recorded = True
        except OSError as exc:
            log.warning("Sign-out: couldn't record it: %s", _describe(exc))
    for attempt in range(3):
        try:
            files = _session_files()
        except FileNotFoundError:
            return recorded
        except OSError:
            break
        failed = False
        for p in files:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                failed = True
        if not failed:
            try:
                SESSION_DIR.rmdir()  # only if empty
            except OSError:
                pass
            return recorded
        if attempt < 2:
            time.sleep(0.1)
    log.warning("Sign-out: couldn't delete all session files")
    return False
