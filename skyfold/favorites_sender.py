"""Opt-in Chromium bar publisher. Only authenticated ciphertext enters Drive.

The local pairing is protected by the same owner-bound DPAPI storage as
Organizer. Keep a tiny write-ahead receipt across replacement of two files:
after a crash either exact packet is recognizable, but no third version is.
"""
from __future__ import annotations

import hashlib
import os
import stat
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

from . import bookmark_store as store
from . import config, favorites_source as source, favorites_wire as wire

_lock = threading.RLock()


def _path() -> Path:
    return config.PRIVATE_DIR / "favorites-pairing.bin"


def _check_directory(path: Path):
    store.require(path.is_absolute() and ".." not in path.parts)
    if os.name == "nt":
        store.require(len(path.drive) == 2 and path.drive.endswith(":"))
    for folder in (*reversed(path.parents), path):
        info = folder.lstat()
        store.require(stat.S_ISDIR(info.st_mode) and not _redirected(info))
    return info


def _redirected(info):
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _read(path: Path, limit: int) -> bytes | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    store.require(stat.S_ISREG(info.st_mode) and not _redirected(info)
                  and info.st_nlink == 1 and 0 < info.st_size <= limit)
    with path.open("rb") as stream:
        store.require(os.path.samestat(info, os.fstat(stream.fileno())))
        data = stream.read(info.st_size + 1)
    store.require(len(data) == info.st_size and os.path.samestat(info, path.lstat()))
    return data


def _raw():
    try:
        _path().lstat()
    except FileNotFoundError:
        return None
    _check_directory(_path().parent)
    return _read(_path(), 128 * 1024)


def _decode(raw, owner):
    try:
        state = store.unpack(raw, owner)
        store.require(state["owner"] == owner)
        return state
    except Exception:
        raise ValueError("Cannot read Favorites pairing") from None


def _drive(owner: str) -> tuple[Path, str]:
    s = config.Settings.load(strict=True)
    store.require(s.bookmarks_enabled and s.drive_enabled and s.drive_folders is None
                  and store.active_owner(s.apple_id) == owner)
    root = Path(s.drive_dir)
    info = _check_directory(root)
    store.require(info.st_ino and not s.folder_error())
    identity = [os.path.normcase(str(root)), info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", None)]
    return root, hashlib.sha256(wire.encode(identity)).hexdigest()


@contextmanager
def _stage(path, contents):
    # Drive ignores .tmp. The file is complete and closed before publication.
    fd, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        yield name
    finally:
        Path(name).unlink(missing_ok=True)


def _install(temp, path, *, new):
    if not new:
        os.replace(temp, path)
    elif os.name == "nt":
        os.rename(temp, path)  # refuses an existing name on Windows
    else:
        os.link(temp, path)


def _save(raw, *, new=False):
    target = _path()
    _check_directory(target.parent)
    with _stage(target, raw) as temp:
        _install(temp, target, new=new)


def _receipt(path, state):
    packet = _read(path, wire.MAX_BYTES + len(wire.MAGIC) + 28)
    if packet is None:
        store.require("current" not in state and "pending" not in state)
        return None
    digest = hashlib.sha256(packet).hexdigest()
    for slot in ("pending", "current"):
        if slot in state and state[slot]["packet"] == digest:
            return state[slot]
    raise ValueError("Unexpected Favorites packet")


def _send(owner, state, raw, stopped):
    root, drive = _drive(owner)
    store.require(state["drive"] == drive)
    path = Path(state["path"])
    store.require(not config.folders_overlap(root, path.parent))
    key = wire.pairing_key(state["code"])
    destination = root / wire.filename(key)
    # No database transaction or UI lock during browser file reads.
    tree = source.read_bar(path, expected_profile=state["profile"])
    count = wire.validate(tree)
    digest = hashlib.sha256(wire.encode(tree)).hexdigest()
    previous = _receipt(destination, state)
    if previous and previous["tree"] == digest:
        if "pending" in state:
            # Finish a previous interrupted commit using only verified bytes.
            with _lock:
                store.require(_raw() == raw and _drive(owner) == (root, drive))
                state.pop("pending")
                _save(store.pack(dict(state, current=previous), owner))
        return count

    revision = max(time.time_ns() // 1_000_000, previous["revision"] + 1 if previous else 1)
    packet = wire.seal(key, revision, tree)
    receipt = dict(revision=revision, tree=digest, packet=hashlib.sha256(packet).hexdigest(), count=count)
    state.pop("pending", None)
    if previous:
        state["current"] = previous
    pending = store.pack(dict(state, pending=receipt), owner)
    committed = store.pack(dict(state, current=receipt), owner)
    if stopped():
        return count
    with _lock:
        # Reject stale work after a disconnect, account change or another pass.
        store.require(_raw() == raw and _drive(owner) == (root, drive))
        store.require(source.profile_key(path) == state["profile"])
        with _stage(destination, packet) as temp:
            if stopped():
                return count
            _save(pending, new=raw is None)
            try:
                if stopped():
                    _rollback(raw, pending)
                    return count
                store.require(_raw() == pending and _drive(owner) == (root, drive))
                store.require(_receipt(destination, state) == previous)
                _install(temp, destination, new=previous is None)
            except Exception:
                _rollback(raw, pending)
                raise
        _save(committed)
    return count


def _rollback(raw, pending):
    if _raw() == pending:
        if raw is None:
            _path().unlink()
        else:
            _save(raw)


def configure(owner: str, path: Path, code: str) -> int:
    """Pair once with a fresh code. Never adopt an existing Drive file."""
    from .mobile_import import _receipt as mobile_receipt

    wire.pairing_key(code)
    store.require(_raw() is None and mobile_receipt(owner) is None)
    _, drive = _drive(owner)
    state = dict(owner=owner, drive=drive, path=str(path), profile=source.profile_key(path), code=code)
    return _send(owner, state, None, lambda: False)


def publish(account: str, stopped: Callable[[], bool]) -> None:
    raw = _raw()
    if raw is None or stopped():
        return
    owner = store.active_owner(account)
    _send(owner, _decode(raw, owner), raw, stopped)


def status(owner: str) -> dict:
    with _lock:
        raw = _raw()
        if raw is None:
            return dict(enabled=False, count=0, profile="")
        store.require(store.active_owner() == owner)
        state = _decode(raw, owner)
        profile = Path(state["path"]).parent
        browser = profile.parent.parent.name
        receipt = state.get("current", state.get("pending"))
        return dict(enabled=True, count=receipt["count"], profile=f"{browser} · {profile.name}")


def disconnect(owner: str) -> None:
    """Stop publishing. Never infer permission to remove the shared file."""
    with _lock:
        store.require(store.active_owner() == owner)
        raw = _raw()
        if raw is not None:
            _decode(raw, owner)
            _path().unlink()


def revoke() -> None:
    """Called on Organizer retirement, even when the owner is already gone."""
    with _lock:
        try:
            _check_directory(_path().parent)
        except FileNotFoundError:
            return
        except ValueError:
            raise PermissionError("Unsafe private folder") from None
        _path().unlink(missing_ok=True)
