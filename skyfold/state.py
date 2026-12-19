"""SQLite record of what has been synchronized, so deletions can be told apart from new files."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .remote import AssetInfo

ACTIVITY_DAYS = 90  # how long the activity history is kept (the Activity window's statistics)
ACTIVITY_ROWS = 50_000  # ...and at most this many entries

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    asset_id     TEXT NOT NULL,
    resource_key TEXT NOT NULL,
    rel_path     TEXT NOT NULL,
    size         INTEGER,
    is_video     INTEGER NOT NULL DEFAULT 0,
    asset_date   TEXT,
    synced_at    TEXT NOT NULL,
    PRIMARY KEY (asset_id, resource_key)
);
CREATE INDEX IF NOT EXISTS files_path ON files(rel_path);
-- Assets the user removed on the PC but chose to keep in iCloud: never download again.
CREATE TABLE IF NOT EXISTS excluded (
    asset_id TEXT PRIMARY KEY,
    reason   TEXT
);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
-- Hard links that mirror iCloud albums under Albums/ (one-way, recreated from iCloud).
CREATE TABLE IF NOT EXISTS album_links (
    rel_path TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL
);
-- What the Photos window shows besides the files (favourite, when added, size, length,
-- screenshot), as iCloud last said. Not needed for syncing.
CREATE TABLE IF NOT EXISTS asset_info (
    asset_id   TEXT PRIMARY KEY,
    favorite   INTEGER NOT NULL DEFAULT 0,
    added      TEXT,
    width      INTEGER,
    height     INTEGER,
    duration   REAL,
    screenshot INTEGER NOT NULL DEFAULT 0
);
-- Goes up with every change the Photos window shows (files, details, albums), so the window can tell
-- with one cheap read whether it has anything new.
CREATE TABLE IF NOT EXISTS library_rev (n INTEGER NOT NULL);
INSERT INTO library_rev SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM library_rev);
CREATE TRIGGER IF NOT EXISTS rev_files_i AFTER INSERT ON files BEGIN UPDATE library_rev SET n = n + 1; END;
CREATE TRIGGER IF NOT EXISTS rev_files_d AFTER DELETE ON files BEGIN UPDATE library_rev SET n = n + 1; END;
CREATE TRIGGER IF NOT EXISTS rev_files_u AFTER UPDATE OF asset_id, resource_key, rel_path, size, is_video,
    asset_date ON files BEGIN UPDATE library_rev SET n = n + 1; END;
CREATE TRIGGER IF NOT EXISTS rev_info_i AFTER INSERT ON asset_info BEGIN UPDATE library_rev SET n = n + 1; END;
CREATE TRIGGER IF NOT EXISTS rev_info_d AFTER DELETE ON asset_info BEGIN UPDATE library_rev SET n = n + 1; END;
CREATE TRIGGER IF NOT EXISTS rev_info_u AFTER UPDATE ON asset_info BEGIN UPDATE library_rev SET n = n + 1; END;
CREATE TRIGGER IF NOT EXISTS rev_links_i AFTER INSERT ON album_links BEGIN UPDATE library_rev SET n = n + 1; END;
CREATE TRIGGER IF NOT EXISTS rev_links_d AFTER DELETE ON album_links BEGIN UPDATE library_rev SET n = n + 1; END;
CREATE TRIGGER IF NOT EXISTS rev_links_u AFTER UPDATE ON album_links BEGIN UPDATE library_rev SET n = n + 1; END;
CREATE TABLE IF NOT EXISTS activity (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    ts   TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL
);
"""


@dataclass(slots=True)
class FileRow:
    asset_id: str
    resource_key: str
    rel_path: str
    size: int | None
    is_video: bool
    asset_date: str | None
    hash: str | None = None  # SHA-256 of the file as Skyfold downloaded it (None: from before 1.0.6)


