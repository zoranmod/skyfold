"""The synced photos as the Photos window shows them: one item per photo or video (a Live Photo is
one item with two files), read from the sync database. Nothing here touches iCloud."""

from __future__ import annotations

import os
import stat

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

from .engine import ALBUMS_DIR, FileVersion, file_version, inside_root, read_photo_marker

RECENT_DAYS = 30


@dataclass(slots=True)
class PhotoItem:
    asset_id: str
    path: Path  # the photo or video itself
    date: datetime  # when it was taken, local time
    is_video: bool = False
    live_video: Path | None = None  # a Live Photo's 3-second video
    size: int = 0  # bytes, both files of a Live Photo together
    favorite: bool = False
    added: datetime | None = None  # when it reached iCloud, local time
    width: int | None = None
    height: int | None = None
    duration: float | None = None
    screenshot: bool = False
    albums: list[str] = field(default_factory=list)
    version: FileVersion | None = None
    live_version: FileVersion | None = None

    @property
    def key(self) -> str:
        """What its pictures are kept under: this photo, as its file is now."""
        return f"{self.asset_id}@{self.version}"

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def live(self) -> bool:
        return self.live_video is not None

    @property
    def files(self) -> list[Path]:
        return [self.path] + ([self.live_video] if self.live_video else [])

    def shown_files(self) -> dict[Path, FileVersion]:
        files = {self.path: self.version} if self.version is not None else {}
        if self.live_video is not None and self.live_version is not None:
            files[self.live_video] = self.live_version
        return files


def _local(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        d = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return to_local(d)


def to_local(d: datetime) -> datetime:
    """In this PC's time zone. Windows can't tell the zone's rules before 1970 (a scanned old photo):
    today's offset is used for those instead of failing."""
    try:
        return d.astimezone()
    except (OSError, OverflowError, ValueError):
        return d.astimezone(_LOCAL)


_LOCAL = datetime.now(timezone.utc).astimezone().tzinfo
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc).astimezone(_LOCAL)


def media_version(root: Path, path: Path, parents: dict[Path, bool] | None = None) -> FileVersion | None:
    """Read only ordinary files under this library. Check junctions once per folder per listing."""
    try:
        rel = path.relative_to(root)
        if not rel.parts or ".." in rel.parts or any(":" in part for part in rel.parts):
            return None
        parent = path.parent
        if parents is None:
            allowed = inside_root(root, parent)
        else:
            if parent not in parents:
                parents[parent] = inside_root(root, parent)
            allowed = parents[parent]
        if allowed:
            st = os.lstat(path)
            if stat.S_ISREG(st.st_mode):
                return file_version(st)
    except (OSError, ValueError):
        pass
    return None


def load(state, root: Path) -> list[PhotoItem]:
    """Every synced photo and video, oldest first. Files that are no longer on this PC are left out."""
    items: dict[str, PhotoItem] = {}
    videos: dict[str, tuple[Path, int]] = {}
    for (aid, key, rel, size, is_video, date, fav, added, w, h, dur, shot) in state.library():
        path = root / PurePosixPath(rel)
        if key == "original_video":
            videos[aid] = (path, size or 0)
            continue
        if key != "original" or aid in items:
            continue
        taken = _local(date) or _EPOCH
        items[aid] = PhotoItem(
            asset_id=aid, path=path, date=taken, is_video=bool(is_video), size=size or 0,
            favorite=bool(fav), added=_local(added), width=w, height=h, duration=dur,
            screenshot=bool(shot),
        )
    parents: dict[Path, bool] = {}
    for aid, (path, size) in videos.items():
        it = items.get(aid)
        if it is not None and not it.is_video:
            it.live_version = media_version(root, path, parents)
            if it.live_version is None:
                continue
            it.live_video = path
            it.size += size
    for rel, aid in state.album_links().items():
        it = items.get(aid)
        parts = PurePosixPath(rel).parts
        if it is not None and len(parts) >= 3 and parts[0] == ALBUMS_DIR:
            album = "/".join(parts[1:-1])
            if album not in it.albums:
                it.albums.append(album)
    out = []
    for it in items.values():
        it.version = media_version(root, it.path, parents)
        if it.version is None:
            continue  # missing or no longer inside this library
        out.append(it)
    out.sort(key=lambda it: (it.date, it.asset_id))
    return out


def matches_owner(state, root: Path, owner: str) -> bool:
    """False for a different library. A busy DB or inaccessible volume raises for a later poll."""
    if state.get("account") != owner:
        return False
    library = state.get("library")
    if not library:
        return False
    try:
        return read_photo_marker(root) == (owner, library)
    except FileNotFoundError:
        root.stat()  # a disconnected drive is not evidence of an unmarked folder
        return False
    except UnicodeError:
        return False


def fingerprint(state) -> tuple:
    """Changes when the window has something new to show (cheap: one query)."""
    return state.library_fingerprint()


def recent(items: list[PhotoItem], now: datetime | None = None) -> list[PhotoItem]:
    """Added to iCloud in the last 30 days, newest first: an old photo scanned today is here too."""
    now = now or datetime.now().astimezone()
    since = now - timedelta(days=RECENT_DAYS)
    got = [it for it in items if (it.added or it.date) >= since]
    got.sort(key=lambda it: (it.added or it.date, it.asset_id), reverse=True)
    return got


def albums(items: list[PhotoItem]) -> dict[str, list[PhotoItem]]:
    out: dict[str, list[PhotoItem]] = {}
    for it in items:
        for a in it.albums:
            out.setdefault(a, []).append(it)
    return dict(sorted(out.items(), key=lambda kv: kv[0].lower()))


MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september",
          "october", "november", "december")


def search(items: list[PhotoItem], query: str) -> list[PhotoItem]:
    """Translate the fixed search terms once, without retaining another copy of the library."""
    terms = query.lower().split()
    if not terms:
        return list(items)
    from .i18n import t

    months = [m + " " + t(m.capitalize()) for m in MONTHS]
    video = " video " + t("Video")
    live = " live " + t("Live Photo")
    shot = " screenshot " + t("Screenshot")
    favorite = " favourite favorite " + t("Favourite") + " " + t("Favourites")
    first, *rest = terms
    result = []
    for it in items:
        d = it.date
        # A term never includes whitespace, so it cannot match across two fields.
        text = f"{it.name} {d.year}-{d.month:02d} {months[d.month - 1]}"
        if it.albums:
            text += " " + " ".join(it.albums)
        if it.is_video:
            text += video
        if it.live:
            text += live
        if it.screenshot:
            text += shot
        if it.favorite:
            text += favorite
        text = text.lower()
        if first in text and (not rest or all(word in text for word in rest)):
            result.append(it)
    return result


def matches(it: PhotoItem, query: str) -> bool:
    """Single-photo check. Use search() when filtering an entire list."""
    return bool(search([it], query))
