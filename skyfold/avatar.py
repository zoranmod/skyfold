"""The picture of the signed-in Apple ID for Settings: the photo on the user's own card in Contacts
("My Card"), the same one iCloud.com shows. Kept only on this PC, next to the sign-in, one small
square PNG per Apple ID, and removed when the user signs out."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Callable

from .config import PRIVATE_DIR

log = logging.getLogger(__name__)

SIDE = 160  # pixels: sharp at 40 px on a 300 % display
_lock = threading.Lock()


def path_for(apple_id: str, folder: Path | None = None) -> Path:
    key = hashlib.sha256((apple_id or "").strip().lower().encode()).hexdigest()[:16]
    return (folder or PRIVATE_DIR) / f"account-{key}.png"


def save(apple_id: str, data: bytes, folder: Path | None = None, *, current: Callable[[], bool] | None = None) -> bool:
    """The middle square of the picture, made small, written in one step. False if it isn't a picture."""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QImage

    from . import auth

    if auth.signed_out():
        return False  # (signed out meanwhile: nothing of the account is written)
    img = QImage.fromData(data)
    if img.isNull() or img.width() < 8 or img.height() < 8:
        return False
    side = min(img.width(), img.height())
    img = img.copy(QRect((img.width() - side) // 2, (img.height() - side) // 2, side, side))
    img = img.scaled(SIDE, SIDE, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    dest = path_for(apple_id, folder)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=dest.stem + "-", suffix=".tmp", dir=dest.parent)
    os.close(fd)
    try:
        if not img.save(tmp, "PNG"):
            return False
        with _lock:
            if auth.signed_out() or (current is not None and not current()):
                return False  # the account changed while the picture was being decoded
            os.replace(tmp, dest)
            return True
    finally:
        try:
            Path(tmp).unlink(missing_ok=True)
        except OSError:
            log.info("Temporary account picture not removed")


def forget(apple_id: str, folder: Path | None = None) -> None:
    with _lock:
        try:
            path_for(apple_id, folder).unlink(missing_ok=True)
        except OSError as exc:
            log.info("Account picture not removed: %s", exc.__class__.__name__)


def forget_all(folder: Path | None = None) -> None:
    """Signing out: no account's picture stays behind."""
    with _lock:
        try:
            files = list((folder or PRIVATE_DIR).glob("account-*"))
        except OSError:
            log.info("Could not list account pictures")
            return
        for p in files:
            if not re.fullmatch(r"account-[0-9a-f]{16}(?:\.png|(?:-[a-z0-9_]+)?\.tmp)", p.name):
                continue
            try:
                p.unlink()
            except OSError as exc:
                log.info("Account picture not removed: %s", exc.__class__.__name__)