@contextmanager
def write_transaction(db: sqlite3.Connection, *, immediate: bool = False):
    """Atomic batch on an autocommit connection. Caller holds the connection's lock."""
    db.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        # A failed COMMIT can leave the transaction open, blocking the other services.
        # SQLite itself may already have rolled back (for example, on a full disk).
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def meta_rows(db: sqlite3.Connection, table: str, prefix: str) -> list[tuple[str, str]]:
    """Literal, case-sensitive prefix search on the three metadata primary keys."""
    if table not in ("meta", "drive_meta", "notes_meta"):
        raise ValueError("unknown metadata table")
    sql = f"SELECT key, value FROM {table} WHERE value IS NOT NULL AND "
    if prefix.endswith(":"):
        # In BINARY order every key starting with "type:" is below "type;".
        return db.execute(sql + "key >= ? AND key < ?", (prefix, prefix[:-1] + ";")).fetchall()
    return db.execute(sql + "substr(key, 1, ?) = ?", (len(prefix), prefix)).fetchall()


def account_key(apple_id: str) -> str:
    """The same short owner id used by the database and the library markers."""
    return hashlib.sha256(apple_id.strip().lower().encode()).hexdigest()[:16]


class State:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        if "hash" not in {r[1] for r in self._db.execute("PRAGMA table_info(files)")}:
            self._db.execute("ALTER TABLE files ADD COLUMN hash TEXT")  # databases from before 1.0.6
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(activity)")}
        if "target" not in cols:  # what clicking the entry opens (a file or folder); added in 1.1
            self._db.execute("ALTER TABLE activity ADD COLUMN target TEXT NOT NULL DEFAULT ''")
        if "area" not in cols:  # photos / drive / notes / bookmarks ('' = the app); added in 1.5
            self._db.execute("ALTER TABLE activity ADD COLUMN area TEXT NOT NULL DEFAULT ''")
        if "pass" not in cols:  # the sync pass it happened in ('' = outside one); added in 1.5
            self._db.execute("ALTER TABLE activity ADD COLUMN pass TEXT NOT NULL DEFAULT ''")
        if "n" not in cols:  # how many files the entry stands for ("Downloaded 12 new files"); added in 1.5
            self._db.execute("ALTER TABLE activity ADD COLUMN n INTEGER NOT NULL DEFAULT 1")
        if "said" not in cols:  # the message as i18n can say it again in any language ('' = as text reads)
            self._db.execute("ALTER TABLE activity ADD COLUMN said TEXT NOT NULL DEFAULT ''")
        self._db.execute("CREATE INDEX IF NOT EXISTS activity_ts ON activity(ts)")

    # meta -----------------------------------------------------------------
    def belongs_to(self, apple_id: str) -> bool:
        return bool(apple_id and self.get("account") == account_key(apple_id))

    def get(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set(self, key: str, value: str | None) -> None:
        with self._lock:
            if value is None:
                self._db.execute("DELETE FROM meta WHERE key=?", (key,))
                return
            self._db.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value "
                "WHERE value IS NOT excluded.value",
                (key, value),
            )

    def items(self, prefix: str) -> list[tuple[str, str]]:
        """(key, value) of every entry whose key starts with prefix and that has a value."""
        with self._lock:
            return meta_rows(self._db, "meta", prefix)

    # files ----------------------------------------------------------------
    def files(self) -> list[FileRow]:
        with self._lock:
            rows = self._db.execute(
                "SELECT asset_id, resource_key, rel_path, size, is_video, asset_date, hash FROM files"
            ).fetchall()
        return [FileRow(r[0], r[1], r[2], r[3], bool(r[4]), r[5], r[6]) for r in rows]

    def asset_ids(self) -> set[str]:
        with self._lock:
            return {r[0] for r in self._db.execute("SELECT DISTINCT asset_id FROM files")}

    def paths(self) -> set[str]:
        with self._lock:
            return {r[0].lower() for r in self._db.execute("SELECT rel_path FROM files")}

    def add_file(self, row: FileRow, synced_at: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO files(asset_id, resource_key, rel_path, size, is_video, asset_date, "
                "synced_at, hash) VALUES(?,?,?,?,?,?,?,?)",
                (row.asset_id, row.resource_key, row.rel_path, row.size, int(row.is_video), row.asset_date,
                 synced_at, row.hash),
            )

    def move_file(self, asset_id: str, resource_key: str, new_rel_path: str) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE files SET rel_path=? WHERE asset_id=? AND resource_key=?",
                (new_rel_path, asset_id, resource_key),
            )

    def remove_asset(self, asset_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM files WHERE asset_id=?", (asset_id,))

    def keep_assets(self, ids: list[str], marks: list[tuple[str, str]], *, restore_parts: bool) -> None:
        """Commit one Keep decision, including upload guards and Live Photo components."""
        with self._lock, self._transaction():
            for key, value in marks:
                self.set(key, value)
            for asset_id in ids:
                self.remove_asset(asset_id)
                if restore_parts:
                    self.unexclude_parts(asset_id)

    def remove_file(self, asset_id: str, resource_key: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM files WHERE asset_id=? AND resource_key=?", (asset_id, resource_key))

    def stats(self) -> dict[str, int]:
        with self._lock:
            photos = self._db.execute(
                "SELECT COUNT(DISTINCT asset_id) FROM files WHERE is_video=0 AND resource_key NOT LIKE '%video'"
            ).fetchone()[0]
            videos = self._db.execute(
                "SELECT COUNT(DISTINCT asset_id) FROM files WHERE is_video=1"
            ).fetchone()[0]
            size = self._db.execute("SELECT COALESCE(SUM(size), 0) FROM files").fetchone()[0]
        return {"photos": photos, "videos": videos, "bytes": size}

    # exclusions -------------------------------------------------------------
    def excluded(self) -> set[str]:
        with self._lock:
            return {r[0] for r in self._db.execute("SELECT asset_id FROM excluded")}

    def unexclude_parts(self, asset_id: str) -> None:
        """Forget "don't bring back" marks for an asset's parts (e.g. its Live Photo video)."""
        with self._lock:
            self._db.execute("DELETE FROM excluded WHERE asset_id >= ? AND asset_id < ?",
                             (asset_id + "#", asset_id + "$"))

    def exclude(self, asset_id: str, reason: str) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO excluded VALUES(?, ?)", (asset_id, reason))

    def clear_exclusions(self) -> None:
        with self._lock:
            self._db.execute("DELETE FROM excluded")

    # activity -------------------------------------------------------------
    def log_activity(self, ts: str, kind: str, text: str, target: str = "", area: str = "",
                     pass_id: str = "", count: int = 1, said: str | None = None) -> None:
        """One entry of the history: kept ACTIVITY_DAYS days, at most ACTIVITY_ROWS entries."""
        with self._lock:
            if said is None:
                from .i18n import to_record

                said = to_record(text)
            self._db.execute("INSERT INTO activity(ts, kind, text, target, area, pass, n, said) "
                             "VALUES(?,?,?,?,?,?,?,?)",
                             (ts, kind, text, target, area, pass_id, max(1, int(count or 1)), said))
            self._logged = getattr(self, "_logged", 0) + 1
            if self._logged % 50 == 1:  # (trimmed now and then, not on every entry)
                cutoff = (datetime.now(timezone.utc) - timedelta(days=ACTIVITY_DAYS)).isoformat(timespec="seconds")
                self._db.execute("DELETE FROM activity WHERE ts < ?", (cutoff,))
                self._db.execute("DELETE FROM activity WHERE id <= (SELECT id FROM activity ORDER BY id DESC "
                                 "LIMIT 1 OFFSET ?)", (ACTIVITY_ROWS,))

    def clear_activity(self, through_id: int | None = None) -> None:
        """Delete the history (up to and including an entry, or all of it)."""
        with self._lock:
            if through_id is None:
                self._db.execute("DELETE FROM activity")
                self._db.execute("DELETE FROM meta WHERE key = 'activity_hidden_through'")
            else:
                self._db.execute("DELETE FROM activity WHERE id <= ?", (int(through_id),))

    def hide_activity_until_now(self) -> None:
        """The panel's Clear: what is there now isn't shown in the panel again (nor after a restart)."""
        with self._lock:
            top = self._db.execute("SELECT COALESCE(MAX(id), 0) FROM activity").fetchone()[0]
            self._db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('activity_hidden_through', ?)", (str(top),))

    def recent_activity(self, limit: int = 100) -> list[tuple[str, str, str, str, str, str]]:
        """The newest entries first: (ts, kind, text, target, area, pass)."""
        with self._lock:
            hidden = self._db.execute("SELECT value FROM meta WHERE key = 'activity_hidden_through'").fetchone()
            rows = list(self._db.execute(
                "SELECT ts, kind, text, target, area, pass, said FROM activity WHERE id > ? ORDER BY id DESC LIMIT ?",
                (int(hidden[0]) if hidden else 0, limit)))
        from .i18n import from_record

        return [(ts, kind, from_record(said, text), target, area, pass_id)  # (in today's language)
                for ts, kind, text, target, area, pass_id, said in rows]

    def set_infos(self, infos: dict[str, "AssetInfo"]) -> None:
        """Keep iCloud's details of these assets (favourite, added, size, length, screenshot). Only rows
        that changed are written, all in one transaction (a full read of a big library would otherwise
        write every row on its own and hold the database for a long time)."""
        rows = [(aid, int(i.favorite), i.added.isoformat() if i.added else None, i.width, i.height, i.duration,
                 int(i.screenshot)) for aid, i in infos.items() if i is not None]
        if not rows:
            return
        with self._lock:
            have = {r[0]: tuple(r) for r in self._db.execute(
                "SELECT asset_id, favorite, added, width, height, duration, screenshot FROM asset_info")}
            rows = [r for r in rows if have.get(r[0]) != r]
            if not rows:
                return
            with self._transaction():
                self._db.executemany(
                    "INSERT OR REPLACE INTO asset_info(asset_id, favorite, added, width, height, duration, "
                    "screenshot) VALUES(?,?,?,?,?,?,?)", rows)

    def drop_infos(self, asset_ids: set[str]) -> None:
        if not asset_ids:
            return
        with self._lock, self._transaction():
            self._db.executemany("DELETE FROM asset_info WHERE asset_id=?", [(a,) for a in asset_ids])

    def _transaction(self):
        return write_transaction(self._db)

    def set_favorite(self, asset_id: str, value: bool) -> None:
        with self._lock:
            self._db.execute("INSERT INTO asset_info(asset_id, favorite) VALUES(?, ?) "
                             "ON CONFLICT(asset_id) DO UPDATE SET favorite=excluded.favorite", (asset_id, int(value)))

    def library(self) -> list[tuple]:
        """Every synced photo and video for the Photos window, oldest first: (asset_id, resource_key,
        rel_path, size, is_video, asset_date, favorite, added, width, height, duration, screenshot).
        One row per file: a Live Photo has its photo and its video."""
        with self._lock:
            return self._db.execute(
                "SELECT f.asset_id, f.resource_key, f.rel_path, f.size, f.is_video, f.asset_date, "
                "COALESCE(i.favorite, 0), i.added, i.width, i.height, i.duration, COALESCE(i.screenshot, 0) "
                "FROM files f LEFT JOIN asset_info i ON i.asset_id = f.asset_id "
                "ORDER BY f.asset_date, f.asset_id").fetchall()

    def library_fingerprint(self) -> tuple:
        """Changes whenever a file, a photo's details or an album link changes (for the Photos window)."""
        with self._lock:
            return tuple(self._db.execute("SELECT n FROM library_rev").fetchone() or (0,))

    # album links -----------------------------------------------------------
    def album_links(self) -> dict[str, str]:
        with self._lock:
            return dict(self._db.execute("SELECT rel_path, asset_id FROM album_links"))

    def add_album_link(self, rel: str, asset_id: str) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO album_links VALUES(?, ?)", (rel, asset_id))

    def drop_album_link(self, rel: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM album_links WHERE rel_path=?", (rel,))

    def reset(self) -> None:
        """Forget everything (used when switching account or folder)."""
        with self._lock, self._transaction():
            # (what the upload knows about files on this PC stays: it is about those files, not the folder)
            self._db.execute("DELETE FROM files")
            self._db.execute("DELETE FROM excluded")
            self._db.execute("DELETE FROM album_links")
            self._db.execute("DELETE FROM asset_info")
            # The history survives a folder reset. Keep its owner and the panel's Clear
            # marker with it until the worker actually verifies a different Apple ID.
            self._db.execute("DELETE FROM meta WHERE key NOT IN ('account', 'account_setup', 'activity_hidden_through') "
                             "AND key NOT LIKE 'drive_%' AND key NOT LIKE 'upload_file:%' "
                             "AND key NOT LIKE 'upload_legacy:%'")
