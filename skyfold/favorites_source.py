"""Read one explicitly selected Chromium Bookmarks bar. Never enumerate profiles.

The Chromium file is a whole-profile JSON document. Only bookmark_bar can
leave this module. A failed read is never an empty or partial replacement.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path

from . import bookmark_store as store

_MAX_BYTES = 32 * 1024 * 1024
_MAX_DEPTH = 64


def _plain(path: Path, *, directory: bool):
    info = path.lstat()
    store.require(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    store.require(stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
    return info


def _location(path: Path):
    store.require(path.is_absolute() and path.name.lower() == "bookmarks" and ".." not in path.parts)
    if os.name == "nt":
        store.require(re.fullmatch(r"[A-Za-z]:", path.drive))
    for parent in reversed(path.parents):
        profile = _plain(parent, directory=True)
    return profile


def profile_key(path: Path) -> str:
    """Pin a specific local profile directory, not the frequently replaced file.

    Use at opt-in, then supply the result to read_bar on each automatic read.
    Never scan Local State, Preferences, extension storage or sibling profiles.
    """
    path = Path(path)
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    store.require(local.is_absolute() and path.parent.parent in (
        local / "Microsoft/Edge/User Data", local / "Google/Chrome/User Data"))
    store.require(re.fullmatch(r"Default|Profile [1-9][0-9]*", path.parent.name, re.ASCII | re.I))
    profile = _location(path)
    store.require(profile.st_ino)
    identity = (os.path.normcase(str(path.parent)), profile.st_dev, profile.st_ino,
                getattr(profile, "st_birthtime_ns", None))
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def _revision(info):
    store.require(info.st_nlink == 1 and info.st_ino and 0 < info.st_size <= _MAX_BYTES)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _snapshot(path: Path) -> bytes:
    # A separate account store can supply a second bar. Never silently mirror
    # just the on-device half. Check presence only, never read its contents.
    try:
        path.with_name("AccountBookmarks").lstat()
    except FileNotFoundError:
        pass
    else:
        raise ValueError("Ambiguous bookmarks source")
    expected = _revision(_plain(path, directory=False))
    with path.open("rb") as source:
        store.require(_revision(os.fstat(source.fileno())) == expected)
        data = source.read(expected[2] + 1)
        store.require(len(data) == expected[2] and _revision(os.fstat(source.fileno())) == expected)
    store.require(_revision(_plain(path, directory=False)) == expected)
    return data


def _unique_fields(pairs):
    data = dict(pairs)
    store.require(len(data) == len(pairs))
    return data


def _parse(data: bytes) -> list[dict]:
    document = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_fields)
    store.require(type(document["version"]) is int and document["version"] == 1)
    bar = document["roots"]["bookmark_bar"]
    store.require(bar["type"] == "folder" and "url" not in bar and isinstance(bar["children"], list))
    seen = {bar["id"]}
    store.require(isinstance(bar["id"], str) and bar["id"])
    has_link = False

    def children(rows, level):
        nonlocal has_link
        store.require(level <= _MAX_DEPTH and isinstance(rows, list))
        result = []
        for row in rows:
            key = store.text(row["id"], 128)
            store.require(key not in seen and len(seen) <= store.MAX_LINKS)
            seen.add(key)
            title = store.text(row["name"], 1024)
            store.require(title.strip() and not re.search(r"[\x00-\x1f\x7f]", title))
            if row["type"] == "folder":
                # The extension normally creates its mirror under Other. If
                # moved here, a name alone cannot prove we own it or may skip it.
                store.require("url" not in row and title != "Safari Bookmarks")
                result.append(dict(title=title, children=children(row["children"], level + 1)))
            else:
                store.require(row["type"] == "url" and "children" not in row)
                result.append(dict(title=title, url=store.web(row["url"])))
                has_link = True
        return result

    result = children(bar["children"], 1)
    store.require(has_link)
    return result


def read_bar(path: Path, *, expected_profile: str | None = None) -> list[dict]:
    """Return an ordered tree, preserving duplicate titles and exact addresses."""
    path = Path(path)
    if expected_profile is None:
        _location(path)
    else:
        store.require(profile_key(path) == expected_profile)
    try:
        result = _parse(_snapshot(path))
    except (ValueError, KeyError, TypeError, RecursionError):
        # Parser errors may include a title or part of an address.
        raise ValueError("Cannot read a complete bookmark bar") from None
    if expected_profile is not None:
        store.require(profile_key(path) == expected_profile)
    return result
