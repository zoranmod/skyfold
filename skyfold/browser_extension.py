"""The browser extension that comes with portable Skyfold: Edge and Chrome load it from a folder, Firefox
installs the copy signed by Mozilla (extension/signed) and then keeps it up to date by itself.

The browser keeps reading that folder, so it is a copy at a place that stays the same when Skyfold is
updated or moved. Skyfold renews the copy after an update."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

from .config import PRIVATE_DIR

log = logging.getLogger(__name__)

FOLDER = PRIVATE_DIR / "browser-extension"
XPI = "skyfold-safari-bookmarks.xpi"


def bundled() -> Path | None:
    """The extension inside this Skyfold, or None (from source, before extension/build.py ran)."""
    root = Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "frozen", False) else Path(__file__).parents[1] / "dist"
    folder = root / "extension" / "chrome"
    return folder if (folder / "manifest.json").is_file() else None


def signed() -> Path | None:
    """The copy for Firefox, signed by Mozilla, or None when this Skyfold has none."""
    root = Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "frozen", False) else Path(__file__).parents[1]
    file = root / "extension" / "signed" / XPI
    return file if file.is_file() else None


def _firefox() -> Path | None:
    """firefox.exe as Windows knows it (App Paths), this user's installation first."""
    import winreg

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            exe = Path(winreg.QueryValue(hive, r"Software\Microsoft\Windows\CurrentVersion\App Paths\firefox.exe").strip('"'))
        except OSError:
            continue
        if exe.name.lower() == "firefox.exe" and exe.is_file():
            return exe
    return None


def open_in_firefox() -> bool:
    """Hand the signed copy to Firefox, which asks before it adds it. False: no Firefox found."""
    source, exe = signed(), _firefox()
    if source is None:
        raise FileNotFoundError("the signed extension is not part of this copy")
    if exe is None:
        return False
    # (a copy outside the program folder: an update of Skyfold can replace that one while Firefox reads it)
    PRIVATE_DIR.mkdir(parents=True, exist_ok=True)
    target = PRIVATE_DIR / XPI
    if not _same(source, target):
        part = target.with_name(target.name + ".part")
        part.write_bytes(source.read_bytes())
        os.replace(part, target)
    subprocess.Popen([str(exe), str(target)])
    return True


def _files(root: Path) -> list[Path]:
    """Every file below root, the manifest last: a browser never reads a new manifest beside old files."""
    found = [p.relative_to(root) for p in root.rglob("*") if p.is_file()]
    return sorted(found, key=lambda p: (p.name == "manifest.json", p.as_posix()))


def _same(source: Path, target: Path) -> bool:
    try:
        return target.read_bytes() == source.read_bytes()
    except OSError:
        return False


def install() -> Path:
    """Put the extension in its folder, or bring the folder up to date. Returns the folder."""
    source = bundled()
    if source is None:
        raise FileNotFoundError("the extension is not part of this copy")
    wanted = _files(source)
    for name in wanted:
        target = FOLDER / name
        if _same(source / name, target):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        part.write_bytes((source / name).read_bytes())
        os.replace(part, target)
    for name in set(_files(FOLDER)) - set(wanted):  # (left by an older version; the folder is Skyfold's own)
        (FOLDER / name).unlink(missing_ok=True)
    return FOLDER


def refresh() -> None:
    """After an update: renew the folder, but only for someone who uses it."""
    if not (FOLDER / "manifest.json").is_file() or bundled() is None:
        return
    try:
        install()
    except OSError as exc:
        log.warning("The browser extension's folder could not be updated: %s", type(exc).__name__)
