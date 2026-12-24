"""The browser extension that comes with portable Skyfold: Edge and Chrome load it from a folder.

The browser keeps reading that folder, so it is a copy at a place that stays the same when Skyfold is
updated or moved. Skyfold renews the copy after an update."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from .config import PRIVATE_DIR

log = logging.getLogger(__name__)

FOLDER = PRIVATE_DIR / "browser-extension"


def bundled() -> Path | None:
    """The extension inside this Skyfold, or None (from source, before extension/build.py ran)."""
    root = Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "frozen", False) else Path(__file__).parents[1] / "dist"
    folder = root / "extension" / "chrome"
    return folder if (folder / "manifest.json").is_file() else None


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
